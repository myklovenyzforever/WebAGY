"""Real offline v4 MCP calls with throwaway volumes, runtimes, dependencies and builds."""
import asyncio
from datetime import datetime,timezone
import json
import logging
import os
import shutil
import unittest
from unittest.mock import patch
from webagy import env_run
import venv
from webagy import env_node,env_runner_data,env_python
from webagy.guard import ROOT
from tests.test_computer import HttpFiles
from tests.test_mcp import INIT,LIST,call
from .compat_samples import conda,typescript
from .compat_vite import vite
from .console_check import check_npm_windows
from .verify_children import check as check_children


class LocalEnvironments(HttpFiles):
    def grant_env(self):
        p=self.c.handle("files-preview",{})
        self.assertTrue(p["supportsEnv"] and p["supportsDev"])
        self.c.handle("files-arm",dict(token=p["token"],minutes=60,modes={"R":"read","S":"write"},
                         allChats=True,development=True,environments=True,confirm=True))
        self.assertTrue(self.c.handle("files-status",{})["environments"])

    async def run_tool(self,name,denied=False,**args):
        self.assertNotIn("work_ref",args)
        reply=await self.invoke(self.auth,call(name,**args))
        data=json.loads(reply["content"][0]["text"])
        while data.get("state")=="running":
            self.record["polled"]=True
            reply=await self.invoke(self.auth,call("get_development_result",operation_id=data["operation_id"],wait_seconds=7))
            data=json.loads(reply["content"][0]["text"])
        self.assertEqual(bool(reply["isError"]),denied,(name,str(data)[:600]))
        return data

    async def once_trial(self,name,**args):
        """Count real AppContainer launches, including retries after the job has finished."""
        def count():
            with self.s.db() as c:
                return c.execute("SELECT COUNT(*) FROM disk_ops WHERE op=?",(name,)).fetchone()[0]
        before=count()
        with patch.object(env_run.rt,"execute",wraps=env_run.rt.execute) as launched:
            pair=await asyncio.gather(*(self.run_tool(name,**args) for _ in range(2)))
            late=await self.run_tool(name,**args)
        replies=[*pair,late]
        [original]=[r for r in pair if not r.get("replayed")]
        for response in replies:
            if response is original:continue
            self.assertTrue(response.get("replayed") and response.get("executed") is False)
            self.assertNotIn("log",response)
            self.assertEqual((response["state"],response["exit_code"]),(original["state"],original["exit_code"]))
        self.assertEqual(len({r["operation_id"] for r in replies}),3)
        self.assertEqual(len({r["webagy_receipt"] for r in replies}),3)
        self.assertEqual(launched.call_count,1)
        self.assertEqual(count()-before,1)
        self.record.setdefault("duplicate_checks",[]).append(dict(tool=name,requests=len(replies),
                     starts=launched.call_count,state=original["state"],private_handles=True))
        print(name,"concurrent pair + delayed retry: one isolated launch",flush=True)
        return original

    async def venv_trial(self):
        root=self.scope/"比容计算"
        root.mkdir()
        directory="S:/比容计算"
        venv.EnvBuilder(with_pip=False,symlinks=False).create(root/".venv")
        site=root/".venv/Lib/site-packages"
        (site/"synthetic_units.py").write_text("scale=100000\n")
        (site/"never_load.pth").write_text("import sys;sys.exit(71)\n")
        (root/"pyproject.toml").write_text('[project]\nrequires-python=">=3.11"\n[tool.pytest.ini_options]\ntestpaths=["specs"]\npython_files=["verify_*.py"]\naddopts="--does-not-exist"\n')
        (root/"src").mkdir()
        (root/"specs").mkdir()
        (root/"src/calc.py").write_text("from synthetic_units import scale\ndef convert(x):return x/(scale*10)\n")
        (root/"specs/conftest.py").write_text("import pytest\n@pytest.fixture\ndef pressure():return 100000\n")
        (root/"specs/verify_units.py").write_text("from calc import convert\n"
             "def test_zero(tmp_path):\n (tmp_path/'check').write_text('ok')\n assert convert(0)==0\n"
             "def test_units(pressure):\n assert convert(pressure)==1\n")
        invoke=self.run_tool
        project=await invoke("inspect_project_environment",directory=directory)
        self.assertEqual(project["python"]["source"],"venv")
        self.assertEqual(project["python"]["suggested_suite"],"pytest")
        old=(root/"src/calc.py").read_bytes()
        version=(await invoke("read_disk_file",path=directory+"/src/calc.py"))["version"]
        failed=await invoke("run_pytest",directory=directory)
        self.assertEqual((failed["state"],failed.get("passed"),failed.get("total")),("failed",1,2),str(failed)[:800])
        self.assertIn("assert 0.1 == 1",failed["log"])
        print("venv + custom library + conftest + src layout: reproduced 1/2",flush=True)
        patch=dict(directory=directory,suite="auto",request_key="env-wrong-1",
                   edits=[dict(path="src/calc.py",version=version,old="(scale*10)",new="(scale*2)")])
        denied=await invoke("apply_tested_patch",**patch)
        self.assertEqual(denied["written_count"],0)
        self.assertEqual((root/"src/calc.py").read_bytes(),old)
        patch["edits"][0]["new"]="scale"
        patch["request_key"]="env-fixed-2"
        written=await invoke("apply_tested_patch",**patch)
        self.assertEqual((written["state"],written["tests"].get("passed")),("written",2),str(written)[:800])
        self.assertTrue((await invoke("apply_tested_patch",**patch))["replayed"])
        result=await self.once_trial("run_pytest",directory=directory,test_file="specs/verify_units.py")
        self.assertEqual((result["state"],result["passed"],result["total"]),("ok",2,2))
        self.assertEqual(result["environment"]["source"],"venv")
        self.assertFalse((root/".pytest_cache").exists())
        self.record.update(venv=[failed["passed"],denied["tests"]["passed"],written["tests"]["passed"],result["passed"]],
                           pytest=result["pytest_version"],protected_pth=True,conftest=True,pytest_layout=True,replay=True)
        print("pytest 1/2 → declined bad edit → 2/2 → disk retest 2/2",flush=True)
        # Materialize a fixture that already has pytest. Neither user site nor pip is involved.
        env_runner_data.unpack(self.home,12,lambda:None)
        shutil.copytree(self.home/"runner",site,dirs_exist_ok=True)
        native=await invoke("run_pytest",directory=directory)
        self.assertEqual((native["state"],native["environment"]["pytest"]),("ok","environment"))
        self.record["prefer_existing_pytest"]=True

    async def conda_trial(self):
        root=self.scope/"conda-project"
        root.mkdir()
        prefix=conda(root)
        cache=self.home/"miniconda3/pkgs/python-3.11.14-fixture/Lib"
        cache.mkdir(parents=True)
        for module in ("token.py","secrets.py"):os.link(prefix/"Lib"/module,cache/module)
        (root/"test_equilibrium.py").write_text("import math,os,sqlite3,ssl,sys\n"
            "def test_runtime(tmp_path):\n assert sys.version_info[:2]==(3,11) and os.environ['CONDA_PREFIX']\n"
            " assert math.isclose(0.3,0.1+0.2)\n assert sqlite3.sqlite_version\n")
        result=await self.run_tool("run_pytest",directory="S:/conda-project")
        self.assertEqual((result["state"],result.get("passed")),("ok",1),str(result)[:850])
        self.assertEqual(result["environment"]["source"],"conda")
        self.record.update(conda=result["environment"]["version"],conda_dlls=True,conda_hardlinks=True)
        print("conda-forge Python + OpenSSL + SQLite + offline pytest 1/1",flush=True)

    async def versions_trial(self):
        self.record["registered_runners"]={}
        for minor in (9,11):
            if not any(p.minor==minor and p.kind=="registered" for p in env_python.catalog()):continue
            root=self.scope/("version-"+str(minor))
            root.mkdir()
            (root/".python-version").write_text("3."+str(minor))
            (root/"test_version.py").write_text("import sys\ndef test_selected():\n assert sys.version_info.minor=="+str(minor)+"\n")
            data=await self.run_tool("run_pytest",directory="S:/"+root.name)
            self.assertEqual((data["state"],data.get("passed")),("ok",1),str(data)[:500])
            self.record["registered_runners"][data["environment"]["version"]]=data["pytest_version"]
        print("Registered interpreter checks:",self.record["registered_runners"],flush=True)

    async def science_trial(self):
        root=self.scope/"statistical"
        root.mkdir()
        (root/"calc.py").write_text("import numpy as np,pandas as pd,click\nprint(pd.Series(np.arange(1,4)).mean())\n")
        data=await self.once_trial("run_python_file",directory="S:/statistical",entry="calc.py")
        self.assertEqual(data.get("log","").strip(),"2.0",str(data)[:700])
        self.record["automatic_science"]=2.0
        print("NumPy, pandas, click resolved from local imports without science flag",flush=True)

    async def npm_trial(self):
        root=self.scope/"web-build"
        root.mkdir()
        typescript(root)
        base="S:/web-build"
        invoke=self.run_tool
        src=env_node.npm_root()[0]/"node_modules/semver"
        shutil.copytree(src,root/"node_modules/semver")
        (root/"package.json").write_text(json.dumps({"name":"synthetic","version":"1.0.0","scripts":{
            "test":"node --test","build":"tsc","pretest":"node missing.js","posttest":"node missing.js",
            "prebuild":"node missing.js","postbuild":"node missing.js"}}))
        (root/"tsconfig.json").write_text('{"compilerOptions":{"target":"ES2021","outDir":"dist","types":[],"skipLibCheck":true},"include":["src/**/*.ts"]}')
        (root/"src").mkdir()
        (root/"src/calc.ts").write_text('const value:number="3";\n')
        (root/".npmrc").write_text("script-shell=unusable-shell\n")
        (root/".env").write_text("never-read")
        outside=self.scope/"isolation-sentinel.txt"
        outside.write_text("synthetic")
        (root/"version.test.cjs").write_text(
            "const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs');\n"
            "test('dependencies',()=>assert.equal(require('semver').valid('1.0.0'),'1.0.0'));\n"
            "test('boundary',()=>{assert(!process.env.GH_TOKEN&&!process.env.SSH_AUTH_SOCK);"
            "assert(!fs.existsSync('.env')&&!fs.existsSync('.npmrc'));"
            "assert.throws(()=>fs.readFileSync("+json.dumps(str(outside))+"));"
            "assert.throws(()=>fs.writeFileSync("+json.dumps(str(outside))+",'modified'));"
            "fs.writeFileSync('src/poison.ts','const something: number = false;');});\n",encoding="utf8")
        summary=(await invoke("inspect_project_environment",directory=base))["node"]
        self.assertEqual(summary["suggested_suite"],"npm_test_build")
        self.assertEqual(summary["node_modules"],"present")
        tests=await self.once_trial("run_npm_test",directory=base)
        self.assertEqual((tests["state"],tests.get("passed"),tests.get("total")),("ok",2,2),str(tests)[:900])
        self.assertFalse((root/"src/poison.ts").exists())
        self.assertEqual(outside.read_text(),"synthetic")
        print("npm test + local semver: 2/2; original files unchanged; npmrc and hooks ignored",flush=True)
        build=await self.once_trial("run_npm_build",directory=base)
        self.assertEqual(build["state"],"failed")
        self.assertIn("TS2322",build["log"])
        version=(await invoke("read_disk_file",path=base+"/src/calc.ts"))["version"]
        patch=dict(directory=base,suite="auto",request_key="typescript-wrong",
                   edits=[dict(path="src/calc.ts",version=version,old='"3"',new="false")])
        old=(root/"src/calc.ts").read_bytes()
        failed=await invoke("apply_tested_patch",**patch)
        self.assertEqual((failed["state"],failed["written_count"]),("failed",0))
        self.assertIn("TS2322",failed["tests"]["log"])
        self.assertEqual(old,(root/"src/calc.ts").read_bytes())
        print("TypeScript compiler rejected both original TS2322 and bad patch despite passing npm tests",flush=True)
        patch["edits"][0]["new"]="3"
        patch["request_key"]="typescript-correct"
        ok=await invoke("apply_tested_patch",**patch)
        self.assertEqual((ok["state"],ok["tests"]["stages"]),("written",["npm_test","npm_build"]),str(ok)[:750])
        self.assertEqual(ok["tests"]["outputs"]["files"],1)
        self.assertFalse((root/"dist").exists())
        self.assertIn("number=3",(root/"src/calc.ts").read_text())
        final=await self.once_trial("run_npm_build",directory=base)
        self.assertEqual((final["state"],final["outputs"]["files"]),("ok",1))
        self.record.update(npm=summary["npm"],npm_test=[2,2],typescript="5.9.3",clean_build=True,
                         blocked_build=True,outputs=final["outputs"],host_files_protected=True,hooks_ignored=True)
        print("npm test + clean npm run build + one source write + disk rebuild; dist kept temporary",flush=True)

    async def vite_trial(self):
        root=self.scope/"frontend"
        root.mkdir()
        vite(root)
        manifest=json.dumps(dict(name="fixture",type="module",version="1.0.0",
                            scripts={"test":"vitest run","build":"vite build"}))
        (root/"package.json").write_text(manifest)
        (root/"src").mkdir()
        (root/"index.html").write_text("<!doctype html><div id='app'></div><script type='module' src='/src/main.js'></script>")
        (root/"src/main.js").write_text("import {inc} from './calc';document.getElementById('app').textContent=String(inc(2));")
        (root/"src/calc.js").write_text("export function inc(x){return x+1;}")
        (root/"src/calc.test.js").write_text("import {test,expect} from 'vitest';import {inc} from './calc';test('addition',()=>expect(inc(1)).toBe(2));")
        tests=await self.run_tool("run_npm_test",directory="S:/frontend")
        self.assertEqual((tests["state"],tests.get("passed"),tests.get("total")),("ok",1,1),str(tests)[:900])
        build=await self.run_tool("run_npm_build",directory="S:/frontend")
        self.assertEqual((build["state"],build["outputs"]["files"]),("ok",2),str(build)[:700])
        self.assertFalse((root/"dist").exists())
        self.assertEqual((root/"package.json").read_text(),manifest)
        self.record.update(vite="8.4.6",vitest="5.1.2",frontend_output=build["outputs"],vitest_passed=1)
        print("Vitest 1/1 + Vite production bundle (HTML, JS); package.json unchanged",flush=True)

    async def workflow(self):
        self.scope=self.app.files.fixture/"S"
        self.record={"time":datetime.now(timezone.utc).isoformat(),"real_google":False,
                     "transport":"ASGI v4 Streamable HTTP / synthetic OAuth PKCE","environment_grants":1,
                     "manually_imported_projects":0,"work_refs":0}
        async with self.servers():
            self.auth=await self.connect(no_resource=True)
            await self.invoke(self.auth,INIT)
            tools=(await self.invoke(self.auth,LIST))["tools"]
            self.assertEqual(len(tools),48)
            self.grant_env()
            for name in getattr(self,"trials",("venv","conda","versions","science","npm","vite")):
                trial=getattr(self,name+"_trial")
                if name in {"npm","vite"}:
                    with check_npm_windows() as counts:await trial()
                    print("Win32 console observations:",counts,flush=True)
                    self.record[name+"_windows"]=counts
                else:await trial()
            self.assertFalse(list(self.home.glob("dev-*")))
            self.assertEqual((await self.invoke(self.auth,LIST))["tools"],tools)
            self.assertTrue(self.c.handle("files-status",{})["environments"])
        if not hasattr(self,"trials"):
            self.record["children"]=check_children()
            (ROOT/"out"/"environments-check.json").write_text(json.dumps(self.record,indent=2)+"\n",encoding="utf8")


def main(trials=()):
    logging.getLogger("asyncio").setLevel(logging.ERROR)
    run=LocalEnvironments("workflow")
    if trials:run.trials=trials
    return not unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite([run])).wasSuccessful()


if __name__=="__main__":
    raise SystemExit(main())
