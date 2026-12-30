"""All development grants below use ephemeral databases, synthetic volumes and mock GitHub results."""
import asyncio
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_computer as cases
from tests.support import Fixture
from tests.test_mcp import INIT,LIST,call
from webagy import computer as fs,dev_snapshot as snap,dev_runtime as rt,devtools as dev,github_cli as gh,local_tests
from webagy.guard import Fault,ROOT
from webagy.store import now,flag,set_flag

WORK="S:/demo"
REPO="example/analysis"
IDENTITY={"nameWithOwner":REPO,"id":"syntheticID123"}
DIGEST="a"*40


class DirectFixture(Fixture):
    def setUp(self):
        super().setUp()
        (self.home/"owner.json").write_text(json.dumps({"origin":cases.ORIGIN,"redirect_uri":"google-dcr"}))
        self.d=fs.Desk(self.s)
        self.f=self.d.files
        self.path=self.f.fixture/"S"/"demo"
        self.path.mkdir()
        (self.path/"units.py").write_bytes(b"scale=10\r\n")
        (self.path/"test_units.py").write_bytes(b"import unittest\n")
        with self.s.db(True) as c:
            c.execute("INSERT INTO oauth_clients VALUES ('a',X'00',?,?)",(self.f.target,now()+30000000))
            c.execute("INSERT INTO oauth_grants VALUES('fake',?,'a','devfixture','refresh',?)",(self.f.target,now()+20000000))
        self.arm()
        self.edit={"path":"units.py","version":fs.dp.checksum(b"scale=10\r\n"),"old":"10","new":"100"}

    def arm(self,all_chats=True,development=True,write=True):
        p=self.d.call("files-preview",{})
        self.d.call("files-arm",dict(token=p["token"],confirm=True,minutes=60,
                    modes={"R":"read","S":"write" if write else "read"},allChats=all_chats,development=development))

    def invoke(self,op="search_disk_text",**args):
        if op=="search_disk_text":
            args.setdefault("directory",WORK)
            args.setdefault("query","scale")
        return dev.invoke(self.f,op,args,"devfixture")

    def batch(self,key="example-1",edits=None):
        return self.invoke(dev.PATCH,directory=WORK,edits=edits or [self.edit],request_key=key,suite="python")

    def review(self):
        with patch.object(gh,"_process",return_value=IDENTITY):
            v=self.d.call("files-gh-review",{"confirm":True,"repository":REPO})
            return v["token"]

    def allow(self):
        self.d.call("files-gh-allow",{"confirm":True,"token":self.review()})


