"""Offline environment selection, sandbox boundary, grants, cancellation and v3 compatibility."""
from __future__ import annotations
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from .support import Fixture
from . import test_computer as cases, test_devtools as direct
from .test_mcp import INIT,LIST,call
from webagy import computer as fs,devtools as dev,env_run as run,dev_runtime,env_node as node
from webagy import env_pytest as pytest,env_python as py,env_sources as src,env_runner_data as runner
from webagy.guard import Fault,ROOT
from webagy.store import flag,now


class Environment(Fixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.root=self.home/"project"
        self.root.mkdir()
        self.default=py.Python(Path(sys.base_prefix),Path(sys.base_prefix),sys.version_info.minor,"default")
        self.inputs=lambda:src.Inputs(self.root,lambda:None)

    def write(self,name,text):
        p=self.root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(text,encoding="utf-8")
        return p

    def test_busy_node_image_cleanup_keeps_timeout_and_runs_once(self):
        # A genuine Windows handle without FILE_SHARE_DELETE outlives the run.
        import threading,win32file
        releases=[]
        work=[]
        try:
            with self.assertRaises(Fault) as failure:
                with dev_runtime.stage_for(self.s) as stage:
                    work.append(stage)
                    image=stage/"bin"
                    image.mkdir()
                    image=image/"node.exe"
                    image.write_bytes(b"placeholder")
                    handle=win32file.CreateFile(str(image),0x80000000,3,None,3,0,None)
                    timer=threading.Timer(.17,handle.Close)
                    releases.append(timer)
                    timer.start()
                    raise Fault("TIMEOUT","模拟隔离超时")
            self.assertEqual(failure.exception.code,"TIMEOUT")
            self.assertEqual(len(work),1)
            self.assertFalse(stage.exists())
        finally:
            for t in releases:t.join()

    def test_cleanup_retries_only_transient_locks_and_verifies_identity(self):
        from unittest.mock import Mock
        import ctypes
        folder=self.home/"dev-cleanup"
        folder.mkdir()
        stamp=folder.lstat()
        with patch.object(dev_runtime.time,"sleep"):
            temp=Mock()
            temp.cleanup.side_effect=[ctypes.WinError(5),ctypes.WinError(32),None]
            dev_runtime._release_stage(temp,folder,stamp)
            self.assertEqual(temp.cleanup.call_count,3)
            temp=Mock()
            temp.cleanup.side_effect=ctypes.WinError(5)
            with self.assertRaises(Fault) as busy:
                dev_runtime._release_stage(temp,folder,stamp)
            self.assertEqual(busy.exception.code,"STAGE_BUSY")
            self.assertEqual(temp.cleanup.call_count,8)
            temp=Mock()
            temp.cleanup.side_effect=ctypes.WinError(3)
            with self.assertRaises(OSError):dev_runtime._release_stage(temp,folder,stamp)
            self.assertEqual(temp.cleanup.call_count,1)
            temp=Mock()
            temp.cleanup.side_effect=ctypes.WinError(5)
            with self.assertRaises(Fault) as changed:
                dev_runtime._release_stage(temp,folder,self.home.lstat())
            self.assertEqual(changed.exception.code,"STAGE")
            self.assertEqual(temp.cleanup.call_count,1)

    def test_venv_only_uses_registered_python_and_site_order(self):
        self.write(".venv/pyvenv.cfg","home = "+sys.base_prefix+"\ninclude-system-site-packages = true\n")
        self.write(".venv/Scripts/python.exe","not an executable")
        self.write(".venv/Lib/site-packages/module.py","value=5")
        with patch.object(py,"catalog",return_value=[self.default]):
            env=py.resolve(self.inputs())
        self.assertEqual(env.kind,"venv")
        self.assertEqual(env.base,Path(sys.base_prefix))
        self.assertEqual(env.sites(),[self.root/".venv/Lib/site-packages",Path(sys.base_prefix)/"Lib/site-packages"])
        self.assertNotIn(sys.base_prefix,str(env.describe()))

    def test_no_external_venv_home_or_mismatched_minor(self):
        for marker in ("home = "+str(self.home),"home = \\\\invalid.example\\test",
                       "home = "+sys.base_prefix+"\nversion = 3.2"):
            self.write(".venv/pyvenv.cfg",marker)
            with patch.object(py,"catalog",return_value=[self.default]), self.assertRaises(Fault):
                py.resolve(self.inputs())

    def test_conda_name_requires_single_registered_match(self):
        self.write("environment.yml","name: lab\nprefix: ignored\nvariables:\n  X: ignored\n")
        a=py.Python(self.home/"a/lab",self.home/"a/lab",12,"conda")
        b=py.Python(self.home/"b/lab",self.home/"b/lab",12,"conda")
        with patch.object(py.Python,"version",return_value="3.12.10"):
            with patch.object(py,"catalog",return_value=[self.default,a]):
                self.assertEqual(py.resolve(self.inputs()),a)
            for entries in [[self.default],[a,b]]:
                with patch.object(py,"catalog",return_value=entries),self.assertRaises(Fault):
                    py.resolve(self.inputs())

    def test_python_version_and_project_constraints(self):
        self.write(".python-version","3.11.5\n")
        self.write("pyproject.toml",'[project]\nrequires-python=">=3.11,<3.12"\n')
        other=py.Python(self.home/"cpy",self.home/"cpy",11,"registered")
        with patch.object(py.Python,"version",autospec=True,side_effect=lambda p:"3.11.5" if p.minor==11 else "3.12.0"),patch.object(py,"catalog",return_value=[self.default,other]):
            self.assertEqual(py.resolve(self.inputs()),other)
            for s in ("3.11.7","3.12","tool.bat","../env","3.9 3.11"):
                self.write(".python-version",s)
                with self.assertRaises(Fault):py.resolve(self.inputs())

    def test_dependency_names_not_urls_or_commands(self):
        self.write("requirements.txt","rapidfuzz>=3.0\n-r external.txt\nrequests @ https://example.invalid/lib\n")
        self.write("pyproject.toml",'[project]\ndependencies=["PyYAML", "scipy>=1"]\n')
        names=py.requested({"one.py":"import click, numpy as np\nfrom pandas import Series\nv=import_module('attrs')"},self.inputs(),False,True)
        self.assertTrue({"pyyaml","scipy","click","numpy","pandas","attrs","rapidfuzz","pytest"}<=names)
        self.assertFalse({"requests","external","https"}&names)

    def test_environment_declarations_are_rechecked(self):
        p=self.write("package.json",'{"scripts":{}}')
        inputs=self.inputs()
        node.manifest(inputs)
        p.write_text("{}")
        with self.assertRaises(Fault):inputs.verify()
        inputs=self.inputs()
        self.assertFalse(inputs.presence(self.root/"node_modules"))
        (self.root/"node_modules").mkdir()
        with self.assertRaises(Fault):inputs.verify()

    def test_dependency_swap_blocks_publication(self):
        name=self.write("node_modules/app/index.js","exports.value=1")
        inputs=self.inputs()
        inputs.copy_tree(self.root/"node_modules",self.home/"copy",node.library,strict=True)
        name.write_text("exports.value=21")
        with self.assertRaises(Fault):inputs.verify()

    def test_dependencies_ignore_shell_environment_and_secrets(self):
        for n in ["pkg/.env","pkg/.npmrc","pkg/secret.json","pkg/scripts.cmd","pkg/token.txt","pkg/key.pem",
                  "pkg/.git/data.json","pkg/subfile.db","pkg/custom.exe","pkg/sitecustomize.py","pkg/ok.js"]:
            self.write("node_modules/"+n,"not executed")
        dest=self.home/"copy"
        self.inputs().copy_tree(self.root/"node_modules",dest,node.library)
        self.assertEqual([p.name for p in dest.rglob("*") if p.is_file()],["ok.js"])

    def test_hardlinked_private_file_is_rejected(self):
        target=self.write("node_modules/a/index.js","synthetic")
        os.link(target,self.home/"outside.data")
        with self.assertRaises(Fault):
            self.inputs().copy_tree(self.root/"node_modules",self.home/"copy",node.library,strict=True)

    def test_conda_stdlib_hardlinks_are_narrowly_scoped(self):
        for name in ("secrets.py","token.py"):
            lib=self.write("miniconda3/envs/demo/Lib/"+name,"# synthetic standard module")
            other=self.root/"miniconda3/pkgs/python-3.11.14-fixture/Lib"/name
            other.parent.mkdir(exist_ok=True,parents=True)
            os.link(lib,other)
            self.assertTrue(src.valid_links(lib,lib.lstat()))
            os.link(lib,self.home/name)
            self.assertFalse(src.valid_links(lib,lib.lstat()))

    def test_single_worker_and_disposable_vite_lock_compatibility(self):
        mods=self.root/"node_modules"
        self.assertEqual(node.normalize("vite build",mods),"vite build")
        self.write("node_modules/vite/dist/node/cli.js","--bypass-lock")
        self.assertEqual(node.normalize("tsc -b && vite build",mods),"tsc -b && vite build --bypass-lock")
        self.assertIn("--maxWorkers=1",node.normalize("vitest run"))
        self.assertEqual(node.normalize("jest"),"jest --runInBand")
        with self.assertRaises(Fault):node.normalize("vitest run --pool=forks")

    def test_count_skipped_js_tests_conservatively(self):
        with dev_runtime.stage_for(self.s) as stage:
            for command,line in [("vitest run"," Tests  1 passed | 1 skipped (2)"),("jest","Tests: 1 passed, 1 skipped, 2 total")]:
                data=run.npm_report("test",command,line,0,stage,{})
                self.assertEqual((data["total"],data["passed"],data["state"]),(2,1,"failed"))

    def test_sizing_limits_and_cancellation(self):
        self.write("node_modules/one.js","export const a=1")
        with patch.object(src,"MAX_FILES",0),self.assertRaises(Fault):
            self.inputs().copy_tree(self.root/"node_modules",self.home/"copy1",node.library)
        def cancel():raise Fault("STOP","stop")
        with self.assertRaisesRegex(Fault,"stop"):
            src.Inputs(self.root,cancel).copy_tree(self.root/"node_modules",self.home/"copy2",node.library)

    def test_runner_abi_and_staging_integrity(self):
        for minor,major in ((9,8),(10,9),(11,9),(12,9),(14,9)):
            files=runner.expected(minor)
            self.assertEqual(sum(f.startswith("pytest-") for f in files),1)
            self.assertTrue(any(f.startswith("pytest-"+str(major)) for f in files))
            self.assertEqual(any(f.startswith("tomli") for f in files),minor<11)
            self.assertEqual(len(files),len({f.split("-")[0] for f in files}))
        with patch.object(runner,"BASE",self.root):
            for name in runner.expected(12):self.write(name,"bad wheel")
            with self.assertRaisesRegex(Fault,"校验"):runner.unpack(self.home,12,lambda:None)

    def test_pytest_configuration_never_forwards_flags(self):
        self.write("pytest.ini","[pytest]\naddopts = -p external_plugin\npythonpath = src\ntestpaths = specs\npython_files = calc_*.py\n")
        inputs=self.inputs()
        cfg=pytest.options(inputs)
        self.assertIn("pythonpath = src",cfg)
        self.assertNotIn("external_plugin",cfg)
        self.assertTrue(pytest.locked_test(inputs,"specs/calc_check.py"))
        self.assertFalse(pytest.locked_test(inputs,"src/impl.py"))
        for s in ("../","C:/work","//server/foo","-p","../../outside",".env"):
            self.write("pytest.ini","[pytest]\npythonpath = "+s)
            with self.assertRaises(Fault):pytest.options(self.inputs())

    def test_pytest_empty_skipped_incomplete_and_error_cannot_pass(self):
        for vals in ((0,0,0,0),(1,0,1,0),(2,1,0,0),(1,1,0,1)):
            total,passed,skip,err=vals
            obj=dict(total=total,passed=passed,failed=0,skipped=skip,errors=err,expected_failures=0,unexpected=0,version="9.2.0")
            self.assertEqual(pytest.parse(0,"__WEBAGY_PYTEST__"+json.dumps(obj),self.root)["state"],"failed")
        with self.assertRaises(Fault):pytest.parse(0,"no summary",self.root)

    def test_fixed_npm_syntax(self):
        for s in ["node --test","tsc -b && vite build","vitest run","node tools/build.js","jest --runInBand"]:
            node.parse_script(s)
        for s in ["npm i","node -e x","git status","cmd /c test","node --eval test","node --test && npm test",
                  "node --test;whoami","tsc & vite build","node ../file.js","node https://example.invalid/main.js",
                  "node --test --require foo","node --test --env-file=.env","vite","next dev","vite build | x","node %appdata%/go.js"]:
            with self.assertRaises(Fault,msg=s):node.parse_script(s)
        self.assertIn("--test-isolation=none",node.normalize("node --test"))
        self.assertIn("--offline",node.npm_args([],"test"))
        with self.assertRaises(Fault):node.npm_args([],"install")

    def test_metadata_projection_excludes_other_scripts_and_urls(self):
        self.write("package.json",json.dumps(dict(name="demo",scripts=dict(posttest="node fail.js",test="node --test",start="node no.js"),
                        dependencies={"bad":"https://example.invalid/file","ok":"^1.0.0"},private=True)))
        with dev_runtime.stage_for(self.s) as stage:
            node.write_meta(self.inputs(),stage,["test"])
            manifest=json.loads((stage/"project/package.json").read_text())
            self.assertEqual(set(manifest["scripts"]),{"test"})
            self.assertEqual(manifest["dependencies"],{"ok":"^1.0.0"})

    def test_automatic_suite_selection_and_unsupported_script(self):
        self.assertEqual(run.select(self.inputs(),"python",{"a.py":"def test_it():\n pass"}),"pytest")
        self.assertEqual(run.select(self.inputs(),"python",{"a.py":"import unittest"}),"python")
        for scripts,expected in [({},"node"),({"test":"node --test"},"npm_test"),({"build":"tsc"},"npm_build"),
                                 ({"test":"node --test","build":"tsc"},"npm_test_build")]:
            self.write("package.json",json.dumps(dict(scripts=scripts)))
            self.assertEqual(run.select(self.inputs(),"node",{}),expected)
        self.write("package.json",'{"scripts":{"test":"npm install","build":"tsc"}}')
        with self.assertRaises(Fault):run.select(self.inputs(),"node",{})
        self.assertEqual(node.describe(self.inputs())["test"],"restricted")

    def test_no_mixed_language_tested_patch(self):
        self.assertEqual(run.language("auto",[{"path":"calculate.py"}]),"python")
        self.assertEqual(run.language("auto",[{"path":"calculate.ts"}]),"node")
        with self.assertRaises(Fault):run.language("auto",[{"path":"calc.py"},{"path":"ui.js"}])

    def test_npm_never_reports_zero_tests_as_success(self):
        with dev_runtime.stage_for(self.s) as stage:
            for script,out in (("node --test","no output"),("jest","No tests found"),("vitest run","No test files found")):
                self.assertEqual(run.npm_report("test",script,out,0,stage,{})["state"],"failed")
            data=run.npm_report("test","node task.js","completed",0,stage,{})
            self.assertNotIn("total",data)
            self.assertEqual(data["evidence"],"exit_code")


class Grants(direct.DirectFixture,unittest.TestCase):
    def enable(self,*,development=True,environments=True,all_chats=True):
        view=self.d.call("files-preview",{})
        self.d.call("files-arm",dict(confirm=True,token=view["token"],minutes=60,allChats=all_chats,
                    development=development,environments=environments,modes={"R":"read","S":"write"}))

    def test_only_local_explicit_environment_consent(self):
        for op in dev.ENV_TOOLS:
            with self.assertRaisesRegex(Fault,"环境权限"):self.invoke(op,directory=direct.WORK)
        with self.assertRaises(Fault):self.enable(development=False)
        with self.assertRaises(Fault):self.enable(all_chats=False)
        with self.assertRaises(Fault):self.enable(environments=1)
        with self.assertRaises(Fault):self.invoke(dev.PATCH,directory=direct.WORK,suite="auto",edits=[self.edit],request_key="bad-123")
        self.assertFalse(fs.status(self.f)["environments"])

    def test_disabled_readonly_and_no_root(self):
        self.enable()
        for name in ("R:/demo","S:/","S:/Windows","S:/demo/.venv","S:/demo/node_modules"):
            with self.assertRaises(Fault):self.invoke(dev.ENV_INSPECT,directory=name)
        self.d.call("files-dev-stop",{"confirm":True})
        with self.assertRaises(Fault):self.invoke(dev.ENV_INSPECT,directory=direct.WORK)
        state=fs.status(self.f)
        self.assertTrue(state["active"])
        self.assertFalse(state["development"] or state["environments"])

    def test_restart_preserves_scope_but_rearm_drops_it(self):
        self.enable()
        self.assertTrue(fs.Desk(self.s).desk_status({})["environments"])
        self.arm()
        self.assertFalse(fs.status(self.f)["environments"])
        with self.assertRaises(Fault):self.invoke("run_npm_test",directory=direct.WORK)

    def test_config_mutation_after_test_and_before_write_blocks_patch(self):
        self.enable()
        config=self.path/"pytest.ini"
        config.write_text("[pytest]\n")
        def run_changed(project,*args,**kwargs):
            with project.locked() as inputs:inputs.inspect("pytest.ini")
            config.write_text("[pytest]\ntestpaths = elsewhere")
            return {"state":"ok","passed":1,"total":1}
        with patch.object(run.Project,"run",run_changed),self.assertRaisesRegex(Fault,"改变"):
            self.invoke(dev.PATCH,directory=direct.WORK,suite="pytest",edits=[self.edit],request_key="early-123")
        self.assertEqual((self.path/"units.py").read_bytes(),b"scale=10\r\n")

    def test_revoke_between_execution_and_result(self):
        self.enable()
        def during(*args,**kw):
            self.d.call("files-dev-stop",{"confirm":True})
            return dict(state="ok",total=1,passed=1)
        with patch.object(run.Project,"run",during),self.assertRaises(Fault):
            self.invoke(dev.PATCH,directory=direct.WORK,suite="auto",edits=[self.edit],request_key="revoke-123")
        self.assertEqual((self.path/"units.py").read_bytes(),b"scale=10\r\n")
        with self.f.db() as c:
            self.assertFalse(flag(c,"env_work"))
            self.assertFalse(c.execute("SELECT COUNT(*) FROM dev_results").fetchone()[0])

    def test_project_discovery_locks_custom_test_names(self):
        self.enable()
        (self.path/"pytest.ini").write_text("[pytest]\npython_files=units.py\n")
        with self.assertRaisesRegex(Fault,"自定义"):
            self.invoke(dev.PATCH,directory=direct.WORK,suite="pytest",edits=[self.edit],request_key="custom-123")

    def test_environment_inspection_returns_no_private_paths_or_scripts(self):
        self.enable()
        (self.path/"package.json").write_text(json.dumps({"scripts":{"test":"node private-script.js"}}))
        with patch.object(run.rt,"execute",side_effect=AssertionError("execution")):
            info=self.invoke(dev.ENV_INSPECT,directory=direct.WORK)
        self.assertNotIn("private-script",str(info))
        self.assertNotIn(sys.base_prefix,str(info))
        self.assertNotIn("work_ref",info)
        self.assertEqual(info["node"]["test"],"available")


class Contracts(Fixture,unittest.IsolatedAsyncioTestCase):
    asyncSetUp=cases.HttpFiles.asyncSetUp
    invoke=cases.HttpFiles.invoke
    servers=cases.HttpFiles.servers
    connect=cases.HttpFiles.connect

    async def test_v3_survives_cancel_then_v4_only_after_real_exchange(self):
        prior_app=self.app.versions[fs.V3].app.gateway
        async with self.servers(),prior_app.router.lifespan_context(prior_app.app):
            old=await self.connect(v3=True)
            headers=await self.invoke(old,INIT,path="/v3/mcp")
            self.assertNotIn("inspect_project_environment",headers["instructions"])
            self.assertEqual(len((await self.invoke(old,LIST,path="/v3/mcp"))["tools"]),44)
            p=self.c.handle("files-preview",{})
            self.assertTrue(p["supportsDev"] and not p["supportsEnv"])
            args=dict(minutes=60,modes={"S":"write","R":"read"},allChats=True,development=True,confirm=True)
            with self.assertRaises(Fault):
                self.c.handle("files-arm",dict(args,token=p["token"],environments=True))
            self.c.handle("files-arm",dict(args,token=self.c.handle("files-preview",{})["token"]))
            self.c.handle("oauth-arm",{})
            self.c.handle("files-cancel",{"confirm":True})
            state=self.c.handle("files-status",{})
            self.assertTrue(state["active"] and state["development"] and state["usingV3"])
            self.assertFalse(state["environments"] or state["linked"])
            self.assertTrue(state["url"].endswith("/v4/mcp"))
            self.assertFalse((await self.invoke(old,call("list_drives"),path="/v3/mcp"))["isError"])
            await self.invoke(old,INIT,status=401)
            fresh=await self.connect()
            await self.invoke(fresh,INIT,path="/v3/mcp",status=401)
            await self.invoke(old,INIT,path="/v3/mcp",status=401)
            self.assertFalse(self.c.handle("files-status",{})["active"])
            init=await self.invoke(fresh,INIT)
            self.assertIn("inspect_project_environment",init["instructions"])
            tools=(await self.invoke(fresh,LIST))["tools"]
            self.assertEqual(len(tools),48)
            self.assertTrue(dev.ENV_TOOLS<={t["name"] for t in tools})
            self.assertTrue((await self.invoke(fresh,call("run_npm_build",directory=direct.WORK)))["isError"])
