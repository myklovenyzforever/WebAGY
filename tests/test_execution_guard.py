"""No real accounts, drives or project directories. Assert *physical* invocation counts."""
import asyncio
import concurrent.futures
import json
import threading
import unittest
from unittest.mock import patch
from . import test_devtools as dt,test_computer as files,test_turn_trace as chat
from .support import Fixture
from .test_history_bin import erase
from webagy import computer as fs, devtools as dev, dev_runtime as rt, env_run
from webagy import execution_guard as guard, native, store, disk_history, turn_trace
from webagy.guard import Fault
from webagy.desktop import Controller

WORK=dt.WORK
OWNER="devfixture"
REPORT={"state":"ok","exit_code":0,"total":3,"passed":3,"log":"unique test diagnostics"}
def repeated(n,func):
    start=threading.Barrier(n)
    def worker(i):
        start.wait(10)
        return func(i)
    with concurrent.futures.ThreadPoolExecutor(n) as pool:
        return list(pool.map(worker,range(n)))


class Effects(dt.DirectFixture,unittest.TestCase):
    def environments(self):
        p=self.d.call("files-preview",{})
        self.d.call("files-arm",dict(token=p["token"],confirm=True,minutes=60,
                    modes={"R":"read","S":"write"},allChats=True,development=True,environments=True))

    def write(self,op="create_file",**args):
        return fs.invoke(self.f,op,args,OWNER)

    def test_redirected_desktop_alias_never_scans_users_or_replaces_data(self):
        dest=self.f.fixture/"S"/"Redirected"/"Desktop"
        dest.mkdir(parents=True)
        alias="@Desktop/pelican-bicycle.html"
        html="<!doctype html><svg></svg>"
        with patch.object(fs.dp,"known_desktop",side_effect=AssertionError("real desktop")),patch.object(fs.dp.os,"scandir",side_effect=AssertionError):
            paths=self.write("list_drives")["known_folders"]
            self.assertEqual(paths["desktop"],dict(path="@Desktop/",mode="write",example_file="@Desktop/example.html"))
            saved=self.write(path=alias,text=html,request_key="one-key")
            self.assertEqual((dest/"pelican-bicycle.html").read_text(),html)
            self.assertEqual(self.write("read_file",path=alias)["text"],html)
            again=self.write(path="s:/redirected/desktop/pelican-bicycle.html",text=html,request_key="second-key")
            self.assertTrue(again["replayed"])
            self.assertNotEqual(saved["operation_id"],again["operation_id"])
            with self.assertRaises(Fault):self.write(path=alias,text="different",request_key="third-key")
            fs.undo(self.f,saved["operation_id"])
            self.assertFalse((dest/"pelican-bicycle.html").exists())
            with self.assertRaises(Fault):self.write(path=alias,text=html,request_key="fourth-key")
            with self.assertRaises(Fault):self.write("remove_empty_folder",path="@Desktop",request_key="fifth-key")
        self.assertTrue(dest.is_dir())

    def test_desktop_denies_invalid_paths_protected_files_and_readonly_drive(self):
        dest=self.f.fixture/"S"/"Redirected"/"Desktop"
        dest.mkdir(parents=True)
        for n,name in enumerate(("../evil.txt","foo:bad","/x.md","my-key.pem","a.cmd","AppData/test.txt","..\\fake.txt","token.txt")):
            with self.assertRaises(Fault):self.write(path="@Desktop/"+name,text="blocked",request_key="attempt-"+str(n))
        self.arm(development=False,write=False)
        self.assertEqual(self.write("list_drives")["known_folders"]["desktop"]["mode"],"read")
        with self.assertRaises(Fault):self.write(path="@Desktop/read.html",text="blocked",request_key="readonly")
        self.assertFalse(list(dest.iterdir()))

    def test_parallel_file_publication_once_even_with_distinct_keys_and_restart(self):
        args=dict(path="S:/demo/fresh.txt",text="only one")
        with patch.object(fs.ops,"publish",wraps=fs.ops.publish) as publish:
            replies=repeated(8,lambda i:self.write(**args,request_key=f"fresh-file-{i}"))
            self.assertEqual(sum(not r.get("replayed") for r in replies),1)
            self.assertEqual(publish.call_count,1)
            self.f=fs.FileStore(store.Store(self.home))
            self.assertTrue(self.write(**args,request_key="after-restart")["replayed"])
            with self.assertRaises(Fault):self.write(path="S:/other.txt",text="swap",request_key="after-restart")
            self.assertEqual(publish.call_count,1)
        with self.s.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM disk_ops WHERE op='create_file'").fetchone()[0],1)
            self.assertNotIn("fresh.txt",str([tuple(x) for x in c.execute("SELECT * FROM execution_fences")]))

    def test_hard_delete_keeps_semantic_fence_and_recovery(self):
        args=dict(path="S:/demo/result.txt",text="result")
        original=self.write(**args,request_key="create-result")
        ctrl=Controller(self.s)
        ctrl.handle("history-purge",erase(ctrl,ctrl.disk_history.view({})["groups"][0]["key"]))
        for key in ("create-result","other-name"):
            with self.assertRaises(Fault):self.write(**args,request_key=key)
        self.assertEqual(fs.status(self.f)["backups"],1)
        fs.undo(self.f,original["operation_id"])
        self.assertFalse((self.path/"result.txt").exists())
        with self.assertRaises(Fault):self.write(**args,request_key="post-undo")

    def test_distinct_key_tested_patch_and_reordered_edits_run_once(self):
        (self.path/"second.py").write_bytes(b"value=3")
        more=dict(path="second.py",old="3",new="4",version=fs.dp.checksum(b"value=3"))
        with patch.object(rt,"native",return_value=REPORT) as run,patch.object(fs.ops,"publish",wraps=fs.ops.publish) as write:
            data=repeated(2,lambda i:self.batch("parallel-%d"%i,[self.edit,more] if i else [more,self.edit]))
            self.assertEqual((run.call_count,write.call_count),(1,1))
            self.assertEqual(sum(not r.get("replayed") for r in data),1)
            self.assertNotEqual(data[0]["operation_id"],data[1]["operation_id"])
            self.assertNotIn("unique test diagnostics",str(next(d for d in data if d.get("replayed"))))
            self.assertEqual((self.path/"second.py").read_text(),"value=4")
            again=self.batch("new-client-key",[more,self.edit])
            self.assertTrue(again["replayed"])
            self.assertEqual((run.call_count,write.call_count),(1,1))

    def test_failed_and_pending_tasks_are_not_started_again(self):
        with patch.object(rt,"native",side_effect=TimeoutError("synthetic")) as run:
            with self.assertRaises(TimeoutError):self.invoke("run_node_tests",directory=WORK)
            with self.assertRaises(Fault):self.invoke("run_node_tests",directory=WORK)
            self.assertEqual(run.call_count,1)
        with patch.object(rt,"native",return_value={**REPORT,"state":"failed","exit_code":1}) as run:
            a=self.invoke("run_python_tests",directory=WORK)
            b=self.invoke("run_python_tests",directory=WORK)
            self.assertEqual(b["state"],"failed")
            self.assertTrue(b["replayed"])
            self.assertNotEqual(a["operation_id"],b["operation_id"])
            self.assertEqual(run.call_count,1)

    def test_run_matches_exact_source_query_and_local_one_time_release(self):
        with patch.object(rt,"native",return_value=REPORT) as run:
            a=self.invoke("run_python_file",directory=WORK,entry="units.py")
            b=self.invoke("run_python_file",directory="s:\\demo\\",entry="units.py",arguments=[])
            self.assertTrue(b["replayed"])
            self.assertNotIn("log",b)
            self.assertNotEqual(a["operation_id"],b["operation_id"])
            self.assertNotIn("log",dev.poll(self.f,OWNER,b["operation_id"],0))
            self.f=fs.FileStore(store.Store(self.home))
            self.assertTrue(self.invoke("run_python_file",directory=WORK,entry="units.py")["replayed"])
            self.assertEqual(run.call_count,1)
            ctrl=Controller(self.s)
            g=ctrl.disk_history.view({"group":"all"})["page"]["rows"][0]
            self.assertTrue(g["reRunnable"])
            choice=dict(seq=g["seq"],at=g["at"],confirm=True)
            self.assertTrue(ctrl.handle("history-allow-next",choice))
            with self.assertRaises(Fault):ctrl.handle("history-allow-next",choice)
            self.assertEqual(run.call_count,1)
            self.invoke("run_python_file",directory=WORK,entry="units.py")
            self.assertEqual(run.call_count,2)
            self.invoke("run_python_file",directory=WORK,entry="units.py",arguments=["v2"])
            self.assertEqual(run.call_count,3)
            (self.path/"units.py").write_text("updated=100")
            self.invoke("run_python_file",directory=WORK,entry="units.py")
            self.assertEqual(run.call_count,4)

    def test_two_simultaneous_scripts_or_suites_get_independent_handles_one_physical_run(self):
        self.environments()
        tasks=[("run_python_file",dict(entry="units.py")),("run_node_file",dict(entry="a.mjs")),
               ("run_python_tests",{}),("run_node_tests",{}),("run_pytest",{}),("run_npm_test",{}),("run_npm_build",{})]
        for op,options in tasks:
            with self.subTest(op=op),patch.object(env_run.Project,"run",return_value=REPORT) as run:
                a,b=repeated(2,lambda i:self.invoke(op,directory=WORK,**options))
                self.assertEqual(run.call_count,1)
                self.assertNotEqual(a["operation_id"],b["operation_id"])
                cached=next(r for r in (a,b) if r.get("replayed"))
                self.assertFalse(cached["executed"])
                end=dev.poll(self.f,OWNER,cached["operation_id"],0)
                self.assertEqual((end["state"],end["total"]),("ok",3))
                self.assertNotIn("log",end)
                with self.assertRaises(Fault):dev.poll(self.f,"other",cached["operation_id"],0)
                with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM disk_ops WHERE op=?",(op,)).fetchone()[0],1)

    def test_deferred_duplicates_cannot_resume_after_archive_or_expiry(self):
        self.environments()
        barrier=threading.Event()
        def slow(*args,**kw):
            barrier.wait(6)
            return REPORT
        args=dict(directory=WORK)
        with patch.object(env_run.Project,"run",side_effect=slow) as run,patch.object(dev,"SYNC_SECONDS",.02):
            a=dev.invoke(self.f,"run_npm_build",args,OWNER,defer=True)
            try:
                b=dev.invoke(self.f,"run_npm_build",args,OWNER,defer=True)
                self.assertTrue(b["replayed"])
                self.assertEqual(b["state"],"running")
                self.assertNotEqual(a["operation_id"],b["operation_id"])
            finally:barrier.set()
            self.assertEqual(dev.poll(self.f,OWNER,b["operation_id"],5)["state"],"ok")
            ctrl=Controller(self.s)
            ref=erase(ctrl,ctrl.disk_history.view({})["groups"][0]["key"])
            with self.assertRaises(Fault):dev.poll(self.f,OWNER,b["operation_id"],0)
            with self.assertRaises(Fault):self.invoke("run_npm_build",directory=WORK)
            ctrl.handle("history-purge",ref)
            with self.assertRaises(Fault):self.invoke("run_npm_build",directory=WORK)
            self.assertEqual(run.call_count,1)


    def test_changing_suite_does_not_restart_publication(self):
        self.environments()
        with patch.object(env_run.Project,"run",return_value={**REPORT,"state":"failed"}) as launched:
            self.batch()
            with self.assertRaises(Fault) as err:
                self.invoke(dev.PATCH,directory=WORK,request_key="fresh-patch",edits=[self.edit],suite="pytest")
            self.assertEqual(err.exception.code,"DUPLICATE")
            self.assertEqual(launched.call_count,1)

    def test_read_cli_burst_never_returns_sibling_output_or_reuses_a_revoked_grant(self):
        self.allow()
        secret="synthetic-private-output"
        with patch.object(dev.dev_git,"inspect",return_value={"diff":secret}) as git,patch.object(dev.github_cli,"inspect",return_value={"runs":[secret]}) as gh:
            token=turn_trace.IN_FLIGHT.set({})
            try:
                for op,args in (("git_status",dict(directory=WORK)),("git_diff",dict(directory=WORK,path="units.py")),
                                ("github_runs",{}),("github_pr_checks",dict(number=2)),("github_pull_request",dict(number=2))):
                    first=self.invoke(op,**args)
                    second=self.invoke(op,**args)
                    self.assertIn(secret,str(first))
                    self.assertNotIn(secret,str(second))
                    self.assertTrue(second["replayed"])
                    self.assertFalse(second["executed"])
                self.invoke("git_diff",directory=WORK,path="units.py",offset=1)
                self.invoke("github_pr_checks",number=5)
                self.assertEqual((git.call_count,gh.call_count),(3,4))
                self.d.call("files-gh-stop",{"confirm":True})
                with self.assertRaises(Fault):self.invoke("github_runs")
                self.d.call("files-dev-stop",{"confirm":True})
                with self.assertRaises(Fault):self.invoke("git_status",directory=WORK)
            finally:turn_trace.IN_FLIGHT.reset(token)