class Direct(DirectFixture,unittest.TestCase):
    def test_requires_explicit_development_not_disk_only(self):
        self.arm(development=False)
        self.assertTrue(fs.status(self.f)["active"])
        with self.assertRaises(Fault):self.invoke()
        with self.assertRaises(Fault):self.arm(all_chats=False)
        with self.assertRaises(Fault):self.arm(write=False)
        self.assertFalse(fs.status(self.f)["development"])

    def test_revoke_legacy_database_before_first_v3_start(self):
        from webagy import consent
        with self.s.db(True) as c:
            c.execute("DROP TABLE dev_results")
        consent.revoke_all(self.s)
        with self.s.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM oauth_grants").fetchone()[0],0)
            self.assertFalse(c.execute("SELECT active FROM disk_gate").fetchone()[0])
            self.assertFalse(flag(c,"dev_work"))
        self.assertFalse(fs.status(fs.FileStore(self.s))["active"])

    def test_node_cancelled_or_incomplete_counts_never_publish(self):
        tap="# tests 2\n# pass 1\n# fail 0\n# cancelled 1\n# skipped 0\n# todo 0\n"
        result=local_tests.parse(0,tap,"node",self.home,{})
        self.assertEqual((result["state"],result["errors"],result["passed"]),("failed",1,1))
        for invalid in (tap.replace("pass 1","pass 2"),tap.replace("# cancelled 1\n","")):
            with self.assertRaises(Fault):local_tests.parse(0,invalid,"node",self.home,{})

    def test_revocation_and_version_are_enforced(self):
        self.assertEqual(self.invoke()["matches"][0]["path"],"units.py")
        v2=fs.FileStore(self.s,prefix=fs.V2)
        with self.assertRaises(Fault):dev.invoke(v2,"git_status",{"directory":WORK},"devfixture")
        with self.assertRaises(Fault):dev.invoke(self.f,"git_status",{"directory":WORK},"other")
        self.d.call("files-dev-stop",{"confirm":True})
        self.assertTrue(fs.status(self.f)["active"])
        with self.assertRaises(Fault):self.invoke()
        self.arm()
        self.d.call("files-stop",{"confirm":True})
        with self.assertRaises(Fault):self.invoke()

    def test_rejects_readonly_drive_and_root(self):
        for path in ["R:/demo","S:/","S:/Users","S:/Users/test","S:/Windows/system32","S:/demo/.git",
                     "S:/demo/../other","S://demo","S:demo",r"\\host\demo","S:/demo/:alt"]:
            with self.subTest(path=path),self.assertRaises(Fault):
                self.invoke(directory=path)

    def test_search_excludes_hidden_config_link_and_sensitive_text(self):
        for name in [".env","secret.txt","package.json","private.py","token.py","setup.py","credentials.json"]:
            (self.path/name).write_text('scale=1\npassword="fixture-only"')
        (self.path/"outside.txt").write_text("scale")
        os.link(self.path/"outside.txt",self.path/"alias.txt")
        result=self.invoke()
        self.assertEqual([m["path"] for m in result["matches"]],["units.py"])
        self.assertGreaterEqual(result["excluded"],9)
        self.assertNotIn("fixture-only",str(result))

    def test_page_search_and_version_change(self):
        (self.path/"many.py").write_text("needle=4\n"*120)
        result=self.invoke(query="needle")
        self.assertEqual(len(result["matches"]),50)
        page=self.invoke(query="needle",offset=result["next_offset"])
        self.assertEqual(page["matches"][0]["line"],51)
        (self.path/"many.py").write_text("needle=5\n")
        self.assertNotEqual(result["snapshot"],self.invoke(query="needle")["snapshot"])

    def test_script_arguments_are_data(self):
        self.assertEqual(rt.script_arguments(["--scale","3","input/data.csv"]),["--scale","3","input/data.csv"])
        for args in [["--pwd; shutdown"],["../x"],["X:/other"],["$x"],["a&b"],["\n"],["@args"],["a"*251],["x"]*25,[1]]:
            with self.subTest(args=args),self.assertRaises(Fault):rt.script_arguments(args)

    def test_arbitrary_operation_and_external_entry_rejected(self):
        for op in ["run","exec","execute_command","terminal","shell","npm","gh_api"]:
            with self.assertRaises(Fault):self.invoke(op)
        with patch.object(rt.rt,"execute") as execute:
            for name in ["S:/absolute.py","../outer.py","./units.py","other.py","units.py -c","test.js",""]:
                with self.assertRaises(Fault):self.invoke("run_python_file",directory=WORK,entry=name)
            execute.assert_not_called()

    def test_revocation_racing_test_does_not_publish(self):
        def after(*args,**kw):
            self.d.call("files-dev-stop",{"confirm":True})
            return {"state":"ok","passed":1,"total":1}
        with patch.object(rt,"native",side_effect=after),self.assertRaises(Fault):self.batch()
        self.assertEqual((self.path/"units.py").read_bytes(),b"scale=10\r\n")
        self.assertEqual(fs.status(self.f)["records"][0]["state"],"blocked")

    def test_refresh_scope_mid_run_rejects_old_result(self):
        def after(*args,**kw):
            self.arm()
            return {"state":"ok","log":"private response"}
        with patch.object(rt,"native",side_effect=after),self.assertRaises(Fault):
            self.invoke("run_python_tests",directory=WORK)
        self.assertNotIn("private response",str(fs.status(self.f)))

    def test_expiry_enforced_during_execution(self):
        def finish(*args,**kw):
            with self.s.db(True) as c:c.execute("UPDATE disk_gate SET until_ms=0")
            return {"state":"ok","log":"ok"}
        with patch.object(rt,"native",side_effect=finish),self.assertRaises(Fault):self.batch()
        self.assertEqual((self.path/"units.py").read_text(),"scale=10\n")

    def test_other_source_changed_since_test(self):
        def changed(*args,**kw):
            (self.path/"other.py").write_text("another=4")
            return {"state":"ok","passed":1,"total":1}
        with patch.object(rt,"native",side_effect=changed),self.assertRaises(Fault) as error:self.batch()
        self.assertEqual(error.exception.code,"CHANGED")
        self.assertEqual((self.path/"units.py").read_bytes(),b"scale=10\r\n")

    def test_original_tests_and_invalid_edits_rejected(self):
        test={"path":"test_units.py","version":fs.dp.checksum(b"import unittest\n"),"old":"unittest","new":"sys"}
        with patch.object(rt,"native") as run:
            for edits in ([test],[dict(self.edit,version="wrong")],[dict(self.edit,path="../a.py")],
                          [self.edit,self.edit],[dict(self.edit,path="config.json")],[dict(self.edit,old="mismatch")],
                          [dict(self.edit,new="not allowed",other="x")]):
                with self.assertRaises(Fault):self.batch("deny-%d"%len(fs.status(self.f)["records"]),edits)
            run.assert_not_called()

    def test_duplicate_request_retains_receipt_and_undo(self):
        with patch.object(rt,"native",return_value={"state":"ok","passed":1,"total":1}) as run:
            first=self.batch()
            self.assertTrue(self.batch()["replayed"])
            with self.assertRaises(Fault):self.batch(edits=[dict(self.edit,new="101")])
            self.assertEqual(run.call_count,1)
        self.assertEqual((self.path/"units.py").read_bytes(),b"scale=100\r\n")
        self.d.call("files-undo",dict(entry=first["operation_id"],confirm=True))
        with self.assertRaises(Fault):self.batch()
        self.assertEqual((self.path/"units.py").read_bytes(),b"scale=10\r\n")

    def test_failed_patch_and_failed_followup_leave_no_pending_backup(self):
        with patch.object(rt,"native",return_value={"state":"failed","passed":0,"total":1,"log":"error"}):
            self.assertEqual(self.batch()["written_count"],0)
            self.assertEqual(self.batch()["state"],"failed")
        self.assertEqual(fs.status(self.f)["backups"],0)

    def test_log_protection_and_plaintext_storage(self):
        with patch.object(rt,"native",return_value={"state":"failed","exit_code":1,"log":"synthetic-detail"}):
            self.invoke("run_python_file",directory=WORK,entry="units.py")
        self.assertEqual(fs.status(self.f)["records"][0]["details"]["log"],"synthetic-detail")
        with self.s.db() as c:
            data=c.execute("SELECT entry,result FROM disk_ops").fetchone()
            self.assertNotIn(b"synthetic-detail",data[0])
            self.assertIsNone(data[1])

    def test_prevent_concurrent_writer_to_protected_project(self):
        with patch.object(dev,"project_boundary",side_effect=Fault("PROJECT","protected")):
            with self.assertRaises(Fault):self.batch()
        self.assertEqual((self.path/"units.py").read_bytes(),b"scale=10\r\n")

    def test_gh_denied_without_pin_and_after_revoke(self):
        with patch.object(gh,"_process") as proc:
            with self.assertRaises(Fault):self.invoke("github_runs")
            proc.assert_not_called()
        self.allow()
        self.assertEqual(fs.status(self.f)["repository"],REPO)
        self.d.call("files-gh-stop",{"confirm":True})
        with self.assertRaises(Fault):self.invoke("github_runs")
        self.assertTrue(fs.status(self.f)["development"])

    def test_repository_reapproval_and_expiry(self):
        token=self.review()
        self.arm()
        with self.assertRaises(Fault):self.d.call("files-gh-allow",dict(confirm=True,token=token))
        self.allow()
        self.arm()
        with self.assertRaises(Fault):self.invoke("github_runs")

    def test_repository_transfer_and_identity_change_fail_closed(self):
        self.allow()
        for identity in [dict(IDENTITY,nameWithOwner="someone/else"),dict(IDENTITY,id="other123")]:
            with patch.object(gh,"_process",return_value=identity) as proc,self.assertRaises(Fault):
                self.invoke("github_runs")
            self.assertEqual(proc.call_count,1)

    def test_github_recheck_and_result_projection(self):
        self.allow()
        pull=dict(number=5,state="OPEN",isDraft=False,changedFiles=10,additions=40,deletions=2,
                  headRefOid=DIGEST,body="untrusted",name="untrusted")
        for name,values,data in [("github_pull_request",{"number":5},pull),
            ("github_pr_checks",{"number":5},[{"bucket":"pending","description":"untrusted"}]),
            ("github_runs",{},[{"databaseId":123,"status":"completed","conclusion":"success","headSha":DIGEST,"title":"untrusted"}])]:
            with patch.object(gh,"_process",side_effect=[IDENTITY,data,IDENTITY]) as proc:
                result=self.invoke(name,**values)
                self.assertEqual(proc.call_count,3)
                self.assertEqual(result["repository"],REPO)
                self.assertNotIn("untrusted",str(result))

    def test_denies_gh_malformed_input_output(self):
        for repo in ["owner/repo --web","../repo","org/other/repo","u/a.git","https://github.com/a/b","x/..","-r/f","a/b\n"]:
            with self.assertRaises(Fault):gh.repo_name(repo)
        for pr in ["1",True,1.0,0,-1,2147483648,"1 --web"]:
            with self.assertRaises(Fault):gh.command("github_pr_checks",REPO,pr)
        with self.assertRaises(Fault):gh.command("gh_api",REPO,4)
        with patch.object(gh,"_process",return_value=[{"bucket":"unknown"}]),self.assertRaises(Fault):
            gh.query(self.f,"github_pr_checks",REPO,2,lambda:None)
        with self.assertRaises(Fault):gh.query(self.f,"identity",REPO,None,lambda:None)

    def test_git_rejects_linked_or_oversized_metadata(self):
        p=self.path/".git"
        p.mkdir()
        (p/"HEAD").write_text("ref: refs/heads/../../secret")
        with self.assertRaises(Fault):dev.dev_git.head(p)
        (p/"HEAD").unlink()
        os.link(self.path/"units.py",p/"HEAD")
        with self.assertRaises(Fault):dev.dev_git.head(p)

    def test_deferred_patch_retries_never_run_twice(self):
        import threading
        gate=threading.Event()
        def native(*a,**kw):
            gate.wait(3)
            return {"state":"ok","passed":1,"total":1}
        args=dict(directory=WORK,edits=[self.edit],request_key="job-fixture",suite="python")
        with patch.object(rt,"native",side_effect=native) as runs,patch.object(dev,"SYNC_SECONDS",.02):
            first=dev.invoke(self.f,dev.PATCH,args,"devfixture",defer=True)
            try:
                entry=first["operation_id"]
                self.assertEqual(first["state"],"running")
                self.assertEqual(dev.poll(self.f,"devfixture",entry,0)["state"],"running")
                second=dev.invoke(self.f,dev.PATCH,args,"devfixture",defer=True)
                self.assertTrue(second["replayed"])
                self.assertEqual(entry,second["operation_id"])
                with self.assertRaises(Fault):dev.poll(self.f,"other",entry,0)
            finally:gate.set()
            result=dev.poll(self.f,"devfixture",entry,5)
            self.assertEqual(result["state"],"written")
            self.assertEqual(runs.call_count,1)
            self.d.call("files-undo",dict(entry=entry,confirm=True))
            with self.assertRaises(Fault):dev.poll(self.f,"devfixture",entry,0)

    def test_archived_output_cannot_be_retrieved_until_restored(self):
        from .test_history_bin import erase
        from webagy.desktop import Controller
        ctrl=Controller(self.s)
        with patch.object(rt,"native",return_value={"state":"ok","log":"private output"}):
            result=self.invoke("run_node_tests",directory=WORK)
        entry=result["operation_id"]
        group=ctrl.disk_history.view({})["groups"][0]["key"]
        item=erase(ctrl,group)
        with self.assertRaises(Fault):dev.poll(self.f,"devfixture",entry,0)
        ctrl.handle("history-restore",item)
        self.assertEqual(dev.poll(self.f,"devfixture",entry,0),result)
        ctrl.handle("history-purge",erase(ctrl,group))
        with self.assertRaises(Fault):dev.poll(self.f,"devfixture",entry,0)
        with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM dev_results").fetchone()[0],0)

    def test_result_is_private_bounded_and_revocable(self):
        with patch.object(rt,"native",return_value={"state":"ok","log":"kept-private"}):
            result=self.invoke("run_node_tests",directory=WORK)
        entry=result["operation_id"]
        self.assertEqual(dev.poll(self.f,"devfixture",entry,0),result)
        for seconds in (-1,8,True):
            with self.assertRaises(Fault):dev.poll(self.f,"devfixture",entry,seconds)
        with self.f.db(True) as c:
            self.assertNotIn(b"kept-private",c.execute("SELECT reply FROM dev_results").fetchone()[0])
            c.execute("UPDATE dev_results SET expires=0")
        with self.assertRaises(Fault):dev.poll(self.f,"devfixture",entry,0)
        self.d.call("files-dev-stop",{"confirm":True})
        with self.f.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM dev_results").fetchone()[0],0)


