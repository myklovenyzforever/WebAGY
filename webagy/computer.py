"""Local per-volume permissions for the unified, versioned WebAGY MCP application."""
from __future__ import annotations
import json
from pathlib import Path
import re
import threading
import zlib
from . import consent, drive_ops as ops, drive_paths as dp, execution_guard as once
from .guard import DATA, ROOT, Fault, digest, local_path, require
from .store import flag, js, now, one, set_flag, uid

V2="/v2"
V3="/v3"
PREFIX="/v4"
DEV_TIMEOUT=600000
RESOURCE=PREFIX+"/mcp"
META="/.well-known/oauth-protected-resource"+RESOURCE
ISSUER_META="/.well-known/oauth-authorization-server"+PREFIX
LOCK=threading.RLock()
SCHEMA="""
CREATE TABLE IF NOT EXISTS disk_gate(
 id INTEGER PRIMARY KEY CHECK(id=1), work TEXT, family TEXT, until_ms INTEGER, roots TEXT, active INTEGER);
CREATE TABLE IF NOT EXISTS disk_ops(
 id TEXT PRIMARY KEY, at INTEGER NOT NULL, op TEXT NOT NULL, state TEXT NOT NULL, entry BLOB,
 request TEXT UNIQUE, fingerprint TEXT, result TEXT, recovery BLOB, amount INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS dev_results(
 id TEXT PRIMARY KEY REFERENCES disk_ops ON DELETE CASCADE, scope TEXT NOT NULL, expires INTEGER NOT NULL, reply BLOB);
"""
MAX_JOURNAL=1024*1024*1024


def protect(obj):
    import win32crypt
    return win32crypt.CryptProtectData(zlib.compress(js(obj).encode(),1),"WebAGY Files",None,None,None,1)


def unprotect(blob):
    import win32crypt
    return json.loads(zlib.decompress(win32crypt.CryptUnprotectData(blob,None,None,None,1)[1]))


class FileStore:
    """The same DB serializes permission changes, OAuth revocation and file publication."""
    prefix=PREFIX
    unified=True
    def __init__(self,owner,*,prefix=PREFIX):
        require(prefix in (V2,V3,PREFIX),"VERSION","未知的本机连接版本")
        self.prefix=prefix
        self.development=prefix in (V3,PREFIX)
        self.environments=prefix==PREFIX
        self.owner=owner
        self.base=owner.base
        self.db=owner.db
        require(local_path(self.base)==self.base,"PATH","本机存储目录异常")
        consent.setup(self)
        try:self.target=consent.audience(self,*consent.settings(self))
        except (OSError,Fault):self.target=None
        with self.db(setup=True) as c:c.executescript(SCHEMA)
        self.fixture=None
        if self.base!=DATA:
            require(ROOT/"out" in self.base.resolve().parents,"TEST","非正式存储不可访问真实磁盘")
            self.fixture=self.base/"drive-fixtures"
            for drive in ("R","S"):
                (self.fixture/drive).mkdir(parents=True,exist_ok=True)

    def available(self):
        if self.fixture:
            return {k:{"stamp":dp._identity(self.fixture/k),"kind":"fixture"} for k in ("R","S")}
        return dp.volumes()

    def selection(self,c):
        t=now()
        rows=c.execute("""SELECT g.family,cl.expires FROM oauth_grants g JOIN oauth_clients cl
              ON cl.id=g.client AND cl.audience=g.audience WHERE g.kind='refresh' AND g.audience=?
              AND g.expires>? AND cl.expires>?""",(self.target,t,t)).fetchall()
        current=one(c,"SELECT work FROM disk_gate WHERE id=1 AND active=1")
        return (rows[0][0],rows[0][1],current[0] if current else None) if len(rows)==1 else None

    def live(self,c,ref,family):
        task=once.IN_FLIGHT.get()
        if task and task.get("task_work"):
            require(task["task_work"]==ref,"TASK","本次磁盘授权已变化，请重新核对任务路径")
        row=one(c,"""SELECT d.* FROM disk_gate d JOIN oauth_grants g ON g.family=d.family
              JOIN oauth_clients cl ON cl.id=g.client AND cl.audience=g.audience WHERE d.id=1
              AND d.active=1 AND d.work=? AND d.family=? AND g.audience=? AND d.until_ms>? AND g.kind='refresh'
              AND g.expires>? AND cl.expires>?""",ref,family,self.target,now(),now(),now())
        require(row and family and ref,"ACCESS","本次文件工作未授权、引用不符或已到期，请在 WebAGY 的「这台电脑」核对")
        roots=json.loads(row["roots"])
        require(roots and all(r.get("mode") in ("read","write") for r in roots.values()),
                "ACCESS","请重新核对各盘的访问权限")
        return dp.Paths(roots,self.fixture)