class Gateway(Fixture,unittest.IsolatedAsyncioTestCase):
    asyncSetUp=files.HttpFiles.asyncSetUp
    invoke=files.HttpFiles.invoke
    servers=files.HttpFiles.servers
    connect=files.HttpFiles.connect
    grant=files.HttpFiles.grant
    request=chat.ReceiptHTTP.request

    def enable(self):
        info=self.c.handle("files-preview",{})
        self.c.handle("files-arm",dict(token=info["token"],minutes=60,modes={"R":"read","S":"write"},
                         allChats=True,development=True,environments=True,confirm=True))

    async def test_real_pattern_four_dispatches_two_probes_no_cross_chat(self):
        async with self.servers():
            auth=await self.connect()
            self.enable()
            with patch.object(fs.ops,"read",wraps=fs.ops.read) as probes,patch.object(rt,"versions",return_value={"limits":{}}) as versions:
                a,b=await asyncio.gather(*(self.request(auth,"list_drives") for _ in range(2)))
                c,d=await asyncio.gather(*(self.request(auth,"inspect_dev_environment",r["webagy_receipt"]) for r in [b,a]))
                self.assertEqual((probes.call_count,versions.call_count),(1,1))
                self.assertEqual(len({r["webagy_receipt"] for r in (a,b,c,d)}),4)
                self.assertTrue(c["linked_previous"] and d["linked_previous"])
                native.handle(self.s,chat.message(1,chat.A,[c["webagy_receipt"]],[[0]]))
                first=chat.view(self.s,chat.A)
                self.assertEqual(first["count"],2)
                index=disk_history.Index(self.s)
                self.assertEqual(index.view({})["unlinked"],2)
                native.handle(self.s,chat.message(2,chat.B,[d["webagy_receipt"]],[[0]]))
                second=chat.view(self.s,chat.B)
                self.assertEqual(second["count"],2)
                self.assertFalse({r["seq"] for r in first["rows"]}&{r["seq"] for r in second["rows"]})
                self.assertEqual(index.view({})["unlinked"],0)
                self.assertEqual(index.view({"group":"all"})["page"]["kinds"]["reuse"],2)
                self.c.handle("files-stop",dict(confirm=True))
                await self.request(auth,"list_drives",error=True)
                await self.request(auth,"inspect_dev_environment",error=True)
                self.assertEqual((probes.call_count,versions.call_count),(1,1))

    async def test_operation_id_alone_anchors_exact_chain_never_duplicate_target(self):
        async with self.servers():
            auth=await self.connect()
            self.grant()
            a=await self.request(auth,"list_drives")
            first=await self.request(auth,"create_file",a["webagy_receipt"],path="S:/file.txt",text="X",request_key="first-key")
            b=await self.request(auth,"list_drives")
            second=await self.request(auth,"create_file",b["webagy_receipt"],path="S:/file.txt",text="X",request_key="second-key")
            self.assertTrue(second["replayed"])
            native.handle(self.s,chat.message(1,chat.A,[first["operation_id"]],[[0]]))
            native.handle(self.s,chat.message(2,chat.B,[second["operation_id"]],[[0]]))
            self.assertEqual(chat.view(self.s,chat.A)["count"],2)
            self.assertEqual(chat.view(self.s,chat.B)["count"],2)
            self.assertEqual(disk_history.Index(self.s).view({})["mirror"]["conflicts"],0)
            self.assertEqual(fs.status(self.app.files)["backups"],1)


    async def test_transport_comparisons_are_local_only_no_raw_id_ever_logged(self):
        from .test_mcp import call
        async with self.servers():
            auth=await self.connect()
            self.grant()
            values=[]
            for i,key in enumerate(("private-rpc-A","private-rpc-A","private-rpc-B")):
                payload=call("list_drives",**({"after_receipt":values[-1]["webagy_receipt"]} if i==2 else {}))
                reply=await self.invoke(auth,dict(payload,id=key))
                result=json.loads(reply["content"][0]["text"])
                self.assertNotIn("rpcMatch",result)
                values.append(result)
            with self.s.db() as db:
                traces=[tuple(v) for v in db.execute("SELECT * FROM bridge_calls ORDER BY serial")]
                self.assertNotIn("private-rpc",str(traces))
            page=disk_history.Index(self.s).view(dict(group="all",oldest=True))["page"]
            details=[v["details"] for v in page["rows"] if v["kind"]=="reuse"]
            self.assertEqual(len(details),2)
            self.assertTrue(details[0]["rpcMatch"] and details[0]["keyMatch"])
            self.assertFalse(details[1]["rpcMatch"] or details[1]["keyMatch"])

    async def test_redirected_desktop_through_http_only_synthetic_no_enumeration(self):
        async with self.servers():
            auth=await self.connect()
            self.grant()
            dest=self.app.files.fixture/"S"/"Redirected"/"Desktop"
            dest.mkdir(parents=True)
            html="<!doctype html><meta charset=utf-8><title>临时验收</title><svg></svg>"
            with patch.object(fs.dp,"known_desktop",side_effect=AssertionError("real desktop")),patch.object(fs.dp.Paths,"listing",side_effect=AssertionError("scanning")):
                current=await self.request(auth,"list_drives")
                info=current["known_folders"]["desktop"]
                self.assertEqual(info["mode"],"write")
                path=info["path"]+"pelican-bicycle.html"
                made=await self.request(auth,"create_file",current["webagy_receipt"],path=path,text=html,request_key="desktop-write")
                again=await self.request(auth,"create_file",made["webagy_receipt"],path=path,text=html,request_key="other-request")
                check=await self.request(auth,"file_info",again["webagy_receipt"],path=path)
                self.assertEqual((check["bytes"],check["version"]),(len(html.encode("utf8")),made["version"]))
                self.assertEqual((dest/"pelican-bicycle.html").read_text(encoding="utf8"),html)
                self.assertFalse(again["executed"])
                self.assertNotIn("Redirected",str([current,made,again,check]))
                native.handle(self.s,chat.message(1,chat.A,[check["webagy_receipt"]],[[0]],questions=["将 HTML 放到桌面"]))
                result=chat.view(self.s,chat.A)
                self.assertEqual((result["count"],result["batches"],result["kinds"]["reuse"]),(4,1,1))
                self.assertEqual(result["questions"],{1:"将 HTML 放到桌面"})
            fs.undo(self.app.files,made["operation_id"])
            self.assertFalse((dest/"pelican-bicycle.html").exists())

    async def test_same_request_key_is_not_shared_between_web_conversations(self):
        async with self.servers():
            auth=await self.connect()
            self.enable()
            changes=dict(path="S:/one.txt",text="unique content",request_key="same-file-key")
            ids=[(await self.request(auth,"create_file",**changes))["operation_id"] for _ in range(3)]
            changes["request_key"]="alias-file-key"
            ids.extend([(await self.request(auth,"create_file",**changes))["operation_id"] for _ in range(2)])
            self.assertEqual(len(set(ids)),5)
            native.handle(self.s,chat.message(1,chat.A,[ids[0]],[[0]]))
            native.handle(self.s,chat.message(2,chat.B,ids[1:],[[0,1,2,3]]))
            self.assertEqual(chat.view(self.s,chat.A)["count"],1)
            self.assertEqual(chat.view(self.s,chat.B)["count"],4)
            self.assertEqual(fs.status(self.app.files)["backups"],1)
            with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM disk_ops WHERE op='create_file'").fetchone()[0],1)

    async def test_retire_only_replayed_handle_then_purge_original_stays_live(self):
        async with self.servers():
            auth=await self.connect()
            self.enable()
            root=self.app.files.fixture/"S"/"web"
            root.mkdir()
            (root/"calc.py").write_text("v=1")
            with patch.object(env_run.Project,"run",return_value=REPORT) as launched:
                a,b=[await self.request(auth,"run_pytest",directory="S:/web") for _ in range(2)]
                native.handle(self.s,chat.message(1,chat.A,[a["operation_id"]],[[0]]))
                native.handle(self.s,chat.message(2,chat.B,[b["operation_id"]],[[0]]))
                target=erase(self.c,"c"+chat.B[:32])
                await self.request(auth,"get_development_result",error=True,operation_id=b["operation_id"])
                self.c.handle("history-restore",target)
                summary=await self.request(auth,"get_development_result",operation_id=b["operation_id"])
                self.assertTrue(summary["replayed"])
                self.assertNotIn("log",summary)
                erase(self.c,"c"+chat.B[:32])
                self.c.handle("history-empty",dict(check=self.c.handle("history-overview",{})["check"],confirm=True))
                await self.request(auth,"get_development_result",error=True,operation_id=b["operation_id"])
                ok=await self.request(auth,"get_development_result",operation_id=a["operation_id"])
                self.assertEqual(ok["log"],REPORT["log"])
                self.assertEqual(launched.call_count,1)

class EnvIdentity(unittest.TestCase):
    def test_directory_size_only_never_hides_file_changes(self):
        from types import SimpleNamespace
        import stat
        from webagy.env_sources import identity
        def stamp(kind=stat.S_IFDIR,**updates):
            return identity(SimpleNamespace(**(dict(st_mode=kind,st_dev=2,st_ino=33,st_mtime_ns=12,
                       st_size=0,st_nlink=1,st_file_attributes=16)|updates)))
        self.assertEqual(stamp(),stamp(st_size=4096))
        self.assertNotEqual(stamp(),stamp(stat.S_IFREG))
        self.assertNotEqual(stamp(stat.S_IFREG),stamp(stat.S_IFREG,st_size=2))
        for field in ("st_ino","st_dev","st_file_attributes","st_mtime_ns","st_nlink"):
            self.assertNotEqual(stamp(),stamp(**{field:55}))

