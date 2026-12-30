"""Offline OAuth and Streamable HTTP, exercising real temporary directories and runtimes."""
import json, logging, shutil, unittest, tempfile
from datetime import datetime, timezone
from tests.test_computer import HttpFiles
from tests.test_mcp import INIT, LIST, call
from tools.verify_loop import STEP1, STEP2
from webagy import local_tests as rt, project
from webagy.desktop import Controller
from webagy.guard import ROOT, Fault, scan
from webagy.store import Store

class Workflow(HttpFiles):
    async def develop(self):
        control=Controller(self.s)
        root=shutil.copytree(ROOT/"examples"/"吸附筛选",self.app.files.fixture/"S"/"合成项目")
        def snapshot():
            return {p.name:p.read_bytes() for p in root.iterdir() if p.is_file()}
        before=snapshot()
        wid=self.s.new_work(self.s.publish_snapshot(scan(root,allow_test_root=True)),"工程验证")
        state=lambda:control.handle("state",dict(work=wid))
        def desktop_retest():
            epoch=next(w["epoch"] for w in state()["works"] if w["id"]==wid)
            return control.handle("project-retest",dict(work=wid,checkpoint=self.ref(wid),epoch=epoch))
        tests=[]
        def check(result,expected):
            r=result["tests"]
            tests.append({k:r[k] for k in ("passed","total","runtime","source_rev","state")})
            self.assertEqual((r["passed"],r["total"]),expected,r["log"][-500:])
            self.assertNotIn(str(ROOT).replace("\\","/"),r["log"])
        async with self.servers():
            headers=await self.connect(preflight=True,no_resource=True)
            async def send(body):
                return await self.invoke(headers,body)
            async def invoke(name,**args):
                r=await send(call(name,work_ref=wid,**args))
                self.assertFalse(r["isError"],str(r)[:300])
                return json.loads(r["content"][0]["text"])
            await send(INIT)
            tools=(await send(LIST))["tools"]
            self.assertEqual(len(tools),48)
            self.assertTrue((await send(call("list_drives")))["isError"])
            self.grant()
            self.assertFalse((await send(call("list_drives")))["isError"])
            created=await send(call("create_file",path="S:/temporary.md",text="test",request_key="stage-check"))
            self.assertFalse(created["isError"])
            entry=json.loads(created["content"][0]["text"])["operation_id"]
            self.assertTrue(control.handle("files-undo",{"entry":entry,"confirm":True}))
            self.assertFalse((self.app.files.fixture/"S"/"temporary.md").exists())
            for name in project.TOOLS:
                a=next(t["annotations"] for t in tools if t["name"]==name)
                self.assertFalse(a["readOnlyHint"])
                self.assertTrue(a["destructiveHint"])
            epoch=next(w["epoch"] for w in state()["works"] if w["id"]==wid)
            p=control.handle("project-preview",dict(work=wid,checkpoint=self.ref(wid),epoch=epoch,folder=str(root)))
            self.assertNotIn("family",p)
            control.handle("project-grant",dict(work=wid,token=p["token"],confirm=True,minutes=0,engine="python",entry="screening.py"))
            denied=await send(call("create_file",path="S:/合成项目/untracked.py",text="x",request_key="deny-bypass"))
            self.assertTrue(denied["isError"])
            self.assertEqual(json.loads(denied["content"][0]["text"])["error"],"PROJECT")
            self.assertEqual(snapshot(),before)
            control.handle("files-stop",{"confirm":True})
            self.assertTrue((await send(call("list_drives")))["isError"])
            self.assertEqual((await send(LIST))["tools"],tools)
            print("Unified MCP: 48 tools, one OAuth grant, per-drive write/undo, project guard and disk pause")
            info=await invoke("resume_work")
            check(info["development"],(3,14))
            meter=control.handle("meter",dict(work=wid))
            self.assertEqual(len(meter["recent"]),1)
            self.assertGreater(meter["recent"][0]["chars"],0)
            self.assertEqual(meter["recent"][0]["op"],"resume_work")
            ck=info["checkpoint_ref"]
            for i,(edits,expected) in enumerate([(STEP1,(10,14)),(STEP2,(15,15))],1):
                args=dict(checkpoint_ref=ck,request_key=f"project-stage-{i}",edits=edits,reason=f"Fix {i}")
                r=await invoke(project.PATCH,**args)
                check(r,expected)
                self.assertEqual(r["tests"]["exit_code"],0)
                self.assertEqual(r["state"],"staged" if i==1 else "written")
                self.assertTrue((await invoke(project.PATCH,**args))["replayed"])
                if i==1:
                    local=desktop_retest()
                    self.assertEqual((local["passed"],local["total"],local["source_rev"]),(10,14,1))
                    self.assertEqual(state()["direct"]["disk_rev"],0)
                    self.assertEqual(snapshot(),before)
                    self.assertIn("NotImplementedError",r["tests"]["log"])
                ck=r["checkpoint_ref"]
            after=snapshot()
            diff=await invoke("workspace_diff",checkpoint_ref=ck)
            self.assertEqual(diff["file_count"],4)
            self.assertEqual(len(control.handle("meter",dict(work=wid))["recent"]),4)
            activity=control.handle("ledger",dict(work=wid,source="http",period="5h"))
            self.assertEqual(len(activity["rows"]),4)
            self.assertTrue(all(row["chars"] and row["work"]==wid for row in activity["rows"]))
            self.assertTrue(state()["bridge"]["bound"])
            self.assertEqual(sum(before.get(n)!=b for n,b in after.items()),4)
            r=await invoke(project.TEST,checkpoint_ref=ck,request_key="final-retest",close_on_pass=True)
            check(r,(15,15))
            self.assertTrue(r["closed"])
            with self.assertRaises(Fault):desktop_retest()
            self.assertTrue((await invoke("resume_work"))["development"]["closed"])
            denied=await send(call(project.TEST,work_ref=wid,checkpoint_ref=ck,request_key="again-retest"))
            self.assertTrue(denied["isError"])
            self.assertEqual(state()["direct"]["disk_rev"],2)
            control.handle("project-undo",dict(work=wid,checkpoint=ck,disk=2))
            self.assertEqual(snapshot(),before)
            self.assertTrue((await send(call("resume_work",work_ref=wid)))["isError"])
            # Cross the old 12-patch ceiling without another grant or an injected runner.
            folder=self.home/"Node project"
            folder.mkdir()
            source=folder/"score.js"
            source.write_text("module.exports = 0;\n",encoding="utf-8-sig")
            (folder/"score.test.js").write_text(
                "const test=require('node:test'),assert=require('node:assert/strict');\n"
                "test('range',()=>assert.ok(require('./score.js')>0));\n"
                "test('no writes',()=>assert.throws(()=>require('node:fs').writeFileSync('note.txt','x')));\n"
                "test('no external files',()=>assert.throws(()=>require('node:fs').readFileSync("+
                json.dumps(str(source))+")));\n",encoding="utf8")
            wid=self.s.new_work(self.s.publish_snapshot(scan(folder,allow_test_root=True)),"Node regression")
            p=control.handle("project-preview",dict(work=wid,checkpoint=self.ref(wid),epoch=0,folder=str(folder)))
            self.assertEqual(p["editable"]["node"],["score.js"])
            control.handle("project-grant",dict(work=wid,token=p["token"],confirm=True,minutes=480,engine="node",entry="score.js"))
            info=await invoke("resume_work")
            ck=info["checkpoint_ref"]
            self.assertEqual(info["development"]["tests"]["passed"],2)
            broken="= 1;\nif (require.main === module) { throw Error('entry diagnostic'); }"
            r=await invoke(project.PATCH,checkpoint_ref=ck,request_key="node-diagnostic",
                reason="Exercise entry failure",edits=[dict(path="score.js",old="= 0;",new=broken)])
            self.assertEqual((r["state"],r["disk_rev"],r["tests"]["passed"]),("staged",0,3))
            self.assertIn("entry diagnostic",r["tests"]["log"])
            local=desktop_retest()
            self.assertEqual((local["passed"],local["entry"],local["state"]),(3,"score.js","failed"))
            self.assertNotEqual(local["exit_code"],0)
            self.assertNotEqual(r["tests"]["exit_code"],0)
            self.assertIn("= 0;",source.read_text(encoding="utf-8-sig"))
            ck=r["checkpoint_ref"]
            for i in range(1,15):
                r=await invoke(project.PATCH,checkpoint_ref=ck,request_key="node-edit-"+str(i),
                    reason="Iteration "+str(i),edits=[dict(path="score.js",old=broken if i==1 else f"= {i-1};",new=f"= {i};")],
                    close_on_pass=i==14)
                self.assertEqual((r["state"],r["disk_rev"],r["tests"]["passed"]),("written",i+1,3))
                self.assertEqual(r["tests"]["exit_code"],0)
                self.assertEqual(source.read_bytes(),project.UTF8_BOM+f"module.exports = {i};\r\n".encode())
                ck=r["checkpoint_ref"]
            self.assertTrue(r["closed"])
            self.assertEqual(state()["direct"]["disk_rev"],15)
            print("Node: 14/14 successive writes under a single grant, final close")
            # Local editor changes share one isolated test, one version and one undo.
            folder=self.home/"Batch project"
            folder.mkdir()
            part=folder/"quantity.py"
            unit=folder/"unit.py"
            part.write_bytes(b"factor=1\n")
            unit.write_bytes(b"scale=1\n")
            (folder/"test_scale.py").write_bytes(
                b"import unittest, quantity, unit\nclass Scale(unittest.TestCase):\n"
                b"    def test_scale(self): self.assertEqual(quantity.factor, unit.scale)\n")
            wid=self.s.new_work(self.s.publish_snapshot(scan(folder,allow_test_root=True)),"Batch edit")
            p=control.handle("project-preview",dict(work=wid,checkpoint=self.ref(wid),epoch=0,folder=str(folder)))
            control.handle("project-grant",dict(work=wid,token=p["token"],confirm=True,minutes=480,engine="python"))
            def batch(a,b):
                epoch=next(w["epoch"] for w in state()["works"] if w["id"]==wid)
                return control.handle("editor-save",dict(work=wid,checkpoint=self.ref(wid),epoch=epoch,publish=True,
                    documents=[dict(path="quantity.py",text=f"factor={a}\n"),dict(path="unit.py",text=f"scale={b}\n")]))
            bad=batch(2,3)
            self.assertEqual((bad["state"],bad["rev"],bad["tests"]["passed"]),("staged",1,0))
            self.assertEqual((part.read_bytes(),unit.read_bytes()),(b"factor=1\n",b"scale=1\n"))
            good=batch(4,4)
            self.assertEqual((good["state"],good["rev"],good["tests"]["passed"]),("written",2,1))
            self.assertEqual((part.read_bytes(),unit.read_bytes()),(b"factor=4\n",b"scale=4\n"))
            self.assertEqual(len(state()["jobs"]),3)
            self.assertEqual((await invoke("resume_work"))["checkpoint_ref"],good["checkpoint_ref"])
            control.handle("project-undo",dict(work=wid,checkpoint=good["checkpoint_ref"],disk=2))
            self.assertEqual((part.read_bytes(),unit.read_bytes()),(b"factor=1\n",b"scale=1\n"))
            print("Editor: failed batch staged, two files published together on green, exact undo")
        evidence=dict(time=datetime.now(timezone.utc).isoformat(),tests=tests,undo_byte_exact=True,
            unified_single_oauth=True,static_tools=48,disk_write_undo=True,project_protected_from_disk_write=True,
            project_runs_after_disk_pause=True,
            desktop_retest_staged_python=True,desktop_retest_node_entry=True,desktop_retest_closed_denied=True,
            editor_batch_staged_written_undo=True,ledger_metered_http=4,
            node_writes_one_grant=14,node_tests_per_revision=3,entry_failed_with_tests_green_blocked=True,
            metered_before_retest=4,replayed=2,written=4,closed=True,scope="Local synthetic HTTP OAuth, real Windows AppContainer and temporary source directory. No Google account.")
        (ROOT/"out"/"project-development-check.json").write_text(json.dumps(evidence,indent=2)+"\n",encoding="utf8")
        print("native test progression",[(t["passed"],t["total"]) for t in tests])

