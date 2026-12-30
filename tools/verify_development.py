"""End-to-end, offline v4 HTTP integration on throwaway volumes. No user credentials."""
import asyncio
from datetime import datetime,timezone
import json
import logging
import os
import shutil
import subprocess
import unittest
from webagy import dev_runtime as rt, local_tests, github_cli
from webagy.guard import ROOT
from tests.test_computer import HttpFiles
from tests.test_mcp import INIT,LIST,call


def fake_repo(path):
    env={k:os.environ[k] for k in ("SystemRoot","WINDIR")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL="NUL",HOME=str(path.parent),GIT_TERMINAL_PROMPT="0")
    exe=rt.git_binary()
    def git(*args):
        return subprocess.run([str(exe),"-c","user.name=fixture","-c","user.email=fixture@example.invalid",
                      "-c","core.hooksPath=NUL",*args],cwd=path,env=env,capture_output=True,check=True,
                      timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
    git("init","-b","main")
    git("add","units.py","tests/test_units.py")
    git("commit","-m","Synthetic baseline only")
    # Hooks and local config are deliberately outside the Git selection.
    (path/".git"/"config").write_text("[core]\n\tfsmonitor = example-disabled\n",encoding="utf8")


class Development(HttpFiles):
    def grant_dev(self):
        p=self.c.handle("files-preview",{})
        self.c.handle("files-arm",dict(token=p["token"],minutes=60,modes={"R":"read","S":"write"},
                         allChats=True,development=True,confirm=True))
        self.assertTrue(self.c.handle("files-status",{})["development"])

    async def workflow(self):
        scope=self.app.files.fixture
        root=scope/"S"/"合成实验"
        root.mkdir()
        (root/"tests").mkdir()
        (root/"units.py").write_text("def to_bar(pa):\n    return pa / 10000\n",encoding="utf8")
        (root/"tests"/"test_units.py").write_text(
             "from units import to_bar\nimport unittest\nclass Test(unittest.TestCase):\n"
             " def test_zero(self): self.assertEqual(to_bar(0),0)\n"
             " def test_pa(self): self.assertEqual(to_bar(100000),1)\n",encoding="utf8")
        (root/"sample.py").write_text("import sys\nfrom units import to_bar\nprint(to_bar(float(sys.argv[1])))\n")
        (root/"science.py").write_text("import numpy as np,pandas as pd\nprint(pd.Series(np.array([1,2,3])).mean())\n")
        (root/"calculate.cjs").write_text("module.exports=x=>x/10000;\n")
        (root/"demo.mjs").write_text("import calc from './calculate.cjs'; console.log(calc(+process.argv[2]));")
        (root/"calc.test.js").write_text("require('node:test')('bar',()=>require('node:assert/strict').equal(require('./calculate.cjs')(200000),2))")
        (root/"slow.py").write_text("import time\nprint('waiting-for-cancel',flush=True)\ntime.sleep(20)\n")
        (root/"broken.py").write_text("raise ArithmeticError('synthetic traceback')\n")
        (root/".env").write_text("never-staged")
        fake_repo(root)
        sentinel=root.parent/"outside.txt"
        sentinel.write_text("synthetic")
        (root/"isolate.py").write_text(
            "import subprocess,os,sys,socket\n"
            "assert 'PATH' not in os.environ and 'GH_TOKEN' not in os.environ\n"
            "for f in (lambda:open("+repr(str(sentinel))+",'r'),lambda:open('created.txt','w'),"
            "lambda:subprocess.run([sys.executable,'-V'])):\n"
            " try:f()\n except OSError:continue\n raise RuntimeError('unexpected permission')\n"
            "assert not os.path.exists('.env') and not os.path.exists('.git')\nprint('boundaries ok')\n")
        before=(root/"units.py").read_bytes()
        base="S:/合成实验"
        record={"time":datetime.now(timezone.utc).isoformat(),"transport":"offline ASGI Streamable HTTP, v4, DCR + PKCE",
                "real_google":False,"github_authenticated":False,"explicit_project_imports":0,
                "manual_work_references":0}
        async with self.servers():
            auth=await self.connect(no_resource=True)
            async def invoke(name,denied=False,**args):
                self.assertNotIn("work_ref",args)
                reply=await self.invoke(auth,call(name,**args))
                data=json.loads(reply["content"][0]["text"])
                while data.get("state")=="running":
                    record["polled"]=True
                    reply=await self.invoke(auth,call("get_development_result",operation_id=data["operation_id"]))
                    data=json.loads(reply["content"][0]["text"])
                self.assertEqual(bool(reply["isError"]),denied,(name,str(data)[:350]))
                return data
            await self.invoke(auth,INIT)
            tools=(await self.invoke(auth,LIST))["tools"]
            self.assertEqual(len(tools),48)
            record["tools"]=len(tools)
            self.grant()
            denied=await invoke("inspect_dev_environment",True)
            self.assertEqual(denied["error"],"DEVELOPMENT")
            self.grant_dev()
            env=await invoke("inspect_dev_environment")
            self.assertEqual(set(env["versions"]),{"python","node","gh","git"})
            self.assertIsNone(env["github_repository"])
            record["gh_help"]=[]
            for op in ("identity","github_pull_request","github_pr_checks","github_runs"):
                with rt.stage_for(self.app.files) as stage:
                    exe=stage/"gh.exe"
                    shutil.copyfile(rt.gh_binary(),exe)
                    args=github_cli.command(op,"example/project",1 if op in ("github_pull_request","github_pr_checks") else None)
                    code,out=local_tests.execute(stage,exe,[*args,"--help"],10,restricted=True)
                    self.assertTrue(not code and "--json" in out and all(f in out for f in args[-1].split(",")))
                    record["gh_help"].append(op)
            record["versions"]=env["versions"]
            self.assertEqual((await invoke("github_runs",True))["error"],"GITHUB")
            found=await invoke("search_disk_text",directory=base,query="to_bar")
            self.assertGreaterEqual(len(found["matches"]),3)
            self.assertNotIn(".env",str(found))
            fail=await invoke("run_python_tests",directory=base)
            self.assertEqual((fail["passed"],fail["total"]),(1,2))
            self.assertIn("AssertionError",fail["log"])
            old=await invoke("read_disk_file",path=base+"/units.py")
            patch={"directory":base,"suite":"python","request_key":"failed-first",
                   "edits":[{"path":"units.py","version":old["version"],"old":"10000","new":"1000"},
                     {"path":"tests/test_new.py","version":"","old":"","new":"import unittest\nfrom units import to_bar\nclass More(unittest.TestCase):\n def test_new(self):self.assertEqual(to_bar(50000),0.5)\n"}]}
            failed=await invoke("apply_tested_patch",**patch)
            self.assertEqual((failed["state"],failed["written_count"]),("failed",0))
            self.assertEqual((root/"units.py").read_bytes(),before)
            self.assertFalse((root/"tests"/"test_new.py").exists())
            patch["request_key"]="correct-second"
            patch["edits"][0]["new"]="100000"
            success=await invoke("apply_tested_patch",**patch)
            self.assertEqual((success["state"],success["written_count"],success["tests"]["passed"]),
                             ("written",2,3),str(success)[:400])
            self.assertTrue((await invoke("apply_tested_patch",**patch))["replayed"])
            self.assertIn("100000",(root/"units.py").read_text())
            single=await invoke("run_python_tests",directory=base,test_file="tests/test_new.py")
            self.assertEqual((single["state"],single["passed"]),("ok",1))
            result=await invoke("run_python_file",directory=base,entry="sample.py",arguments=["225000"])
            self.assertEqual(result["log"].strip(),"2.25")
            broken=await invoke("run_python_file",directory=base,entry="broken.py")
            self.assertEqual(broken["state"],"failed")
            self.assertIn("ArithmeticError",broken["log"])
            self.assertNotIn(str(ROOT).replace("\\","/"),broken["log"])
            secure=await invoke("run_python_file",directory=base,entry="isolate.py")
            self.assertEqual(secure["log"].strip(),"boundaries ok")
            self.assertFalse((root/"created.txt").exists())
            record.update(python=[fail["passed"],failed["tests"]["passed"],success["tests"]["passed"]],
                          write_count=success["written_count"],exact_retry=True,traceback=True,appcontainer=True)
            print("Python: 1/2 → failed batch, unchanged → 3/3, two files, retry and entry passed",flush=True)
            status=await invoke("git_status",directory=base)
            self.assertIn("units.py",[v["path"] for v in status["changes"]])
            diff=await invoke("git_diff",directory=base,path="units.py")
            self.assertEqual(status["head"],diff["head"])
            self.assertIn("+    return pa / 100000",diff["diff"])
            self.assertNotIn(".env",str(status))
            self.c.handle("files-undo",dict(entry=success["operation_id"],confirm=True))
            self.assertEqual((root/"units.py").read_bytes(),before)
            self.assertFalse((root/"tests"/"test_new.py").exists())
            record.update(git_status=True,git_diff=True,batch_undo=True)
            js=await invoke("run_node_tests",directory=base)
            self.assertEqual(js["state"],"failed")
            source=await invoke("file_info",path=base+"/calculate.cjs")
            fixed=await invoke("apply_tested_patch",directory=base,suite="node",request_key="js-success",
                    edits=[dict(path="calculate.cjs",version=source["version"],old="10000",new="100000")])
            self.assertEqual(fixed["state"],"written")
            jr=await invoke("run_node_file",directory=base,entry="demo.mjs",arguments=["350000"])
            self.assertEqual(jr["log"].strip(),"3.5")
            jtest=await invoke("run_node_tests",directory=base,test_file="calc.test.js")
            self.assertEqual(jtest["passed"],1)
            record.update(node=[js["passed"],fixed["tests"]["passed"]],entry_and_single_file=True)
            print("Git: isolated status, diff and undo. Node: 0/1 → 1/1, selected test and script passed",flush=True)
            # No __init__ in integration/. Only a nested child is a package.
            # A green test at the root must not mask a failure in that package.
            inner=root/"integration"/"cases"
            inner.mkdir(parents=True)
            (inner/"__init__.py").write_text("actual=4\n",encoding="utf8")
            (inner/"test_nested.py").write_text(
                 "import unittest\nfrom . import actual\nclass Nested(unittest.TestCase):\n"
                 " def test_inner(self):self.assertEqual(actual,5)\n",encoding="utf8")
            blocked=await invoke("apply_tested_patch",directory=base,suite="python",request_key="nested-tests",
                                 edits=[patch["edits"][0]])
            self.assertEqual((blocked["state"],blocked["written_count"],blocked["tests"]["total"],
                              blocked["tests"]["passed"]),("failed",0,3,2),str(blocked)[:350])
            self.assertIn("4 != 5",blocked["tests"]["log"])
            self.assertEqual((root/"units.py").read_bytes(),before)
            one=await invoke("run_python_tests",directory=base,test_file="integration/cases/test_nested.py")
            self.assertEqual((one["total"],one["failed"],one["errors"]),(1,1,0))
            record.update(nested_tests_block_publication=True,selected_package_import=True)
            print("Nested package test failure blocked publication; relative imports preserved",flush=True)
            if set(rt.science_versions())=={"numpy","pandas"}:
                sc=await invoke("run_python_file",directory=base,entry="science.py",science=True)
                self.assertEqual(sc["log"].strip(),"2.0")
                record.update(science=sc["python_libraries"],science_mean=2)
                print("Local NumPy + pandas: mean([1,2,3]) = 2",flush=True)
            proc=asyncio.create_task(invoke("run_python_file",True,directory=base,entry="slow.py"))
            live=False
            for _ in range(120):
                await asyncio.sleep(.1)
                logs=self.c.handle("files-status",{})["records"]
                if logs and logs[0]["state"]=="running" and "waiting-for-cancel" in logs[0]["details"].get("log",""):
                    live=True
                    break
                if proc.done():break
            self.c.handle("files-dev-stop",{"confirm":True})
            self.assertEqual((await proc)["error"],"DEVELOPMENT")
            self.assertTrue(live)
            self.assertEqual(len((await invoke("list_drives"))["drives"]),2)
            self.assertFalse(self.c.handle("files-status",{})["development"])
            self.assertEqual((await invoke("run_node_tests",True,directory=base))["error"],"DEVELOPMENT")
            self.assertEqual((await self.invoke(auth,LIST))["tools"],tools)
            self.assertFalse(list(self.home.glob("dev-*")))
            record.update(live_output_before_exit=True,revoke_interrupts=True,disk_survives=True,stable_schema=True)
            print("Running stdout observed; local revoke stopped execution without revoking disk access",flush=True)
        (ROOT/"out"/"direct-development-check.json").write_text(json.dumps(record,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    logging.getLogger("asyncio").setLevel(logging.ERROR)
    suite=unittest.TestSuite([Development("workflow")])
    raise SystemExit(not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful())
