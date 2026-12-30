"""Desktop-only JSON pipes. No HTTP routes expose these management operations."""
from __future__ import annotations

import argparse
import json
import re
import secrets
import sqlite3
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

from . import __version__, compare, consent, edits, jobs, native, live, loop, project, local_tests
from . import workspace, companion, quotas, dashboard, setup
from .demo import example
from .engine import Engine, file_page
from .guard import DATA, ROOT, Fault, label, require, scan, linked
from .store import (Store, all_rows, file_at, flag, history, js, now, one, paths, set_flag, uid, version, work)


class Controller:
    def __init__(self,store):
        self.store = store
        self.engine = Engine(store)
        self.watcher=workspace.Watcher(store)
        self.pending = None
        self.project_preview = None
        self.file_desk = None
        from .disk_history import Index
        self.disk_history=Index(store)
        self.runner_ready = bool(jobs.runner(store))
        self.wasi_ready = loop.ready()
        self.reconciled = now()
        self.setup_busy = False
        self.setup_result = None
        self.setup_preview = None

    def computer(self):
        if self.file_desk is None:
            from .computer import Desk
            self.file_desk=Desk(self.store)
        return self.file_desk

    def handle(self, method, args):
        s = self.store
        wid = args.get("work")
        if method.startswith("files-"):
            result=self.computer().call(method,args)
            if method=="files-status":
                service=live.status(s.base)
                result["service"]={**service,"filesSupported":service.get("version") in {__version__,"0.15.0","0.12.0","0.12.1"}}
            return result
        if method=="desk-session":return workspace.session(s,wid,args)
        if method=="quota-status":
            return {**quotas.read(s.base), "host": companion.status(s.base)}
        if method=="setup-environment":return {**self.handle("oauth-status",{}),**setup.inspect_environment(s.base)}
        if method in ("setup-preview","setup-create"):
            require(not self.setup_busy,"CF_BUSY","正在核对 Cloudflare，请等待当前操作完成")
            require(set(args)==({"token","hostname"} if method=="setup-preview" else
                                {"token","hostname","confirm"}),"CF_INPUT","配置参数无效")
            if method=="setup-create":require(args["confirm"] is True,"CF_CONFIRM","请先核对域名并确认创建")
            self.setup_busy=True
            self.setup_result=None
            def configure():
                try:
                    if method=="setup-preview":
                        self.setup_preview=None
                        plan=setup.inspect(args["token"],args["hostname"])
                        self.setup_preview=setup.verified_plan(plan,args["token"])
                        self.setup_result={"ready":True,"hostname":plan["hostname"],"zone":plan["zone"]["name"]}
                    else:
                        bundle=self.setup_preview
                        self.setup_preview=None
                        plan=setup.preview_verified(bundle,args["token"])
                        require(setup.hostname(args["hostname"])==plan["hostname"],"CF_PLAN","域名已更改，请重新检测")
                        self.setup_result=setup.create(args["token"],plan,s.base)
                except Fault as error:
                    self.setup_result={"error":error.message,"code":error.code}
                except Exception:
                    self.setup_result={"error":"Cloudflare 配置失败，未保存 Token。请核对网络和权限后重试","code":"CF_FAILED"}
                finally:
                    self.setup_busy=False
            threading.Thread(target=configure,daemon=True).start()
            return {"busy":True}
        if method=="setup-result":
            return self.setup_result if not self.setup_busy and self.setup_result is not None else {"busy":True}
        if method=="quota-refresh":
            require(s.base==DATA and args=={"gesture":True},"HOST","请在本机用量旁点击刷新")
            from .quota_click import start
            return start(s.base)
        if method=="quota-control":
            require(set(args)=={"action","confirm"} and args["confirm"] is True, "QUOTA","请先确认本机操作")
            if args["action"] in ("register","unregister"):
                return companion.configure(s.base,args["action"])
            return quotas.control(s.base,args["action"])
        if method=="companion-path":
            require(s.base==DATA, "HOST", "测试环境不可读取正式安装位置")
            return str(ROOT/"companion")
        if method=="open-extensions":
            require(s.base==DATA and args=={"gesture":True},"HOST","请从本机向导打开")
            import subprocess
            chrome=setup.chrome_path()
            require(chrome,"CHROME","请在 Chrome 地址栏输入 chrome://extensions")
            subprocess.Popen([chrome,"chrome://extensions/"],creationflags=subprocess.CREATE_NO_WINDOW)
            return True
        if method=="open-extension-folder":
            require(s.base==DATA and args=={"gesture":True},"HOST","请从本机向导打开")
            import os
            os.startfile(str(ROOT/"companion"))
            return True
        if method=="open-usage":
            require(s.base==DATA and args=={"gesture":True}, "HOST","请从本机用量页打开")
            import os
            os.startfile("https://gemini.google.com/usage")
            return True
        if method=="meter":return workspace.usage(s,wid,args.get("period","all"))
        if method=="work-status":return dashboard.preflight(s,args)
        if method=="ledger":return dashboard.ledger(s,args)
        if method=="disk-log":return self.disk_history.log(args)
        if method in ("history-task-targets","history-task-file"):
            from .local_filing import assign_task
            return assign_task(self.disk_history,args,preview=method=="history-task-targets")
        if method in ("history-targets","history-file","history-unfile"):
            from .local_filing import handle as file_locally
            return file_locally(self.disk_history,method,args)
        if method=="history-dismiss":
            from .observed import dismiss
            return dismiss(self.disk_history,args)
        if method=="forget-questions":
            require(args=={"confirmed":True} and args["confirmed"] is True,"CONFIRM","请先核对问题清除范围")
            with s.db(True) as c:
                from . import observed
                observed.clean(c)
                c.execute("DELETE FROM turn_questions")
                c.execute("UPDATE task_paths SET question=NULL WHERE question IS NOT NULL")
            return True
        if method=="history-allow-next":
            from .execution_guard import allow_next
            return allow_next(s,args)
        if method in ("history-preview","history-remove","history-bin","history-restore","history-purge",
                      "history-overview","history-empty","history-permanent"):
            from . import history_bin
            if method=="history-overview":return history_bin.overview(s)
            if method=="history-empty":return history_bin.empty(s,args)
            if method=="history-permanent":return history_bin.remove(self.disk_history,args,permanent=True)
            if method=="history-bin":return history_bin.listing(s)
            if method=="history-restore":return history_bin.restore(s,args)
            if method=="history-purge":return history_bin.purge(s,args)
            return history_bin.remove(self.disk_history,args,preview=method=="history-preview")
        if method=="forget-sidebar":
            from .chat_mirror import clear
            require(args=={"confirmed":True},"CONFIRM","请确认清除本机对话列表")
            return clear(s)
        if method=="revoke-http-work":
            require(set(args)=={"confirm","expected"} and args["confirm"] is True,
                    "CONFIRM","请核对要收回的 HTTP 工作授权")
            total=s.revoke_http(args["expected"])
            self.handle("files-stop",{"confirm":True})
            return total
        if method=="stream":return workspace.live(s,wid)
        if method=="editor-path":
            from .guard import relative
            return relative(args["path"])
        if method=="editor-save":return workspace.save(s,wid,args)
        if method=="watch-set":return self.watcher.settings(wid,args)
        if method=="watch":return self.watcher.poll(wid,args.get("path"))
        if method=="updates":
            # Only compare local release filenames. Never execute or install a package.
            latest=tuple(map(int,__version__.split(".")))
            for candidate in (ROOT/"out").glob("WebAGY-*-windows-x64.zip"):
                match=re.fullmatch(r"WebAGY-(\d{1,5})\.(\d{1,5})\.(\d{1,5})-windows-x64\.zip",candidate.name)
                if match and not linked(candidate.lstat()) and candidate.is_file():
                    latest=max(latest,tuple(map(int,match.groups())))
            return {"local":".".join(map(str,latest)),"current":__version__}
        if method=="state":
            if now()-self.reconciled>30_000:
                s.reconcile()
                self.reconciled=now()
            data = s.state(wid)
            data.update({"version":__version__, "runner":self.runner_ready,"wasi":self.wasi_ready,
                         "engines":local_tests.engines(),"bridge":dashboard.bridge(s,wid)})
            if "activity" in args:
                try:
                    data["activity"]=self.disk_history.view(args["activity"])
                    bridge=data["bridge"]
                    bridge["last_http"]=max(bridge["last_http"],data["activity"]["last_http"])
                except (OSError,sqlite3.Error):
                    data["activity"]={"error":True,"groups":[],"total":0,"live":0}
            if self.file_desk or (s.base/"owner.json").is_file():
                from .computer import summary
                try:
                    disks=summary(self.computer().current())
                    if disks:data["bridge"]["drives"]=disks
                except Exception:
                    # A locked or damaged file store should neither hide the
                    # warning nor block recovery from the main desktop.
                    data["bridge"]["drives"]={"unknown":True}
            return data
        if method=="project-preview":
            self.project_preview=None
            selection=project.preview(s,wid,args["checkpoint"],args["epoch"],args["folder"])
            self.project_preview=selection
            return {k:v for k,v in selection.items() if k not in ("stamp","family")}
        if method=="project-grant":
            pr=self.project_preview
            self.project_preview=None
            require(pr and args["token"]==pr["token"] and wid==pr["work"] and args.get("confirm") is True,
                    "PROJECT","请重新选择并确认真实项目目录")
            return project.grant(s,pr,args["engine"],args["minutes"],args.get("entry",""))
        if method=="project-undo":
            return project.undo(s,wid,args["checkpoint"],args["disk"])
        if method=="example":
            return example(s)
        if method=="oauth-status":
            from .computer import summary
            combined=self.computer().current()
            return {**self.computer().description(),
                    "drives":summary(combined),"service":live.status(s.base),"trial":live.trial_status(s),
                    "development":loop.example_status(s),"wasi":self.wasi_ready}
        if method=="network-open":
            result=live.begin(s.base)
            with s.db(True) as c:set_flag(c,"shortcut_paused","0")
            return result
        if method=="network-close":
            with s.db(True) as c:set_flag(c,"shortcut_paused","1")
            return live.stop(s.base)
        if method=="network-resume":
            require(args=={"shortcut":True} and s.base==DATA,"LIVE","仅允许当前工作台快捷方式恢复")
            return live.resume(s)
        if method=="network-trial":
            return live.trial(s)
        if method=="development-example":
            return loop.example(s)
        if method=="wasi-check":
            return loop.baseline(s,wid,args["checkpoint"])
        if method=="project-retest":
            require(set(args)=={"work","checkpoint","epoch"},"SCOPE","仅可复测授权时选定的环境与程序")
            return project.desktop_retest(s,wid,args["checkpoint"],args["epoch"])
        if method=="oauth-arm":
            return consent.arm(self.computer().files)
        if method=="oauth-clear":
            return consent.revoke_all(s)
        if method=="compare":
            self.pending=None
            snap=scan(Path(args["folder"]))
            meta=compare.inspect(s,wid,args["checkpoint"],snap)
            self.pending=meta["token"],snap,meta
            return meta
        if method=="submit-compare":
            require(self.pending and len(self.pending)==3 and self.pending[0]==args["token"]
                    and self.pending[2]["work"]==wid,"PREVIEW","本次比较已失效")
            plan=compare.submit(s,self.pending[2],self.pending[1],args["selected"])
            self.pending=None
            return plan
        if method=="preview":
            self.pending = None
            snap = scan(Path(args["folder"]),include_pdf=args.get("pdf") is True)
            token = uid("preview")
            self.pending = token,snap
            return {"token":token, "name":snap.name, "files":[[n,len(v.encode())] for n,v in snap.files.items()],
                    "skipped":dict(snap.excluded), "size":snap.size}
        if method in ("preview_text","import","cancel_import"):
            require(self.pending and self.pending[0]==args["token"], "PREVIEW","快照已失效")
            snap = self.pending[1]
            if method=="preview_text":
                require(len(self.pending)==2,"PREVIEW","不支持该预览")
                require(args["path"] in snap.files, "PATH","文件不存在")
                return file_page(snap.files[args["path"]],args.get("start",1),160,args.get("column",0))
            if method=="cancel_import":
                self.pending = None
                return True
            require(len(self.pending)==2,"PREVIEW","只能导入已核对的快照")
            pid = s.publish_snapshot(snap,args["title"],args["selected"])
            self.pending = None
            return pid
        if method=="new":
            return s.new_work(args["project"],args["title"],args.get("parent"))
        if method=="rename":
            return s.rename(wid,args["title"])
        if method=="delete":
            return s.delete_project(args["project"],args["name"])
        if method=="access":
            if args["channel"]!="local":
                require(type(args.get("epoch")) is int and type(args.get("checkpoint")) is str,
                        "STALE","请核对当前工作后再授权")
            if args["mode"]=="loop":
                return loop.grant(s,wid,args["checkpoint"],args["epoch"],args["channel"],args["minutes"])
            return s.access(wid,args["channel"],args["mode"],args["minutes"],
                            checkpoint=args.get("checkpoint"),expected_epoch=args.get("epoch"))
        if method=="config":
            with s.db(True) as c:
                if "follow" in args:
                    set_flag(c,"follow","1" if args["follow"] else "0")
                if "nickname" in args:
                    set_flag(c,"nickname",label(args["nickname"],40))
                if "dismiss" in args:
                    c.execute("UPDATE inbox SET resolved=1 WHERE id=?",(args["dismiss"],))
            return True
        if method=="pair":
            return native.local_pair(s,wid,args["route"])
        if method=="detach":
            return native.detach(s,wid)
        if method=="decide":
            return edits.decide(s,wid,args["plan"],args.get("accept") is True)
        if method=="decide_job":
            return jobs.decide_job(s,wid,args["job"],args.get("accept") is True)
        if method=="restore":
            return edits.restore(s,wid,args["current"],args["target"])
        if method=="invoke":
            operation = args["op"]
            require(operation in ("read_file","search_code","code_outline","run_check","analyze_file",
                                  "propose_patch","save_report","save_checkpoint","request_test"),
                    "OP","未开放此操作")
            fields = dict(args.get("fields",{}))
            fields["checkpoint_ref"] = args["checkpoint"]
            if operation in ("propose_patch","save_report","save_checkpoint","request_test"):
                fields["request_key"] = uid("desktop")
            return self.engine.call(operation,wid,**fields)
        with s.db() as c:
            w = work(c,wid)
            if method=="history":
                return history(c,wid,args["before"])
            if method=="ledger-job":
                row=one(c,"""SELECT id,kind,rev,state,report,created,finished FROM jobs
                         WHERE work=? AND id=? AND call_id=?""",wid,args["job"],args["call"])
                require(row,"JOB","当前工作没有此记录")
                return dict(row)
            if method=="artifact":
                row = one(c,"SELECT * FROM artifacts WHERE work=? AND id=?",wid,args["id"])
                require(row,"ARTIFACT","此工作无该产物")
                return dict(row)
            if method=="file":
                rev = args.get("rev",w["rev"])
                version(c,wid,rev)
                return file_at(c,w,args["path"],rev)
            if method=="change-stats":
                require(args["checkpoint"]==version(c,wid,w["rev"]),"STALE","工作版本已改变")
                names=c.execute("SELECT DISTINCT path FROM versions WHERE work=? AND rev<=?",(wid,w["rev"]))
                count=added=removed=lines=0
                for (name,) in names:
                    old=file_at(c,w,name,base=True,missing=True)
                    new=file_at(c,w,name,missing=True)
                    if old==new:continue
                    count+=1
                    # Avoid expensive diffs during refresh on large projects.
                    lines+=sum(t.count("\n")+1 for t in (old or "",new or ""))
                    if lines<=6000:
                        item=edits.diff_entry(name,old,new)
                        added+=item["added"]
                        removed+=item["removed"]
                return dict(files=count,added=added,removed=removed,exact=lines<=6000)
            if method=="diff":
                if "checkpoint" in args:
                    require(args["checkpoint"]==version(c,wid,w["rev"]),"STALE","版本变化，请刷新后再审查")
                changes = edits.diff_set(c,w,args.get("plan") or None)
                summary = [{"path":f["path"],"added":f["added"],"removed":f["removed"]} for f in changes]
                chosen = next((f for f in changes if f["path"]==args.get("path")),changes[0] if changes else None)
                return {"files":summary,"selection":chosen}
            if method=="export":
                require(args["checkpoint"]==version(c,wid,w["rev"]),"STALE","版本已改变，请重试")
                return export(s,c,w,args["kind"],args.get("id"))
        raise Fault("METHOD","未知本机操作")


