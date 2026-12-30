"""Local, reversible display hints for a newly observed WebAGY question.

A browser sees the sent bubble. A v4 server sees operations. Neither receives
the other's identity. Match only explicit targets or named tools inside a
bounded live turn. A hint is never a receipt, grant, execution or deletion key.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import PureWindowsPath
from .computer import protect,unprotect
from .guard import digest,require
from .store import now,one
from . import turn_trace

MAX_LIVE=45*60_000
GRACE=25_000
NONCE=re.compile("[a-f0-9]{32}")
# No general-language similarity, embeddings, network requests or date-based grouping.
NAMES={
    "run_pytest":r"(?<![a-z_])pytest(?![a-z_])",
    "run_npm_test":r"\bnpm\s+(?:run\s+)?test\b|npm\s*测试",
    "run_npm_build":r"\bnpm\s+(?:run\s+)?build\b|npm\s*构建",
    "run_python_tests":r"(?<![a-z_])unittest(?![a-z_])",
    "run_node_tests":r"node(?:\.js)?\s+--test",
    "list_drives":r"列盘|盘符|(?:可用|授权|本机|本地|哪些|访问).{0,10}(?:磁盘|硬盘|[盘卷])|list (?:my |the )?drives",
    "inspect_dev_environment":r"(?:python|node(?:\.js)?|git|gh).{0,28}(?:版本|version)|(?:版本|version).{0,28}(?:python|node|git)|(?:本机|开发|编程)环境",
    "inspect_project_environment":r"项目环境|project environment",
    "git_status":r"\bgit\s+status\b|git\s*状态",
    "git_diff":r"\bgit\s+diff\b|git\s*差异",
}
EXPLICIT=re.compile(r"(?<![a-z0-9_])([a-z]+(?:_[a-z0-9]+)+)(?![a-z0-9_])")
FILE=re.compile(r"(?<![a-z0-9_.-])([a-z0-9_][a-z0-9_.-]{0,85}\.[a-z0-9]{1,10})(?![a-z0-9_.-])")
LOCAL_NAME=re.compile(r"(?:^|[\s/“‘《「\x22'\x60(（，、：])([\w-][\w.-]{0,85}\.[a-z0-9]{1,10})(?![\w.-])")
NEGATIVE=re.compile(r"(?:不(?:要|用|能|许|必|再)?|禁止|别|无需|不能|do not |don't |never |avoid |no )"
                    r"\s*(?:调用|使用|运行|执行|启动|run |call |use )?\s*$")
EXECUTE=re.compile(r"运行|复[测现]|重跑|跑|执行|测试|构建|调试|编译|修[复改]|排查|验证|诊断|启动|"
                   r"\b(?:fix|run|debug|build|compile|verify|test|execute)\b")
DRIVE=re.compile(r"(?<![a-z0-9_])(?:[a-z]:|@desktop)/",re.I)


def available(c):
    return bool(one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='observed_turns'"))


def validate(v,at):
    require(type(v) is dict and set(v)=={"nonce","start","edge","end","text","anchor"}
            and type(v["nonce"]) is str and NONCE.fullmatch(v["nonce"])
            and type(v["start"]) is int and type(v["edge"]) is int
            and at-MAX_LIVE<=v["start"]<=v["edge"]<=at+1000 and type(v["end"]) is bool
            and type(v["text"]) is str and 0<len(v["text"])<=1600
            and type(v["anchor"]) is int and -1<=v["anchor"]<320,
            "MIRROR","本机轮次信息无效")


def accept(c,owner,v,incoming,at):
    from .chat_mirror import safe_question
    key=digest("observed-v1|"+v["nonce"])
    q=safe_question(v["text"])
    if not q or "[任务路径]" in q:return
    prior=one(c,"SELECT owner,started,observed,ended,body FROM observed_turns WHERE id=?",key)
    if not prior and at-v["start"]>45_000:return
    anchor=v["anchor"]
    refs=sorted(incoming[anchor]) if 0<=anchor<len(incoming) else []
    if prior:
        if prior[0]!=owner or prior[1]!=v["start"] or prior[2]>v["edge"] or not prior[4]:return
        data=unprotect(prior[4])
        if data.get('dismissed') or data["q"]!=q or prior[3] and prior[2]!=v["edge"]:return
        if data["refs"] and refs and not set(map(tuple,data["refs"]))&set(refs):return
        refs=refs or data["refs"]
    # The profile and route are already one-way identifiers. No prompt text
    # appears in the indexes, telemetry, tool responses or extension storage.
    else:
        if one(c,"SELECT COUNT(*) FROM observed_turns WHERE started>=?",at-60_000)[0]>=48:return
        c.execute("DELETE FROM observed_turns WHERE id IN (SELECT id FROM observed_turns ORDER BY started DESC LIMIT -1 OFFSET 2047)")
    if not prior:
        # A new submission in this same chat ends the previous open interval.
        c.execute("""UPDATE observed_turns SET ended=1,observed=MIN(observed+?,?-1)
                     WHERE owner=? AND ended=0 AND started<?""",(GRACE,v["start"],owner,v["start"]))
        # A page can be closed before any invocation. Do not keep excerpts for
        # idle sessions that never saw even one v4 request.
        if turn_trace.available(c):
            c.execute("""UPDATE observed_turns SET body=NULL,owner='' WHERE observed<? AND body IS NOT NULL
                 AND NOT EXISTS(SELECT 1 FROM bridge_calls b WHERE b.at BETWEEN started AND observed+?)""",
                 (at-MAX_LIVE,GRACE))
    c.execute("INSERT OR REPLACE INTO observed_turns VALUES(?,?,?,?,?,?)",
              (key,owner,v["start"],v["edge"],int(v["end"] or bool(prior and prior[3])),
               protect({"q":q,"refs":refs})))


def clean(c,*,owner=None,all_data=False):
    if not available(c):return
    if all_data:
        c.execute("DELETE FROM observed_turns")
        c.execute("DELETE FROM observed_exclusions")
    elif owner:
        # Preserve blind competition windows. Removing one chat must not
        # silently assign its ambiguous calls to a second chat.
        c.execute("UPDATE observed_turns SET body=NULL,owner='' WHERE owner=?",(owner,))
    else:
        c.execute("UPDATE observed_turns SET body=NULL WHERE body IS NOT NULL")


def _query(q):
    text=q.casefold().replace("\\","/")
    from .drive_ops import READ_OPS,WRITE_OPS
    from .devtools import TOOLS
    explicit=set(EXPLICIT.findall(text))&(READ_OPS|WRITE_OPS|TOOLS|{"read_disk_file"})
    allowed=set()
    for op,rx in list(NAMES.items())+[(x,re.escape(x)) for x in explicit]:
        for hit in re.finditer(rx,text):
            if not NEGATIVE.search(text[max(0,hit.start()-30):hit.start()]):
                allowed.add(op)
                break
    return (text,allowed,set(FILE.findall(text))|set(LOCAL_NAME.findall(text)),bool(DRIVE.search(text)))


def _literal(text,target):
    # Whole Windows components only. Do not associate a1.py with ba1.py or
    # C:/proj with C:/project. A bare drive or a home folder proves nothing.
    if not target:return False
    return bool(re.search(r"(?<![a-z0-9_./-])"+re.escape(target)+r"/?(?![a-z0-9_./-])",text))


def _evidence(query,op,paths):
    text,ops,names,absolute=query
    # The question may mention tools it explicitly forbids, or only ask for
    # inspection. Never treat those words as evidence of a write or execution.
    if op not in ops and re.search(r"(?<![a-z0-9_])"+re.escape(op)+r"(?![a-z0-9_])",text):return ""
    if op.startswith("run_") and op not in ops and not EXECUTE.search(text):return ""
    if op.startswith("run_") and re.search(r"(?:不(?:要|用|再)?|禁止|别|无需)\s*(?:运行|重跑|执行|启动|测试|构建|跑|pytest|npm|调用\s*run_)|(?:do not|don't|never|no)\s+(?:run|test|build|pytest|npm)",text):return ""
    if op in {"apply_tested_patch","edit_text","create_file","write_file","create_folder","copy_file","move_file","trash_file","remove_empty_folder"}:
        if re.search(r"(?:只读|仅读|仅查看|(?:别|禁止|不要|无需|不)\s*(?:修[改复]|写|删|新建|改动|改文件|创建|移动)|read.only|do not (?:edit|write|create))",text):return ""
        if op not in ops and not re.search(r"修[复改]|更改|改好|改动|更新|调整|写|创建|删除|生成|新建|移动|拷贝|复制|保存|开发|实现|解决|放在|导出|\b(?:fix|edit|write|save|create|remove|change|patch|update|implement)\b",text):return ""
    target=False
    for raw in paths:
        path=PureWindowsPath(raw)
        if not path.is_absolute():continue
        part=path.name.casefold()
        norm=path.as_posix().casefold().rstrip("/")
        if len(path.parts)>1 and _literal(text,norm):
            return "path"
        if part in names and not absolute:
            target=True
        if op in ops and len(path.parts)>1 and norm+"/" in text:
            target=True
        if absolute:
            # Explicitly named subtrees, never a drive or the whole Users tree.
            for parent in path.parents:
                if len(parent.parts)>1 and parent.name.casefold() not in ("users","documents","desktop","downloads"):
                    if _literal(text,parent.as_posix().casefold()):
                        if part in names:return "file"
                        target=True
                        break
    if target:return "target"
    if op in ops and not (paths and (absolute or names)):return "tool"
    return ""


def _events(c,rows,lo,hi):
    if not turn_trace.available(c):return []
    # Include only v4 dispatches. No local undo, file edit or older protocol.
    seqs={}
    result=[]
    sql="""SELECT b.serial,b.at,b.name,b.scope,b.parent,b.disk,d.rowid,d.at,p.source,t.tag,a.target
           FROM bridge_calls b LEFT JOIN disk_ops d ON d.id=b.disk
           LEFT JOIN dispatch_polls p ON p.serial=b.serial
           LEFT JOIN task_dispatch t ON t.serial=b.serial
           LEFT JOIN execution_alias a ON a.serial=b.serial
           WHERE b.at BETWEEN ? AND ? AND b.name!='removed' ORDER BY b.serial"""
    for serial,at,name,scope,parent,disk,n,t,job,tag,reused in c.execute(sql,(lo,hi)):
        if tag or disk and n is None:continue
        if not disk:n,t=turn_trace.RAISED+serial,at
        r=rows.get(n)
        if not r or r["at"]!=t:continue
        seqs[serial]=n
        paths=r["paths"]
        if not paths and reused:
            # Only compare names of a visible original locally. Do not copy its
            # answer, log, alias, request id or conversation to the replay.
            first=one(c,"SELECT rowid,at FROM disk_ops WHERE id=?",reused)
            source=rows.get(first[0]) if first else None
            if source and source["at"]==first[1]:paths=source["paths"]
        result.append((n,t,at,name,scope,seqs.get(parent),seqs.get(job),paths))
    return result


def project(c,data,rows,hints,cache=None):
    """Read-only UI overlay. Never cache decrypted questions between polls."""
    if not data["profile"] or not rows or not available(c) or not turn_trace.available(c):
        if cache is not None:cache.clear()
        return data
    windows=list(map(tuple,c.execute("SELECT * FROM observed_turns ORDER BY started,id")))
    if not windows:
        if cache is not None:cache.clear()
        return data
    excludes=set(map(tuple,c.execute("SELECT seq,at FROM observed_exclusions")))
    # Index.scan replaces its row dictionary on any journal change. A completed
    # bridge dispatch can arrive after its disk operation and needs its own key.
    stamp=(data,windows,excludes,one(c,"SELECT MAX(serial) FROM bridge_calls")[0])
    if cache is not None and cache.get("rows") is rows and cache.get("stamp")==stamp:
        hints.update(cache["hints"])
        return cache["projection"]
    result=_project(c,data,rows,hints,windows,excludes)
    if cache is not None:
        cache.update(rows=rows,stamp=stamp,hints=hints.copy(),projection=result)
    return result


def _project(c,data,rows,hints,windows,excludes):
    from .history_bin import label
    chats={label(data["profile"],ch["route"]):ch for ch in data["chats"]}
    if not chats:return data
    obs=[]
    affected=set()
    dismissed=set()
    for key,owner,start,edge,done,body in windows:
        until=edge if done else min(start+MAX_LIVE,edge+GRACE)
        try:item=unprotect(body) if body else None
        except Exception:item=None
        if (not isinstance(item,dict) or not isinstance(item.get("q"),str) or not isinstance(item.get("refs"),list)
                or owner not in chats or chats[owner].get("restored")):
            obs.append((key,None,start,until,"",None,set()))
            continue
        if item.get("dismissed"):dismissed.add(key)
        q=item["q"]
        obs.append((key,owner,start,until,body,_query(q),set(map(tuple,item["refs"]))))
        affected.add(owner)
    if not affected:return data
    denied=set(map(tuple,data.get("blocked",[])))|excludes
    for ch in data["chats"]:
        denied.update(map(tuple,ch["refs"]))
        denied.update(tuple(r[:2]) for r in ch.get("local",[]))
    events=_events(c,rows,min(w[2] for w in obs),max(w[3] for w in obs))
    # A single browser interval cannot identify two independent OAuth clients.
    scopes=defaultdict(set)
    by_call={}
    # Submission order and completion order can differ (async runners). Sweep
    # by start time for candidates, then follow predecessors in dispatch order.
    active=[]
    cursor=0
    for n,t,at,op,scope,parent,job,paths in sorted(events,key=lambda event:event[2]):
        while cursor<len(obs) and obs[cursor][2]<=at:
            active.append(obs[cursor])
            cursor+=1
        active=[w for w in active if at<=w[3]]
        if not active:continue
        for w in active:scopes[w[0]].add(scope)
        by_call[n]=(tuple(active),op,scope,parent,job,paths,t)
    matched=defaultdict(list)
    picked={}
    for n,*_ in events:
        if n not in by_call:continue
        possible,op,scope,parent,job,paths,t=by_call[n]
        if not possible or any(not w[1] or len(scopes[w[0]])!=1 for w in possible):continue
        if (n,t) in denied:
            strong=[w for w in possible if (n,t) in w[6] and (n,t) in set(map(tuple,chats[w[1]]["refs"]))]
            if len(strong)==1 and (n,t) not in set(map(tuple,data.get("blocked",[]))):
                picked[n]=strong[0][0]
            continue
        votes={}
        for w in possible:
            hint=_evidence(w[5],op,paths)
            if hint:votes[w[0]]=hint
        # Only a direct, already resolved parent from this very turn can
        # propagate. Ignore time proximity and independent neighbouring calls.
        linked={picked[v] for v in (parent,job) if v in picked}
        if len(linked)>1:continue
        if linked:
            k=next(iter(linked))
            if k not in {w[0] for w in possible} or votes and k not in votes:continue
            votes={k:"job" if job in picked else "chain"}
        if len(votes)>1 and not linked:
            # Same directory, different named tools. Two identical tests
            # always remain ambiguous, including deduplicated replies.
            direct=[w for w in possible if w[0] in votes and op in w[5][1]]
            if len(direct)==1 and all(w[5][1] for w in possible):
                votes={direct[0][0]:"tool"}
            elif paths:
                named=[w for w in possible if w[0] in votes and
                       any(PureWindowsPath(p).name.casefold() in w[5][2] for p in paths)]
                if len(named)==1 and all(w[5][2] for w in possible):
                    votes={named[0][0]:"file"}
        if len(votes)!=1:continue
        k,why=next(iter(votes.items()))
        if len(possible)>1 and not linked:
            # A vague competing question cannot be cleared by exclusion.
            rivals=[w[5] for w in possible if w[0]!=k]
            if why=="tool" and not all(q[1] and op not in q[1] for q in rivals):continue
            if why!="tool" and not all(q[2] or q[3] for q in rivals):continue
        picked[n]=k
        matched[k].append((n,t,why))
    if not matched:return data
    out={k:{**v,"refs":list(v["refs"]),"turns":list(v.get("turns",[]))} for k,v in chats.items()}
    for k,owner,_,_,body,_,links in obs:
        if k in dismissed or not matched.get(k):continue
        ch=out[owner]
        pairs=[(n,t) for n,t,_ in matched[k]]
        slots=[i for i,g in enumerate(ch["turns"]) if links&set(map(tuple,g))]
        if len(slots)>1:continue
        ch["refs"].extend(pairs)
        if slots:ch["turns"][slots[0]]=list(ch["turns"][slots[0]])+pairs
        else:ch["turns"].append(pairs)
        for n,t,reason in matched[k]:hints[n]=(reason,body,k)
    return {**data,"chats":list(out.values())}


def dismiss(index,args):
    from . import chat_mirror,history_bin
    require(type(args) is dict and set(args)=={"key","seq","at","whole"} and
            type(args["key"]) is str and type(args["whole"]) is bool and
            all(type(args[k]) is int and 0<args[k]<2**53 for k in ("seq","at")),
            "FILTER","请选择匹配记录")
    index.scan()
    with index.store.db(True) as c:
        hints={}
        _,links=chat_mirror.snapshot(c,index.visible,observed=hints)
        n=args["seq"]
        require(n in hints and n in links.get(args["key"],()) and index.visible[n]["at"]==args["at"]
                and not index.loading and index.hidden==history_bin.hidden(c),"STALE","本机匹配已变化")
        ids=[i for i,h in hints.items() if h[2]==hints[n][2]] if args["whole"] else [n]
        c.executemany("INSERT OR IGNORE INTO observed_exclusions VALUES(?,?)",[(i,index.visible[i]["at"]) for i in ids])
        if args["whole"]:
            # A dismissal is not erasure. Keep the encrypted competing evidence
            # so unrelated matches from an overlapping tab remain unchanged.
            # Clearing questions or purging the chat still discards this body.
            key=hints[n][2]
            data=unprotect(one(c,"SELECT body FROM observed_turns WHERE id=?",key)[0])
            c.execute("UPDATE observed_turns SET body=? WHERE id=?",(protect({**data,"dismissed":True}),key))
        return len(ids)