def open_grant(store,roots,minutes,modes,all_chats,selection,development=False,environments=False):
    require(type(environments) is bool and (not environments or (store.environments and development is True)),
            "ENVIRONMENT","本机环境需新版连接并明确开启免导入开发")
    require(type(development) is bool and (not development or (store.development and all_chats is True)),
            "DEVELOPMENT","免导入开发需要新版连接和所有对话授权")
    require(type(all_chats) is bool and roots and roots==store.available() and type(minutes) is int
            and minutes in (0,60,480,1440),"SCOPE","磁盘列表或授权时长已变化，请重新核对")
    require(type(modes) is dict and set(modes)==set(roots)
            and all(mode in ("off","read","write") for mode in modes.values()),
            "SCOPE","请逐盘核对访问权限")
    approved={k:{**v,"mode":modes[k]} for k,v in roots.items() if modes[k]!="off"}
    require(not development or any(r["mode"]=="write" for r in approved.values()),
            "DEVELOPMENT","请先选定至少一个允许读写的开发盘")
    require(approved,"SCOPE","请至少选择一个磁盘，或使用暂停访问")
    with store.db(True) as c:
        require(selection and selection==store.selection(c) and store.target==consent.audience(store,*consent.settings(store)),
                "OAUTH","连接或权限已变化，请先确认新版 WebAGY 已关联，再重新核对磁盘")
        family,hard,_=selection
        until=min(now()+minutes*60000,hard) if minutes else hard
        wid=uid("disk")
        c.execute("INSERT OR REPLACE INTO disk_gate VALUES(1,?,?,?,?,1)",(wid,family,until,js(approved)))
        set_flag(c,"disk_auto_work",wid if all_chats else "")
        clear_development(c)
        if development:set_flag(c,"dev_work",wid)
        if environments:set_flag(c,"env_work",wid)
    return {"linked":True}


def clear_development(c):
    # A 0.10 database may be revoked before the first 0.11 FileStore opens.
    # Its disk_gate already exists, but it has never stored a development result.
    if one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='dev_results'"):
        c.execute("DELETE FROM dev_results")
    c.execute("DELETE FROM flags WHERE key IN ('dev_work','env_work','dev_github','dev_grant')")


def disable(c):
    clear_development(c)
    c.execute("UPDATE disk_gate SET active=0,work=NULL,family=NULL,until_ms=0,roots='{}'")
    c.execute("DELETE FROM flags WHERE key='disk_auto_work'")


def pause(store):
    # Pausing disk access must never invalidate the shared OAuth connection.
    with store.db(True) as c:disable(c)


def summary(store):
    """Small local indicator. Never enumerate drives or decrypt activity here."""
    t=now()
    with store.db() as c:
        row=one(c,"""SELECT d.work,d.roots,MIN(d.until_ms,g.expires,cl.expires) AS deadline
                FROM disk_gate d JOIN oauth_grants g ON g.family=d.family
                JOIN oauth_clients cl ON cl.id=g.client AND cl.audience=g.audience
                WHERE d.active=1 AND g.kind='refresh' AND g.audience=? AND d.until_ms>?
                AND g.expires>? AND cl.expires>?""",store.target,t,t,t)
        if not row:return None
        return {"allChats":row["work"]==flag(c,"disk_auto_work",""),"until":row["deadline"],
                "development":store.development and flag(c,"dev_work")==row["work"],
                "environments":store.environments and flag(c,"env_work")==row["work"],
                "writable":any(v.get("mode")=="write" for v in json.loads(row["roots"]).values())}