class Isolation(unittest.TestCase):
    def test_boundaries(self):
        with tempfile.TemporaryDirectory(dir=ROOT/"out") as d:
            s=Store(d)
            outside=s.base/"canary.txt"
            outside.write_text("synthetic")
            files={"test_security.py":"""import os,subprocess,sys,unittest
class Checks(unittest.TestCase):
 def test_outside(self):
    with self.assertRaises(OSError):open("""+repr(str(outside))+""").read()
 def test_readonly(self):
    with self.assertRaises(OSError):open("new.txt","w")
 def test_child(self):
    with self.assertRaises(OSError):subprocess.run([sys.executable,"-V"])
 def test_env(self):
    self.assertNotIn('PATH',os.environ)
"""}
            from webagy import progress
            seen=[]
            token=progress._sink.set(seen.append)
            try:
                r=rt.run(s,files,"python")
            finally:
                progress._sink.reset(token)
            self.assertTrue(any("test_outside" in text for text in seen))
            self.assertEqual((r["passed"],r["total"]),(4,4))
            with self.assertRaises(Fault) as error:
                rt.run(s,{"test_slow.py":"while True:pass"},"python",timeout=.3)
            self.assertEqual(error.exception.code,"TIMEOUT")
            self.assertFalse(list(s.base.glob("test-*")))

if __name__=="__main__":
    logging.getLogger("asyncio").setLevel(logging.ERROR)
    import win32api,win32job
    import secrets
    parent=win32job.CreateJobObject(None,"Local\\WebAGY.Verify-"+secrets.token_hex(16))
    win32job.AssignProcessToJobObject(parent,win32api.GetCurrentProcess())
    suite=unittest.TestSuite([Workflow("develop"),Isolation("test_boundaries")])
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
