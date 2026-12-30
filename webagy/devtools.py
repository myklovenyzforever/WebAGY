"""Local development grants, cancellation, idempotency and tested publication."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor,TimeoutError
import base64
import json
import re
import time
import threading
from . import computer as fs,dev_snapshot as snap,dev_runtime as rt,dev_git,github_cli
from . import drive_ops as ops,drive_paths as dp,local_tests,progress,env_run,execution_guard as once
from .guard import Fault,require,digest
from .store import now,flag,set_flag,one,uid,js

GH={"github_pull_request","github_pr_checks","github_runs"}
TESTS={"run_python_tests":"python","run_node_tests":"node"}
SCRIPTS={"run_python_file":"python","run_node_file":"node"}
PATCH="apply_tested_patch"
ENV_TESTS={"run_pytest":"pytest","run_npm_test":"npm_test","run_npm_build":"npm_build"}
ENV_INSPECT="inspect_project_environment"
ENV_TOOLS=set(ENV_TESTS)|{ENV_INSPECT}
LONG=set(TESTS)|set(SCRIPTS)|set(ENV_TESTS)|{PATCH}
WORKERS=ThreadPoolExecutor(max_workers=2,thread_name_prefix="local-dev")
SYNC_SECONDS=7.5
# A retry only needs to prove snapshot identity, not a third execution slot.
ADMISSIONS=threading.BoundedSemaphore(2)
TOOLS=GH|LONG|{ENV_INSPECT,"get_development_result","inspect_dev_environment","git_status","git_diff","search_disk_text"}
ERROR="请在 WebAGY → 这台电脑选择读写盘，打开所有对话和免导入开发"
CONFLICT="操作期间源码已变化，结果不适用于当前磁盘，请重新核对"


def repo_config(c):
    encoded=flag(c,"dev_github")
    return fs.unprotect(base64.b64decode(encoded,validate=True)) if encoded else {}


def authorized(store,c,work,family):
    require(store.development and work and work==flag(c,"dev_work")==flag(c,"disk_auto_work"),
            "DEVELOPMENT",ERROR)
    return store.live(c,work,family)


def management(desk,method,args):
    """Only the desktop pipe can enable a remote repository, never MCP."""
    f=desk.current()
    require(args.get("confirm") is True,"CONFIRM","请在本机核对开发权限")
    if method in {"files-dev-stop","files-gh-stop"} and set(args)=={"confirm"}:
        desk.repo_preview=None
        desk.preview=None
        with f.db(True) as c:
            if method=="files-dev-stop":fs.clear_development(c)
            else:c.execute("DELETE FROM flags WHERE key IN ('dev_github','dev_grant')")
        return True
    with f.db() as c:
        sel=f.selection(c)
        require(sel and sel[2],"DEVELOPMENT",ERROR)
        family,_,work=sel
        authorized(f,c,work,family)
    if method=="files-gh-review" and set(args)=={"repository","confirm"}:
        desk.repo_preview=None
        repo=github_cli.repo_name(args["repository"])
        def valid():
            with f.db() as c:authorized(f,c,work,family)
        config=github_cli.query(f,"identity",repo,None,valid)
        valid()
        token=uid("review")
        desk.repo_preview=(token,sel,now()+180000,config)
        return {"token":token,"repository":config["repository"]}
    if method=="files-gh-allow" and set(args)=={"token","confirm"}:
        pending=desk.repo_preview
        desk.repo_preview=None
        require(pending and pending[0]==args["token"] and pending[1]==sel and pending[2]>now(),
                "REPO","请在桌面重新核对目标仓库")
        with f.db(True) as c:
            authorized(f,c,work,family)
            set_flag(c,"dev_github",base64.b64encode(fs.protect(pending[3])).decode("ascii"))
            set_flag(c,"dev_grant",uid("github"))
        return True
    raise Fault("CONFIRM","开发权限请求无效")


def project_boundary(c,paths,root):
    directory=snap.confirm_root(paths,root)[1]
    for row in c.execute("""SELECT g.root FROM project_grants g JOIN works w ON w.id=g.work
             AND w.epoch=g.epoch WHERE w.access='http' AND w.mode='project' AND w.expires>?""",(now(),)):
        from pathlib import Path
        base=Path(row[0])
        require(not (base==directory or base in directory.parents or directory in base.parents),
                "PROJECT","该范围与受测试保护的授权项目重叠，请先在本机核对该工作")


class Run:
    def __init__(self,store,op,args,family,*,admit=lambda:None):
        self.store,self.op,self.args,self.family=store,op,args,family
        self.start=now()
        self.last_check=0
        self.last_frame=0
        self.root=snap.root_name(args["directory"]) if "directory" in args else ""
        self.names=[self.root] if self.root else []
        if self.root and args.get("entry"):
            self.names.append(snap.file_name(args["entry"]))
        self.entry=None
        self.lease=""
        self.replay=None
        self.project=None
        self.tree=None
        with store.db() as c:
            self.work=flag(c,"dev_work")
            self.use_env=bool(store.environments and self.work and self.work==flag(c,"env_work"))
            if op in GH:self.lease=flag(c,"dev_grant")
            self.paths=self.check(c)
            if op in ENV_TOOLS or op==PATCH and args.get("suite") not in {"python","node"}:
                require(self.use_env,"ENVIRONMENT",env_run.ENV_ERROR)
        # Snapshot outside the database write lock. Execute exactly this immutable
        # input, never rescan a newer version under the prior execution's key.
        if op in LONG and op!=PATCH:
            self.tree=snap.capture(self.paths,self.root,self.stop)
        with store.db(True) as c:
            self.check(c)
            if op in GH:
                self.repo=repo_config(c)
                self.names=[self.repo["repository"]]
                if "number" in args:self.names.append("#"+str(args["number"]))
                require(one(c,"SELECT count(*) FROM disk_ops WHERE op LIKE 'github_%' AND at>?",now()-60000)[0]<20,
                        "BUSY","GitHub 查询较频繁，请稍后再试")
            req=fp=None
            if op==PATCH:
                key=args["request_key"]
                require(type(key) is str and re.fullmatch(r"[A-Za-z0-9._-]{6,100}",key),
                        "KEY","修改需要一个独立的 6–100 位操作编号")
                req=digest(js([family,self.work,key]))
                fp=digest(js([op,args]))
                row=one(c,"SELECT * FROM disk_ops WHERE request=?",req)
                if row:
                    require(row["fingerprint"]==fp,"KEY_CONFLICT","此编号已用于其他修改")
                    once.visible(c,row["id"])
                    if once.IN_FLIGHT.get() is not None:
                        self.replay=once.job_alias(c,row["id"],digest(js([self.work,family])),None,fp)
                        return
                    if row["state"]=="running" and now()-row["at"]<fs.DEV_TIMEOUT:
                        self.replay={"state":"running","operation_id":row["id"],"replayed":True}
                        return
                    require(row["state"]=="done" and row["result"],"REVIEW","该操作已执行或处理中，请核对本机记录")
                    self.replay={**json.loads(row["result"]),"replayed":True}
                    return
            if op in LONG:
                scope=digest(js([self.work,family]))
                version=self.tree.metadata()["snapshot"] if self.tree else ""
                key=once.intent(scope,op,args,version)
                alias=once.alias_by_key(c,req,fp)
                earlier=alias["target"] if alias else once.owner(c,key)
                if earlier:
                    self.replay=once.job_alias(c,earlier,scope,req,fp)
                    return
                if op==PATCH:
                    # Varying the test suite must not start a second publication
                    # or claim the newly requested test ran.
                    effect=once.intent(scope,"publish_patch",{"directory":args["directory"],"edits":args["edits"]})
                    require(not once.owner(c,effect),"DUPLICATE","同一批修改已请求不同的验证方式。未再次测试或写入，请核对结果。")
            admit()  # No journal entry or execution fence on an exhausted pool.
            self.entry=fs._audit(c,op,"running",self.names,req=req,fp=fp)
            if op in LONG:
                once.reserve(c,key,self.entry)
                if op==PATCH:once.reserve(c,effect,self.entry)
                c.execute("DELETE FROM dev_results WHERE expires<=?",(now(),))
                c.execute("INSERT INTO dev_results VALUES(?,?,?,NULL)",
                          (self.entry,digest(js([self.work,family])),now()+86400000))

    def check(self,c):
        paths=authorized(self.store,c,self.work,self.family)
        if self.use_env:
            require(flag(c,"env_work")==self.work,"ENVIRONMENT",env_run.ENV_ERROR)
        if self.op in GH:
            require(self.lease and flag(c,"dev_grant")==self.lease,"GITHUB","仅限桌面单独核对并授权的 GitHub 仓库")
        if self.root:project_boundary(c,paths,self.root)
        return paths

    def stop(self,force=False):
        t=time.monotonic()
        if not force and t-self.last_check<.16:return
        self.last_check=t
        with self.store.db() as c:self.check(c)
        require(now()-self.start<(fs.DEV_TIMEOUT if self.use_env else 240000),"TIMEOUT","操作超出时限，已停止")

    def details(self,body=None,log=""):
        body=body or {}
        info={"names":self.names,"elapsed":max(0,now()-self.start)}
        if log:info["log"]=log[-5500:]
        for k in ("state","total","passed","exit_code","error","runtime","files","suite","environment",
                  "dependencies","outputs","stages","evidence","test_evidence"):
            if k in body:info[k]=body[k]
        return fs.protect(info)

    def started(self):
        t=now()
        with self.store.db(True) as c:
            c.execute("""INSERT INTO local_starts VALUES(?,1,?,?) ON CONFLICT(entry)
              DO UPDATE SET launches=launches+1,last_ms=excluded.last_ms""",(self.entry,t,t))

    def live(self,text):
        if time.monotonic()-self.last_frame<.25:return
        self.last_frame=time.monotonic()
        try:
            dp.protect_text(text)
            with self.store.db(True) as c:
                self.check(c)
                c.execute("UPDATE disk_ops SET entry=? WHERE id=? AND state='running'",
                          (self.details(log=text),self.entry))
        except Exception:pass

    def finish(self,c,answer):
        self.check(c)
        report=answer["tests"] if self.op==PATCH else answer
        summary={**report,**answer}
        reply={"operation_id":self.entry,**answer}
        if self.op in LONG:
            c.execute("UPDATE dev_results SET reply=? WHERE id=?",(fs.protect(reply),self.entry))
        # Only non-sensitive acknowledgement metadata needs to be replayable.
        receipt={k:v for k,v in reply.items() if k in {"operation_id","state","snapshot","written_count"}}
        receipt.update({k:report[k] for k in ("total","passed") if k in report})
        c.execute("UPDATE disk_ops SET state='done',entry=?,amount=?,result=? WHERE id=?",
                  (self.details(summary,report.get("log","")),len(js(self.args))+len(js(reply)),
                   js(receipt) if self.op==PATCH else None,self.entry))
        return reply

    def publish(self,tree,changes,answer):
        paths=self.paths
        names=[change.path for change in changes]
        self.names=names
        backup=fs.protect({"roots":paths.granted,"records":ops.pack(changes)})
        with fs.LOCK,paths.lock(*names):
            self.stop(True)
            # Retest the entire source fingerprint, not just paths receiving writes.
            current=snap.capture(paths,self.root,self.stop)
            require(current.versions==tree.versions and tree.stamp==current.stamp,"CHANGED",CONFLICT)
            if self.project:self.project.verify()
            self.stop(True)
            with self.store.db(True) as c:
                self.check(c)
                used=one(c,"SELECT COALESCE(SUM(length(recovery)),0) FROM disk_ops")[0]
                require(used+len(backup)<=fs.MAX_JOURNAL,"FULL","恢复空间不足，未写回")
                c.execute("UPDATE disk_ops SET state='pending',entry=?,recovery=? WHERE id=?",
                          (self.details(),backup,self.entry))
            with self.store.db(True) as c:
                granted=self.check(c)
                for name in names:fs.require_writable(c,granted,"write_file",{"path":name})
                with ops.publish(paths,changes):
                    answer.update(state="written",written_count=len(changes),
                                  versions={name:ops.version(change.after) for name,change in zip(names,changes)})
                    result=self.finish(c,answer)
                    c.commit()
                    return result

    def perform(self):
        op,a=self.op,self.args
        if op=="inspect_dev_environment":
            result=rt.versions(self.store,self.stop)
            if self.store.environments:
                result["project_environments"]=self.use_env
                if self.use_env:
                    result.update(execution="Temporary offline AppContainer copies. Restricted child processes only for npm.",
                                  tests=["unittest","node:test","pytest","npm test","npm run build"])
                    result["limits"].update(operation_seconds=fs.DEV_TIMEOUT//1000,dependencies_mib=900,dependency_files=48000)
            with self.store.db() as c:
                result.update(github_repository=repo_config(c).get("repository"),
                              development_drives=[k+":/" for k,v in self.paths.granted.items() if v["mode"]=="write"])
        elif op in GH:
            result=github_cli.inspect(self.store,self.repo,op,a.get("number"),self.stop)
        else:
            tree=self.tree or snap.capture(self.paths,self.root,self.stop)
            info=tree.metadata()
            if self.use_env and (op in LONG or op==ENV_INSPECT):
                self.project=env_run.Project(self.store,self.paths,tree,self.stop)
            if op==ENV_INSPECT:
                result={**info,**self.project.describe()}
            elif op=="search_disk_text":
                result={**info,**snap.search(tree,a["query"],a.get("offset",0))}
            elif op in ("git_status","git_diff"):
                if op=="git_diff":snap.file_name(a["path"])
                result={**info,**dev_git.inspect(self.store,self.paths,tree,self.stop,
                        name=a.get("path"),offset=a.get("offset",0))}
            elif op==PATCH:
                kind=env_run.language(a["suite"],a["edits"]) if self.project else a["suite"]
                changes,updated=snap.plan(self.paths,tree,kind,a["edits"])
                if self.project:
                    tests=self.project.run(updated,a["suite"],kind=kind,science=a.get("science",False))
                else:
                    tests=rt.native(self.store,updated,a["suite"],self.stop,science=a.get("science",False))
                result={**info,"state":"failed","written_count":0,"tests":tests}
                if tests["state"]=="ok":
                    return self.publish(tree,changes,result)
            else:
                require(op in SCRIPTS or op in TESTS or op in ENV_TESTS,"OP","未开放该开发操作")
                kind=SCRIPTS.get(op) or TESTS.get(op) or ENV_TESTS[op]
                if op in SCRIPTS:require(a.get("entry"),"ENTRY","必须指定相对源码入口")
                opts=dict(entry=a.get("entry",""),args=a.get("arguments"),test=a.get("test_file",""),science=a.get("science",False))
                if self.project:
                    report=self.project.run(tree.files,kind,**opts)
                    self.project.verify()
                else:report=rt.native(self.store,tree.files,kind,self.stop,**opts)
                result={**info,**report}
        self.stop(True)
        with self.store.db(True) as c:return self.finish(c,result)

    def failed(self,exc):
        with self.store.db(True) as c:
            error=dp.public_error(exc)
            if self.op in LONG:
                c.execute("UPDATE dev_results SET reply=? WHERE id=?",
                          (fs.protect({"error":error.code,"message":error.message}),self.entry))
            c.execute("""UPDATE disk_ops SET state=CASE WHEN state='pending' THEN 'uncertain' ELSE 'blocked' END,
                         entry=? WHERE id=? AND state IN ('running','pending')""",
                      (self.details({"error":dp.public_error(exc).code}),self.entry))


def poll(store,family,operation_id,wait_seconds=4):
    require(type(operation_id) is str and re.fullmatch(r"entry_[A-Za-z0-9_-]{24}",operation_id) and
            type(wait_seconds) is int and 0<=wait_seconds<=7,"JOB","请输入已返回的开发操作编号和 0–7 秒等待时间")
    deadline=time.monotonic()+wait_seconds
    while True:
        with store.db() as c:
            work=flag(c,"dev_work")
            paths=authorized(store,c,work,family)
            scope=digest(js([work,family]))
            alias=one(c,"SELECT * FROM execution_alias WHERE id=? AND scope=?",operation_id,scope)
            if alias:require(once.available_alias(c,alias),"JOB","该次请求已移除或已过期")
            target=alias["target"] if alias else operation_id
            row=one(c,"""SELECT r.reply,d.at,d.entry,d.state FROM dev_results r JOIN disk_ops d ON d.id=r.id
                        WHERE r.id=? AND r.scope=? AND r.expires>? AND NOT EXISTS
                        (SELECT 1 FROM hidden_history h WHERE h.seq=d.rowid AND h.at=d.at)""",
                    target,scope,now())
            require(row,"JOB","结果已移除、超过 24 小时或不属于当前开发授权")
            from .task_paths import job
            job(c,operation_id)
            require(row["state"]!="undone","UNDONE","这次变更已在桌面撤销，请重新核对磁盘")
            detail=fs.unprotect(row["entry"])
            if row["reply"]:
                body=fs.unprotect(row["reply"])
                if "error" in body:raise Fault(body["error"],body["message"])
                paths.root(dp.parts(detail["names"][0])[0])
                if alias:return once.job_hit(c,target,scope,operation_id)
                return body
            elapsed=now()-row["at"]
            require(elapsed<fs.DEV_TIMEOUT,"INTERRUPTED","操作已中断，请核对当前文件和本机记录")
            if time.monotonic()>=deadline:
                return {"operation_id":operation_id,"state":"running","elapsed_ms":elapsed,
                        **({"replayed":True,"executed":False} if alias else {})}
        time.sleep(.20)


def execute(run):
    try:
        sink=progress._sink.set(run.live if run.op in LONG else None)
        starts=progress._starts.set(run.started if run.op in LONG else None)
        try:return run.perform()
        except BaseException as e:
            run.failed(e)
            raise
        finally:
            progress._starts.reset(starts)
            progress._sink.reset(sink)
    finally:local_tests.SLOTS.release()


def invoke(store,op,arguments,family,*,defer=False):
    require(op in TOOLS and family and store.development and (store.environments or op not in ENV_TOOLS),
            "ACCESS","需要匹配版本的开发权限")
    if op=="get_development_result":return poll(store,family,**arguments)
    from .task_paths import bind
    arguments=bind(store,family,arguments,("directory",))
    if (op=="inspect_dev_environment" or op in once.CLI_READS) and once.IN_FLIGHT.get() is not None:
        def flags():
            with store.db() as c:
                work=flag(c,"dev_work")
                paths=authorized(store,c,work,family)
                if op in GH:require(flag(c,"dev_grant"),"GITHUB","未授权 GitHub 查询")
                if op in {"git_status","git_diff"}:project_boundary(c,paths,snap.root_name(arguments["directory"]))
                return work,flag(c,"dev_grant"),flag(c,"env_work")
        current=flags()
        def verify():
            require(current==flags(),"ACCESS","权限已变化，请重新核对")
        fingerprint=once.intent(current,op,arguments)
        return once.probe((str(store.base),store.prefix,family,fingerprint,op),verify,
                          lambda:_start(store,op,arguments,family,defer))
    return _start(store,op,arguments,family,defer)


def _start(store,op,arguments,family,defer):
    acquired=False
    def admit():
        nonlocal acquired
        acquired=local_tests.SLOTS.acquire(blocking=False)
        require(acquired,"BUSY","隔离执行器忙，请稍后再试")
    require(ADMISSIONS.acquire(timeout=2),"BUSY","正在核对并行请求，请稍后再试")
    try:
        run=Run(store,op,arguments,family,admit=admit)
        if run.replay:return run.replay
        task=WORKERS.submit(execute,run) if defer and op in LONG else None
    except BaseException:
        if acquired:local_tests.SLOTS.release()
        raise
    finally:ADMISSIONS.release()
    if task is None:return execute(run)
    try:return task.result(timeout=SYNC_SECONDS)
    except TimeoutError:
        if task.done():return task.result()
        run.stop(True)
        return {"state":"running","operation_id":run.entry}