class Versions(Fixture,unittest.IsolatedAsyncioTestCase):
    asyncSetUp=cases.HttpFiles.asyncSetUp
    invoke=cases.HttpFiles.invoke
    servers=cases.HttpFiles.servers
    connect=cases.HttpFiles.connect

    async def test_v2_untouched_until_successful_v4_exchange(self):
        old_app=self.app.versions[fs.V2].app.gateway
        async with self.servers(),old_app.router.lifespan_context(old_app.app):
            previous=await self.connect(v2=True)
            older=await self.invoke(previous,INIT,path="/v2/mcp")
            self.assertNotIn("inspect_dev_environment",older["instructions"])
            v2=(await self.invoke(previous,LIST,path="/v2/mcp"))["tools"]
            self.assertEqual(len(v2),31)
            self.assertFalse(set(t["name"] for t in v2)&dev.TOOLS)
            state=self.c.handle("files-status",{})
            self.assertTrue(state["usingV2"] and state["legacy"] and not state["linked"])
            view=self.c.handle("files-preview",{})
            self.assertTrue(view["linked"] and not view["supportsDev"])
            args=dict(token=view["token"],confirm=True,minutes=60,allChats=True,modes={"R":"read","S":"write"})
            with self.assertRaises(Fault):self.c.handle("files-arm",{**args,"development":True})
            args["token"]=self.c.handle("files-preview",{})["token"]
            self.c.handle("files-arm",args)
            self.c.handle("oauth-arm",{})
            self.c.handle("files-cancel",{"confirm":True})
            self.assertFalse((await self.invoke(previous,call("list_drives"),path="/v2/mcp"))["isError"])
            self.assertEqual((await self.invoke(previous,LIST,path="/v2/mcp"))["tools"],v2)
            await self.invoke(previous,INIT,status=401)
            fresh=await self.connect()
            help_text=(await self.invoke(fresh,INIT))["instructions"]
            self.assertIn("Direct development needs no work_ref",help_text)
            self.assertIn("get_development_result",help_text)
            self.assertNotIn("reports, and tested development only",help_text)
            await self.invoke(previous,INIT,path="/v2/mcp",status=401)
            await self.invoke(fresh,INIT,path="/v2/mcp",status=401)
            self.assertTrue((await self.invoke(fresh,call("list_drives")))["isError"])
            self.assertFalse(self.c.handle("files-status",{})["active"])
            v3=(await self.invoke(fresh,LIST))["tools"]
            from webagy.traced_server import FIELD
            original=json.loads(json.dumps(v3[:len(v2)]))
            for tool in original:
                self.assertEqual(tool['inputSchema']['properties'].pop('after_receipt'),FIELD)
                self.assertNotIn('after_receipt',tool['inputSchema'].get('required',[]))
            self.assertEqual(v2,original)
            self.assertEqual({t["name"] for t in v3[len(v2):]},dev.TOOLS)

    async def test_static_schema_and_no_administrative_tools(self):
        async with self.servers():
            auth=await self.connect()
            tools=(await self.invoke(auth,LIST))["tools"]
            names={t["name"] for t in tools}
            self.assertEqual(len(names),48)
            for tool in tools:
                if tool["name"] not in dev.TOOLS:continue
                properties=tool["inputSchema"]["properties"]
                self.assertFalse(set(properties)&{"work_ref","command","shell","exe","cwd","url","token","host","env","repo","repository","config"})
                execution=tool["name"] in dev.LONG
                self.assertEqual(tool["annotations"]["destructiveHint"],execution)
                self.assertEqual(tool["annotations"]["readOnlyHint"],not execution)
            self.assertFalse({"exec","files-arm","manage","enable_dev","shell","gh_api"}&names)
            for path in ("/v4/admin","/v4/cmd","/v4/files-arm","/v4/mcp/execute","/v4/%6dcp","/v3/admin","/v3/cmd","/v3/files-arm","/v3/mcp/execute","/v3/%6dcp"):
                self.assertEqual((await self.client.get(path)).status_code,404)