def export(store,c,w,kind,aid):
    base = store.base/"exports"
    base.mkdir(exist_ok=True)
    require(not linked(base.lstat()) and base.resolve().parent==store.base.resolve(),
            "PATH","导出目录不允许链接")
    name = "WebAGY-v"+str(w["rev"])+"-"+secrets.token_hex(5)
    if kind=="copy":
        dest = base/(name+".zip")
        with zipfile.ZipFile(dest,mode="x",compression=zipfile.ZIP_DEFLATED) as ar:
            for path in paths(c,w):
                ar.writestr(path,file_at(c,w,path).encode())
    else:
        if kind=="diff":
            content = "".join(x["diff"] for x in edits.diff_set(c,w))
            require(content,"EMPTY","当前无可导出的修改")
            dest = base/(name+".patch")
        elif kind=="report":
            r = one(c,"SELECT * FROM artifacts WHERE work=? AND id=?",w["id"],aid)
            require(r,"ARTIFACT","找不到本工作产物")
            content = r["body"]
            dest = base/(name+(".md" if r["kind"]=="report" else ".json"))
        else:
            raise Fault("EXPORT","导出类型无效")
        with dest.open("xb") as f:
            f.write(content.encode("utf-8"))
    return {"name":dest.name,"relative":"local\\exports\\"+dest.name}


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--smoke",action="store_true")
    args = cli.parse_args()
    if args.smoke:
        tmp = tempfile.TemporaryDirectory(dir=ROOT/"out"/"desktop-test",prefix="ui-")
        store = Store(tmp.name)
        (store.base/"owner.json").write_text(js({"origin":"https://test.webagy.invalid","redirect_uri":"google-dcr"}),encoding="utf-8")
    else:
        store = Store(DATA)
    ctrl = Controller(store)
    # Keep navigation, state polling and revocation responsive while an offline test runs.
    output_lock=threading.Lock()
    runner=None
    watcher=None
    def reply(response):
        with output_lock:
            sys.stdout.buffer.write(js(response).encode()+b"\n")
            sys.stdout.buffer.flush()

    def dispatch(req):
        try:
            if args.smoke and req["method"]=="smoke-activity":
                from tools.smoke_activity import populate,retry_example,twin_example,natural_example
                opts=req.get("args",{})
                sample=(natural_example if opts.get("naturalExample") else twin_example if opts.get("twinExample")
                        else retry_example if opts.get("probeExample") else populate)
                payload=sample(store)
            else:
                payload = ctrl.handle(req["method"],req.get("args",{}))
            reply({"id":req["id"],"data":payload})
        except Fault as e:
            reply({"id":req.get("id"),"error":e.message,"code":e.code})
        except Exception as e:
            reply({"id":req.get("id"),"error":"本机操作失败，未返回项目内容","code":type(e).__name__})

    for line in sys.stdin.buffer:
        req = {}
        try:
            require(len(line)<=5*1024*1024,"SIZE","请求过大")
            req = json.loads(line.decode("utf-8-sig"))
            require(type(req) is dict,"MESSAGE","消息无效")
            if req["method"]=="watch" and not req["args"].get("path"):
                if watcher and watcher.is_alive():
                    reply({"id":req["id"],"data":{"busy":True}})
                else:
                    watcher=threading.Thread(target=dispatch,args=(req,))
                    watcher.start()
            elif req["method"] in ("project-retest","wasi-check","editor-save","files-gh-review"):
                require(not runner or not runner.is_alive(),"BUSY","正在运行隔离测试")
                runner=threading.Thread(target=dispatch,args=(req,))
                runner.start()
            else:
                dispatch(req)
            continue
        except Fault as e:
            response = {"id":req.get("id"),"error":e.message,"code":e.code}
        except Exception as e:
            response = {"id":req.get("id") if isinstance(req,dict) else None,
                        "error":"本机操作失败，未返回项目内容", "code":type(e).__name__}
        reply(response)
    if runner:runner.join()
    if watcher:watcher.join()
    if args.smoke:
        tmp.cleanup()


if __name__=="__main__":
    main()