def status(store,*,before=0,recoverable=False):
    require(type(before) is int and 0<=before<2**63 and type(recoverable) is bool,
            "PAGE","无法读取这一页本机记录")
    about=consent.description(store)
    with store.db() as c:
        row=one(c,"SELECT * FROM disk_gate WHERE id=1")
        live=False
        if row and row["family"] and about.get("expires"):
            try:
                store.live(c,row["work"],row["family"])
                live=True
            except Fault:pass
        entries=[]
        page=c.execute("""SELECT rowid AS cursor,id,op,at,state,entry,length(recovery) n,amount
              FROM disk_ops WHERE rowid<? AND (?=0 OR recovery IS NOT NULL) AND
                  (?=1 OR NOT EXISTS(SELECT 1 FROM hidden_history h WHERE h.seq=disk_ops.rowid AND h.at=disk_ops.at))
              ORDER BY rowid DESC LIMIT 31""",(before or (2**63-1),recoverable,recoverable)).fetchall()
        for r in page[:30]:
            try:info=unprotect(r["entry"])
            except Exception:info={}
            state="interrupted" if r["state"]=="running" and now()-r["at"]>DEV_TIMEOUT else r["state"]
            entries.append(dict(id=r["id"],op=r["op"],at=r["at"],state=state,paths=info.get("names",[]),
                     canUndo=bool(r["n"]) and r["state"] in ("done","pending","uncertain"),
                     bytes=r["n"] or 0,chars=r["amount"],
                     details={k:info[k] for k in ("elapsed","log","state","total","passed","exit_code","error","runtime","files","suite","outputs","dependencies","environment","stages","evidence","test_evidence") if k in info}))
        used,count=one(c,"SELECT COALESCE(SUM(length(recovery)),0),COUNT(*) FROM disk_ops WHERE recovery IS NOT NULL")
        total=one(c,"SELECT COALESCE(SUM(amount),0) FROM disk_ops WHERE NOT EXISTS(SELECT 1 FROM hidden_history h WHERE h.seq=disk_ops.rowid AND h.at=disk_ops.at)")[0]
        legacy=one(c,"SELECT COUNT(*) FROM oauth_grants WHERE kind=\'refresh\' AND audience<>? AND expires>?",store.target,now())[0]
        result={"active":live,"linked":bool(about.get("grants")),"url":about.get("url",""),"legacy":bool(legacy),
                "codeUntil":about.get("until",0),"stage":about.get("stage","closed"),
                "records":entries,"bytes":used,"backups":count,
                "cap":MAX_JOURNAL,"chars":total,"fixture":bool(store.fixture),
                "allChats":bool(live and row["work"] and row["work"]==flag(c,"disk_auto_work","")),
                "older":page[29]["cursor"] if len(page)>30 else None}
        if live:
            result["development"]=store.development and row["work"]==flag(c,"dev_work","")
            result["environments"]=bool(result["development"] and store.environments and row["work"]==flag(c,"env_work",""))
            if result["development"]:
                from .devtools import repo_config
                result["repository"]=repo_config(c).get("repository","")
            result.update(work=row["work"],until=min(row["until_ms"],about["expires"]),
                drives=sorted(json.loads(row["roots"])),modes={k:v["mode"] for k,v in json.loads(row["roots"]).items()})
        return result


def _audit(c,op,state,names,**kw):
    key=uid("entry")
    c.execute("""INSERT INTO disk_ops(id,at,op,state,entry,request,fingerprint,recovery,amount)
            VALUES(?,?,?,?,?,?,?,?,?)""",(key,now(),op,state,protect({"names":names}),kw.get("req"),
              kw.get("fp"),kw.get("backup"),kw.get("amount",0)))
    from .turn_trace import note_journal
    note_journal(key)
    return key


def require_writable(c,paths,op,args):
    # Copy reads the source. Moving must have permission to remove it as well.
    targets=[] if op=="copy_file" else [args["path"]]
    if op in ("move_file","copy_file"):targets.append(args["destination"])
    projects=[Path(r[0]) for r in c.execute("""SELECT g.root FROM project_grants g
             JOIN works w ON w.id=g.work AND w.epoch=g.epoch WHERE w.access='http'
             AND w.mode='project' AND w.expires>?""",(now(),))]
    for name in targets:
        drive,bits=dp.parts(name)
        require(paths.granted.get(drive,{}).get("mode")=="write","READ_ONLY",
                "该盘未开放写入，请在 WebAGY → 这台电脑核对读写范围")
        p=paths.root(drive).joinpath(*bits)
        require(not any(p==base or base in p.parents for base in projects),"PROJECT",
                "此目录受项目测试保护，请使用已授权的项目工具")


