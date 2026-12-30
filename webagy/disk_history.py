"""Read-only desktop projection of the existing, protected disk operation journal.

Verified assignments and reversible local estimates are explicitly distinguished.
Estimates cannot be used to authorize, execute, file or delete records. This module never opens a project.
"""
from __future__ import annotations
from collections import Counter
from pathlib import PureWindowsPath as Path
import re
from . import computer,chat_mirror,turn_trace,history_bin
from .guard import digest,require
from .store import now

ROOT_TOOLS={"inspect_project_environment","git_status","git_diff","search_disk_text",
            "run_python_tests","run_node_tests","run_python_file","run_node_file",
            "run_pytest","run_npm_test","run_npm_build"}
CHECKS={"run_pytest","run_npm_test","run_npm_build","run_python_tests","run_node_tests",
        "run_python_file","run_node_file"}
WRITES={"apply_tested_patch","write_file","edit_text","create_file","create_folder",
        "copy_file","move_file","trash_file","remove_empty_folder","undo"}
PAGE=100
BATCH=160
ID=re.compile(r"(?:all|unlinked|a[0-9a-f]{24}|c[0-9a-f]{32})")
STATE={"all","read","change","run","problem","live","reuse"}


def parsed(row):
    try:
        data=computer.unprotect(row["entry"])
        names=[v for v in data.get("names",[]) if isinstance(v,str)][:24]
    except Exception:
        data={"error":"UNREADABLE"}
        names=[]
    op=row["op"]
    facts={k:data[k] for k in ("elapsed","state","total","passed","exit_code","error","runtime","suite","stages") if k in data}
    if isinstance(data.get("outputs"),dict):
        facts["outputs"]={k:data["outputs"][k] for k in ("files","bytes") if type(data["outputs"].get(k)) is int}
    if data.get("log"):facts["hasLog"]=True
    return dict(seq=row["seq"],at=row["at"],op=op,state=row["state"],paths=names,
                details=facts,chars=row["amount"] or 0,
                kind="change" if op in WRITES else "run" if op in CHECKS else "read")


def location(r):
    """Return a directory and whether it is a known project root."""
    if not r["paths"] or r["op"].startswith("github_"):return None,False
    p=Path(r["paths"][0])
    if not p.is_absolute() or len(p.drive)!=2 or ".." in p.parts:return None,False
    op=r["op"]
    if op in ROOT_TOOLS:return p,True
    if op=="apply_tested_patch" and r["state"] in ("running","blocked","done") and r["details"].get("state")!="written":
        if len(r["paths"])==1 and not p.suffix.lower() in (".py",".js",".ts",".cjs",".mjs",".tsx",".jsx"):
            return p,True
    if op in ("list_directory","find_files"):return p,False
    return p.parent,False


def group(items):
    points=[location(r) for r in items]
    roots={p for p,explicit in points if explicit and p.parent!=p}
    result={}
    for r,(p,_) in zip(items,points):
        if p:
            directory=next((v for v in (p,*p.parents) if v in roots),p)
            label=directory.name or directory.anchor
            scope=str(directory)
        else:
            label="GitHub 查询" if r["op"].startswith("github_") else "这台电脑"
            scope=label
        key="a"+digest(scope.casefold())[:24]
        record=result.setdefault(key,dict(key=key,title=label,folder=scope if p else "",count=0,at=r["at"],live=0,changes=0,runs=0))
        record["count"]+=1
        record["at"]=max(record["at"],r["at"])
        record["live"]+=int(r["live"])
        record["changes"]+=int(r["kind"]=="change" and r["state"]=="done" and not r["problem"])
        record["runs"]+=int(r["kind"]=="run")
        r["group"]=key
    return result


def extra_request(record):
    serial,at,name,outcome=record
    outcome,*tags=outcome.split(":")
    detail={"request":outcome}
    if outcome=="replay" and len(tags)==2 and set(tags)<={"same","different"}:
        detail.update(rpcMatch=tags[0]=="same",keyMatch=tags[1]=="same")
    rejected=outcome in ("error","rejected","failed")
    return dict(seq=turn_trace.RAISED+serial,request=serial,at=at,op=name,paths=[],chars=0,
                kind="reuse" if outcome=="replay" else "change" if name in WRITES else "run" if name in CHECKS else "read",
                state="blocked" if rejected else "done",details=detail)


def assignment(items,web_turns):
    # Local visual batches are NEVER used for assigning records to a conversation.
    if web_turns is not None:
        return {seq:n for n,rows in enumerate(web_turns,1) for seq in rows}
    batches={}
    count=0
    last=None
    for r in reversed(items):
        if last is None or r["at"]-last>180000:count+=1
        batches[r["seq"]]=count
        last=r["at"]
    return batches


