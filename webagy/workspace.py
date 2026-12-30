"""Local desktop facilities. None of these are registered as MCP tools."""
import json
import time
from . import edits, project
from .guard import Fault, local_path, read_regular, relative, require, safe_text, linked
from .store import all_rows, begin, end, file_at, js, now, one, paths, uid, version, work


def session(store,wid,args):
    import win32crypt
    entropy=("WebAGY workspace v1:"+wid).encode()
    with store.db("layout" in args) as c:
        work(c,wid)
        if "layout" in args:
            payload=js(args["layout"]).encode()
            require(len(payload)<=3800000,"SIZE","现场过大，请减少打开的编辑器数量")
            data=win32crypt.CryptProtectData(payload,"WebAGY Workspace",entropy,None,None,1)
            c.execute("INSERT OR REPLACE INTO desk_sessions VALUES(?,?)",(wid,data))
            return True
        row=one(c,"SELECT protected FROM desk_sessions WHERE work=?",wid)
        if row:
            try:
                return json.loads(win32crypt.CryptUnprotectData(row[0],entropy,None,None,1)[1])
            except Exception:
                return None


def usage(store,wid,period="all"):
    from .dashboard import since
    start=since(period)
    with store.db() as c:
        rows=all_rows(c,"""SELECT c.work,w.project,count(*) calls, count(s.call) metered,
                   max(c.start) latest,
                   coalesce(sum(s.chars),0) chars,coalesce(sum(s.sent),0) args, coalesce(sum(s.received),0) result
                   FROM calls c JOIN works w ON w.id=c.work LEFT JOIN tool_sizes s ON s.call=c.id
                   WHERE c.origin='http' AND c.start>=? GROUP BY c.work""",start)
        tools=all_rows(c,"""SELECT c.op,count(*) calls,count(s.call) metered,coalesce(sum(s.chars),0) chars
                   FROM calls c LEFT JOIN tool_sizes s ON s.call=c.id
                   WHERE c.origin='http' AND c.start>=? GROUP BY c.op ORDER BY chars DESC,c.op""",start)
        recent=all_rows(c,"""SELECT c.seq,c.op,c.start,s.sent,s.received,s.chars FROM calls c
                  JOIN tool_sizes s ON s.call=c.id WHERE c.origin='http' AND c.work=?
                  AND c.start>=? ORDER BY c.seq DESC LIMIT 80""",wid,start)
        direct=[]
        if one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='disk_ops'"):
            direct=all_rows(c,"""SELECT op,COUNT(*) calls,SUM(amount>0) metered,MAX(at) latest,
                              COALESCE(SUM(amount),0) chars FROM disk_ops
                              WHERE op<>'undo' AND at>=? AND NOT EXISTS
                              (SELECT 1 FROM hidden_history h WHERE h.seq=disk_ops.rowid AND h.at=disk_ops.at) GROUP BY op ORDER BY chars DESC,op""",start)
        return dict(rows=rows,recent=recent,tools=tools,**({"direct":direct} if direct else {}))


def live(store,wid):
    with store.db() as c:
        return all_rows(c,"""SELECT c.id,c.seq,c.rev,c.op,l.body FROM calls c JOIN live_log l ON l.call=c.id
                 WHERE c.work=? AND c.state='running' ORDER BY c.seq DESC LIMIT 4""",wid)