def invoke(store,op,arguments,family):
    """Only a verified file OAuth family and the desktop-issued work may use the Files API."""
    from .task_paths import bind
    args=bind(store,family,dict(arguments),("path","destination"))
    ref=args.pop("work_ref","")
    require(type(ref) is str and len(ref)<=90 and family,"ACCESS","请使用桌面生成的文件工作引用")
    require(op in ops.READ_OPS|ops.WRITE_OPS,"OP","未知文件操作")
    with store.db() as c:
        # A supplied, stale reference is never silently replaced. All subsequent
        # checks are pinned to the resolved work, including after a slow read.
        if not ref:ref=flag(c,"disk_auto_work","")
        paths=store.live(c,ref,family)
        names=[]
        for k in ("path","destination"):
            if k not in args:continue
            args[k]=paths.expand(args[k])
            dp.parts(args[k])
            names.append(args[k])
        if op in ops.WRITE_OPS:
            box=once.IN_FLIGHT.get()
            if box and box.get("task_root"):
                require(all(n.rstrip("/")!=box["task_root"] for n in names),"TASK","不能修改或移除任务路径根目录本身")
            require_writable(c,paths,op,args)
    if op in ops.READ_OPS:
        def read():
            data=ops.read(paths,op,args)
            with store.db(True) as c:
                store.live(c,ref,family)
                _audit(c,op,"done",names,amount=len(js(arguments))+len(js(data)))
            return data
        if op=="list_drives" and once.IN_FLIGHT.get() is not None:
            def verify():
                with store.db() as c:
                    current=store.live(c,ref,family)
                    for letter in current.granted:current.root(letter)
            return once.probe((str(store.base),store.prefix,family,ref,op),verify,read)
        return read()
    key=args.get("request_key","")
    require(type(key) is str and re.fullmatch(r"[A-Za-z0-9._-]{6,100}",key),"KEY","修改需要一个 6–100 位的独立操作编号")
    req=digest(js([family,ref,key]))
    fp=digest(js([op,args]))
    scope=digest(js([ref,family]))
    intent=once.intent(scope,op,args)
    with LOCK:
        with store.db(True) as c:
            paths=store.live(c,ref,family)
            row=one(c,"SELECT * FROM disk_ops WHERE request=?",req)
            if row:
                require(row["fingerprint"]==fp,"KEY_CONFLICT","编号已经由另一操作使用")
                once.visible(c,row["id"])
                require(row["state"]=="done" and row["result"],"REVIEW","已有操作记录，先核对本机恢复记录")
                if once.IN_FLIGHT.get() is not None:
                    return once.file_hit(c,row["id"],scope,None,fp)
                return {**json.loads(row["result"]),"replayed":True}
            alias=once.alias_by_key(c,req,fp)
            earlier=alias["target"] if alias else once.owner(c,intent)
            if earlier:return once.file_hit(c,earlier,scope,req,fp)
        with paths.lock(*names):
            changes=ops.plan(paths,op,args)
            backup=protect({"roots":paths.granted,"records":ops.pack(changes)})
            with store.db(True) as c:
                store.live(c,ref,family)
                require(not once.alias_by_key(c,req,fp),"REVIEW",once.REVIEW)
                used=one(c,"SELECT COALESCE(SUM(length(recovery)),0) FROM disk_ops")[0]
                require(used+len(backup)<=MAX_JOURNAL,"FULL","恢复空间不足，写入前已停止，请在桌面检查备份")
                row_id=_audit(c,op,"pending",names,req=req,fp=fp,backup=backup)
                once.reserve(c,intent,row_id)
            answer=dict(state="applied",operation_id=row_id,version=ops.version(changes[0].after))
            try:
                # Journal commits before touching a file. Revocation and publication
                # then serialize on this database's write lock across desktop and service.
                with store.db(True) as c:
                    current=store.live(c,ref,family)
                    require_writable(c,current,op,args)
                    with ops.publish(paths,changes):
                        store.live(c,ref,family)
                        c.execute("UPDATE disk_ops SET state='done',result=?,amount=? WHERE id=?",
                              (js(answer),len(js(arguments))+len(js(answer)),row_id))
                        # A failed database commit must still enter publish's rollback.
                        c.commit()
                return answer
            except BaseException:
                with store.db(True) as c:
                    c.execute("UPDATE disk_ops SET state='uncertain' WHERE id=? AND state='pending'",(row_id,))
                raise


def undo(store,entry):
    """Local recovery remains possible after revocation. Never reachable through MCP."""
    with LOCK,store.db(True) as c:
        row=one(c,"SELECT state,recovery FROM disk_ops WHERE id=?",entry)
        require(row and row["recovery"] and row["state"] in ("done","pending","uncertain"),"RECOVERY","此操作不可撤销")
        info=unprotect(row["recovery"])
        paths=dp.Paths(info["roots"],store.fixture)
        names=[r["path"] for r in info["records"]]
        with paths.lock(*names):
            inverse=ops.invert(paths,info["records"])
            with ops.publish(paths,inverse):
                c.execute("UPDATE disk_ops SET state='undone',recovery=NULL WHERE id=?",(entry,))
                _audit(c,"undo","done",names)
                c.commit()
    return True