class Index:
    """One cache per desktop. Summaries exclude raw tool input, output, backups and IDs."""
    def __init__(self,store):
        self.store=store
        self.rows={}
        self.visible={}
        self.hidden=set()
        self.retired=0
        self.groups={}
        self.ordered=[]
        self.head=None
        self.loading=False
        self.last_http=0
        self.unsettled=False
        self.extra_cursor=0
        self.overlay={}

    def scan(self):
        with self.store.db() as db:
            self.retired=db.execute('SELECT count(*) FROM history_bin').fetchone()[0] if history_bin.exists(db) else 0
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='disk_ops'").fetchone():
                return
            head=tuple(db.execute("SELECT MAX(rowid),COUNT(*),COUNT(CASE WHEN state IN ('running','pending','undone') THEN 1 END) FROM disk_ops").fetchone())
            masks=history_bin.hidden(db)
            if any(n>=turn_trace.RAISED for n,t in self.hidden-masks):
                self.extra_cursor=0
            extra=turn_trace.standalone(db,self.extra_cursor)
            head=(head,frozenset(masks))
            self.hidden=masks
            if self.head==head and not self.loading and not self.unsettled and not extra:return
            headers=[(n,s) for n,s,t in db.execute("SELECT rowid,state,at FROM disk_ops ORDER BY rowid DESC") if (n,t) not in masks]
            active={r[0] for r in headers}
            needs=[n for n,s in headers if n not in self.rows or self.rows[n]["state"]!=s]
            needs.extend(n for n,s in headers if s=='running' and self.rows.get(n,{}).get('live') and self.rows[n]['state']==s)
            requested=needs[:BATCH]
            data=[]
            if requested:
                sql="SELECT rowid AS seq,op,at,state,entry,amount FROM disk_ops WHERE rowid IN ("+",".join("?"*len(requested))+")"
                data=db.execute(sql,requested).fetchall()
        for old in self.rows.keys()-active:
            if old<turn_trace.RAISED or (old,self.rows[old]["at"]) in masks:del self.rows[old]
        for message in extra:
            r=extra_request(message)
            self.extra_cursor=r['request']
            if (r["seq"],r["at"]) not in masks:self.rows[r['seq']]=r
        for row in data:self.rows[row["seq"]]=parsed(row)
        self.head=head
        self.loading=len(needs)>BATCH
        t=now()
        self.visible={seq:r for seq,r in self.rows.items() if (seq,r["at"]) not in self.hidden}
        self.ordered=sorted(self.visible.values(),key=lambda r:(r["at"],r["seq"]),reverse=True)
        for r in self.ordered:
            r["interrupted"]=r["state"]=="running" and t-r["at"]>computer.DEV_TIMEOUT
            r["live"]=r["state"]=="running" and not r["interrupted"]
            d=r["details"]
            r["problem"]=bool(r["interrupted"] or r["state"] in ("blocked","uncertain","pending")
                or d.get("error") or d.get("state")=="failed" or d.get("exit_code"))
        self.unsettled=any(r['live'] or r['state']=='pending' for r in self.ordered)
        self.groups=group(self.ordered)
        self.last_http=next((r["at"] for r in self.ordered if r["op"]!="undo"),0)

    def view(self,options):
        require(type(options) is dict and not set(options)-{"group","filter","query","pages","oldest","tail"},"FILTER","直接调用筛选条件无效")
        key=options.get("group","")
        state=options.get("filter","all")
        query=options.get("query","")
        pages=options.get("pages",1)
        oldest=options.get("oldest",False)
        tail=options.get("tail",False)
        require(type(key) is str and (not key or ID.fullmatch(key)) and type(state) is str and state in STATE
                and type(query) is str and len(query)<=120 and type(pages) is int and 1<=pages<=200 and type(oldest) is bool and type(tail) is bool,
                "FILTER","直接调用筛选条件无效")
        self.scan()
        rounds,local,routed,hints={},set(),set(),{}
        with self.store.db() as db:
            mirror,links=chat_mirror.snapshot(db,self.visible,rounds,local,routed,None if self.loading else hints,self.overlay)
            prompts=chat_mirror.questions(db,key,rounds.get(key),self.visible)
            for i,g in enumerate(rounds.get(key,()),1):
                bodies={hints[n][1] for n in g if n in hints}
                if i not in prompts and len(bodies)==1:
                    try:prompts[i]=computer.unprotect(next(iter(bodies)))["q"]
                    except Exception:pass
            task_candidates=set()
            if key=="unlinked":
                from .task_paths import groups as task_groups
                task_candidates={n for _,_,refs in task_groups(db).values() for n,t in refs
                                 if n in self.visible and self.visible[n]["at"]==t}
            starts={}
            if key and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='local_starts'").fetchone():
                starts=dict(db.execute("SELECT d.rowid,p.launches FROM local_starts p JOIN disk_ops d ON d.id=p.entry"))
            can_repeat=set()
            if key and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='execution_fences'").fetchone():
                can_repeat={v[0] for v in db.execute("""SELECT d.rowid FROM execution_fences f JOIN disk_ops d
                                     ON d.id=f.entry WHERE d.state='done' AND d.op LIKE 'run_%'""")}
        linked=set().union(*links.values())
        groups=list(self.groups.values())
        summary={"mirror":mirror,"estimated":len(hints),"total":len(self.visible),"retired":self.retired,"unlinked":len(self.visible)-len(linked),"live":sum(g["live"] for g in groups),
                 "groups":groups[:12],"groupCount":len(groups),"loading":self.loading,"last_http":self.last_http}
        if not key:return summary
        chat=next((v for v in mirror['chats'] if v['key']==key),None)
        selected=self.groups.get(key)
        items=[r for r in self.ordered if key=='all' or key==r['group'] or r['seq'] in links.get(key,())
               or key=='unlinked' and r['seq'] not in linked]
        by_directory=Counter(r["group"] for r in items) if chat else {}
        related=[dict(self.groups[g],inChat=count) for g,count in by_directory.items()]
        q=query.strip().casefold()
        def matches(r):
            if state in ("problem","live") and not r[state]:return False
            if state in ("read","run","change","reuse") and r["kind"]!=state:return False
            if not q:return True
            return q in " ".join([r["op"],*r["paths"],str(r["seq"]),str(r["details"].get("error","")),
                      str(r["details"].get("suite","")),self.groups[r["group"]]["title"],
                      {"read":"读取 检查","run":"执行 测试","change":"修改 写回","reuse":"重复 复用"}.get(r["kind"],""),
                      prompts.get(batches.get(r["seq"]),""),
                      "构建" if r["op"]=="run_npm_build" else "", "异常" if r["problem"] else ""]).casefold()
        batches=assignment(items,rounds.get(key))
        # Derive the origin on the full group before narrowing the view. A search
        # that finds only one manual annotation cannot change a reply to a filing.
        sources={i:("activity" if group<=hints.keys() else "task" if group&routed else "local" if group<=local else "reply")
                 for i,group in enumerate(rounds.get(key,()),1)}
        rows=[r for r in items if matches(r)]
        if oldest:rows.reverse()
        latest={}
        if selected or chat:
            for r in items:
                if not r.get('request') and r["op"] in ("run_pytest","run_npm_test","run_npm_build","run_node_tests","run_python_tests"):
                    latest.setdefault(r["op"],r)
            if selected and key not in {g["key"] for g in summary["groups"]}:summary["groups"].append(selected)
        batch_sizes=Counter(batches.values())
        summary["page"]=dict(key=key,group=selected,chat=chat,related=related[:12],count=len(items),matches=len(rows),
              questions=prompts,local=len(local&{v["seq"] for v in items}),
              journalCount=sum(not r.get("request") for r in rows),
              reuseCount=sum(r["kind"]=="reuse" for r in rows),
               rows=[dict(r,round=batches.get(r['seq'],0),linked=r["seq"] in linked,
                         roundSource=sources.get(batches.get(r["seq"]),"") if chat else "",
                          estimate=hints[r["seq"]][0] if r["seq"] in hints else "",
                         taskPath=r["seq"] in routed,canFileTask=r["seq"] in routed or r["seq"] in task_candidates,launches=starts.get(r["seq"]),
                         manual=r["seq"] in local,reRunnable=r["seq"] in can_repeat and r["op"] in CHECKS,
                         roundCount=batch_sizes.get(batches.get(r["seq"]),0),
                         directory=self.groups[r["group"]]["title"] if chat and self.groups[r["group"]]["folder"] else "")
                    for r in (rows[-PAGE*pages:] if tail else rows[:PAGE*pages])],
              batches=len(set(batches.values())),unlinked=sum(r["seq"] not in linked for r in items),
              latest=list(latest.values()),kinds=dict(Counter(r["kind"] for r in items)),
              problems=sum(r["problem"] for r in items),running=sum(r["live"] for r in items),
              chars=sum(r["chars"] for r in items),metered=sum(r["chars"]>0 for r in items))
        return summary

    def log(self,args):
        require(set(args)=={"seq","at"} and all(type(n) is int and 0<n<2**63 for n in args.values()),"RECORD","操作编号无效")
        row=self.visible.get(args["seq"])
        require(row and row["at"]==args["at"] and row["details"].get("hasLog"),"RECORD","此记录没有可用的运行日志")
        with self.store.db() as db:
            require((args["seq"],args["at"]) not in history_bin.hidden(db),"RECORD","记录已移走")
            pair=db.execute("SELECT entry FROM disk_ops WHERE rowid=? AND at=?",(args["seq"],args["at"])).fetchone()
        require(pair,"RECORD","记录已变化，请刷新")
        text=computer.unprotect(pair[0]).get("log","")
        return text[-5500:] if isinstance(text,str) else ""