def save(store,wid,a):
    common={"work","epoch","checkpoint","publish"}
    batch="documents" in a
    require(set(a)==common|({"documents"} if batch else {"path","text"}),"EDIT","保存参数不符")
    docs=a["documents"] if batch else [{"path":a["path"],"text":a["text"]}]
    require(type(docs) is list and 1<=len(docs)<=100,"SIZE","单次最多保存 100 个文件")
    requested={}
    for item in docs:
        require(type(item) is dict and set(item)=={"path","text"},"EDIT","文件参数不符")
        name=relative(item["path"])
        require(not name.lower().endswith(".pdf.txt"),"SOURCE","提取文本不可编辑")
        require(name not in requested,"EXISTS","同一文件不能重复保存")
        text=safe_text(item["text"])
        require(len(text.splitlines())<=18000,"SIZE","每个文件最多编辑 18000 行")
        requested[name]=text
    require(len(js(requested).encode())<=4_000_000,"SIZE","改动过大，请分批保存")
    with store.db(True) as c:
        w=work(c,wid)
        require(w["epoch"]==a["epoch"] and version(c,wid,w["rev"])==a["checkpoint"],
                "STALE","工作版本或授权已变化。已保留编辑内容，请先对比最新版本。")
        require(not one(c,"SELECT 1 FROM calls WHERE work=? AND state='running'",wid),
                "BUSY","当前工作正在执行，请稍后保存")
        direct=w["mode"]=="project"
        require(a["publish"] is direct,"MODE","保存目标已改变，请核对")
        names={n.casefold() for n in paths(c,w)}
        changes={}
        for name,text in requested.items():
            old=file_at(c,w,name,missing=True)
            if old is None:
                k=name.casefold()
                require(not any(p==k or p.startswith(k+"/") or k.startswith(p+"/") for p in names),
                        "EXISTS","名称冲突")
                names.add(k)
            if text!=old:changes[name]=text
        if not changes and batch:
            return dict(state="unchanged",checkpoint_ref=a["checkpoint"],rev=w["rev"])
        require(changes,"NO_CHANGE","没有需要保存的改动")
        description=next(iter(changes)) if len(changes)==1 else str(len(changes))+" 个文件"
        if direct:
            project.active(c,w,True)
        elif w["mode"]=="loop" and w["expires"]>now():
            from . import loop
            loop.sources(c,w,changes)
        call=begin(c,w,"editor_save","local",description)
        if not direct:
            plan=uid("plan")
            c.execute("INSERT INTO plans VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (plan,wid,w["rev"],now(),"本机编辑",js(changes),"applied",w["epoch"],"local",w["rev"]+1))
            ck=edits.commit(c,w,changes,"本机编辑 · "+description[:110])
            end(c,call,"已保存至副本 v"+str(w["rev"]+1))
            return dict(state="copy",checkpoint_ref=ck,rev=w["rev"]+1,plan_id=plan)
    try:
        return project.execute(store,w,project.PATCH,{"reason":"本机编辑"},call,local_change=changes)
    except Exception:
        with store.db(True) as c:
            end(c,call,"保存失败，未发布","failed")
        raise


class Watcher:
    """Poll metadata on selected paths only. No implicit import, upload or merge."""
    def __init__(self,store):
        self.store=store
        self.cache={}

    def settings(self,wid,a):
        with self.store.db(True) as c:
            w=work(c,wid)
            if a.get("folder"):
                require(w["mode"]!="project","MODE","开发工作使用当前授权目录")
                root=project.directory(self.store,a["folder"])
                c.execute("INSERT OR REPLACE INTO watches VALUES(?,?,?,?)",
                          (wid,str(root),project.stamp(root),w["rev"]))
            else:
                c.execute("DELETE FROM watches WHERE work=?",(wid,))
        self.cache.pop(wid,None)
        return True

    def poll(self,wid,inspect=None):
        with self.store.db() as c:
            w=work(c,wid)
            direct=w["mode"]=="project"
            if direct:
                if w["expires"]<=now() or w["access"]!="http":
                    return None
                g=project._live_grant(c,w,remote=False)
                if g["closed"]:return None
                rev=g["disk_rev"]
            else:
                r=one(c,"SELECT * FROM watches WHERE work=?",wid)
                if not r:return None
                g=dict(root=r["root"],directory_id=r["stamp"])
                rev=r["rev"]
            names=[p for p in paths(c,w,rev) if not p.lower().endswith(".pdf.txt")]
            if inspect is not None:
                require(inspect in names,"SCOPE","仅允许核对已选文件")
                names=[inspect]
            require(len(names)<=4000,"SIZE","目录追踪最多 4000 个已选文件")
            root=project.disk_root(self.store,g)
            key=(str(root),g["directory_id"],rev,w["rev"])
            cache=self.cache.get(wid)
            if not cache or cache[0]!=key:
                cache=self.cache[wid]=(key,{})
            if len(self.cache)>8:self.cache.pop(next(iter(self.cache)))
            changed=[]
            for name in names:
                path=root/relative(name)
                status=""
                try:
                    require(local_path(path)==path,"LINK","文件无法核对")
                    st=path.lstat()
                    require(st.st_nlink==1 and not linked(st),"LINK","文件无法核对")
                    sig=(st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
                    cached=cache[1].get(name)
                    if not inspect and cached and sig==cached[0] and time.monotonic()-cached[2]<30:
                        status=cached[1]
                    else:
                        body=safe_text(read_regular(path).decode("utf-8-sig"))
                        base=file_at(c,w,name,rev)
                        current=file_at(c,w,name,missing=True)
                        if inspect:
                            return edits.diff_entry(name,current,body)
                        if body!=base and (direct or body!=current):
                            status="冲突" if base!=current else "已修改"
                        cache[1][name]=(sig,status,time.monotonic())
                except FileNotFoundError:
                    status="已移除"
                except (OSError,UnicodeError,Fault):
                    status="不可读取"
                if inspect:raise Fault("WATCH",status)
                if status:changed.append(dict(path=name,status=status))
            return dict(files=changed,total=len(names),direct=direct,root=root.name)