class Desk:
    def __init__(self,owner):
        self.files=FileStore(owner)
        self.v2=FileStore(owner,prefix=V2)
        self.v3=FileStore(owner,prefix=V3)
        self.preview=None
        self.repo_preview=None

    def current(self):
        with self.files.db() as c:
            return next((f for f in (self.files,self.v3,self.v2) if f.selection(c)),self.files)

    def description(self):
        latest=consent.description(self.files)
        active=self.current()
        return {**latest,"legacy":active is not self.files or bool(consent.description(self.files.owner).get("grants")),
                "usingV2":active is self.v2,"usingV3":active is self.v3}

    def desk_status(self,args):
        active=self.current()
        data=status(active,**args)
        data.update(supportsEnv=active.environments,usingV2=active is self.v2,usingV3=active is self.v3)
        if active is not self.files:
            latest=consent.description(self.files)
            data.update(legacy=True,linked=False,url=latest["url"],
                        codeUntil=latest["until"],stage=latest["stage"])
        return data

    def call(self,method,args):
        f=self.files
        if method=="files-task-path":
            from .task_paths import create
            return create(f,args)
        if method=="files-close-task-paths":
            from .task_paths import close
            return close(f,args)
        if method=="files-status" and not set(args)-{"before","recoverable"}:return self.desk_status(args)
        if method in ("files-gh-review","files-gh-allow","files-gh-stop","files-dev-stop"):
            from .devtools import management
            return management(self,method,args)
        if method=="files-prepare":
            require(args=={"confirm":True} and args["confirm"] is True,"CONFIRM","请在本机开始文件应用注册")
            about=consent.description(f)
            require(about.get("configured"),"HOST","请核对本机 HTTPS 配置")
            if not about.get("grants") and about["stage"]=="closed":
                consent.prepare_registration(f)
            return True
        if method=="files-preview" and not args:
            f=self.current()
            roots=f.available()
            require(roots,"VOLUME","暂时没有可访问的本地磁盘")
            with f.db() as c:
                selection=f.selection(c)
                previous=one(c,"SELECT roots,until_ms FROM disk_gate WHERE active=1 AND id=1 AND family=?",
                             selection[0]) if selection else None
                saved=json.loads(previous["roots"]) if previous and previous["until_ms"]>now() else {}
            self.preview=(uid("scope"),roots,now()+300000,selection,f)
            return dict(drives=sorted(roots),token=self.preview[0],linked=bool(selection),supportsDev=f.development,supportsEnv=f.environments,
                        modes={k:saved[k]["mode"] if k in saved and saved[k].get("stamp")==v["stamp"]
                               else "off" for k,v in roots.items()})
        if method=="files-arm":
            prev=self.preview
            self.preview=None
            require(prev and args.get("token")==prev[0] and prev[2]>now() and args.get("confirm") is True
                    and set(args)-{"development","environments"}=={"token","minutes","modes","allChats","confirm"},"CONFIRM","请重新核对这台电脑的磁盘和授权范围")
            return open_grant(prev[4],prev[1],args["minutes"],args["modes"],args["allChats"],prev[3],args.get("development",False),args.get("environments",False))
        if method=="files-cancel" and args=={"confirm":True} and args["confirm"] is True:
            consent.cancel_registration(f)
            return True
        if method=="files-undo":
            require(set(args)=={"entry","confirm"} and args["confirm"] is True,"CONFIRM","请先核对要撤销的记录")
            return undo(f,args["entry"])
        if method=="files-forget":
            require(set(args)=={"entry","confirm"} and args["confirm"] is True,"CONFIRM","请先核对要移除的恢复副本")
            with f.db(True) as c:
                removed=c.execute("""UPDATE disk_ops SET recovery=NULL
                    WHERE id=? AND state='done' AND recovery IS NOT NULL""",(args["entry"],))
                require(removed.rowcount==1,"RECOVERY","恢复副本已更新或操作尚待核对")
            return True
        require(args=={"confirm":True} and args["confirm"] is True and method in ("files-stop","files-revoke"),
                "CONFIRM","请核对文件管理操作")
        self.preview=None
        pause(f)
        return True
