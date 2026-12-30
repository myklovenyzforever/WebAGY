"""Project permissions and transaction tests. Runtime integration is in tools.verify_project."""
import unittest
from unittest.mock import patch
from tests.support import Fixture
from webagy import project, consent, edits
from webagy.desktop import Controller
from webagy.engine import Engine
from webagy.guard import scan, Fault
from webagy.store import now

GREEN={"total":2,"passed":2,"state":"ok","log":"synthetic"}

class Project(Fixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.root=self.home/"sample"
        self.root.mkdir()
        self.file=self.root/"src.py"
        self.file.write_bytes(b"x=1\r\n")
        (self.root/"test_unit.py").write_text("test=1")
        (self.root/"child").mkdir()
        (self.root/"child"/"extra.py").write_text("a=3")
        self.pid=self.s.publish_snapshot(scan(self.root,allow_test_root=True))
        self.w=self.s.new_work(self.pid,"开发")
        self.c=Controller(self.s)
        self.api=Engine(self.s,"http")
        consent.setup(self.s)
        with self.s.db(True) as db:
            db.execute("INSERT INTO oauth_clients VALUES('user',X'00','app',?)",(now()+consent.DAY*2,))
            db.execute("INSERT INTO oauth_grants VALUES('ok','app','user','ok','refresh',?)",(now()+consent.DAY,))
        self.addCleanup(project.CLIENT.reset,project.CLIENT.set("ok"))
        self.runner=self.enterContext(patch("webagy.local_tests.run",side_effect=lambda *a,**kw:dict(GREEN)))
        self.enterContext(patch("webagy.local_tests.engines",return_value=["python"]))
        self.n=0
        self.setup_args=dict(work=self.w,checkpoint=self.ref(self.w),epoch=0,folder=str(self.root))

    def start(self,minutes=0):
        p=self.c.handle("project-preview",self.setup_args)
        self.c.handle("project-grant",dict(work=self.w,token=p["token"],engine="python",minutes=minutes,confirm=True))

    def modify(self,path="src.py",old="x=1",new="x=2",**opts):
        self.n+=1
        args=dict(checkpoint_ref=self.ref(self.w),request_key=f"change-{self.n}",
                  edits=[dict(path=path,old=old,new=new)],reason="Edit")
        return self.api.call(project.PATCH,self.w,**{**args,**opts})

    def denied(self,code,fn,*args,**kwargs):
        with self.assertRaises(Fault) as err:fn(*args,**kwargs)
        self.assertEqual(err.exception.code,code)

    def save(self,path="src.py",text="x=8\r\n",**kwargs):
        w=next(t for t in self.s.state()["works"] if t["id"]==self.w)
        args=dict(work=self.w,path=path,text=text,epoch=w["epoch"],
                  checkpoint=self.ref(self.w),publish=w["mode"]=="project")
        return self.c.handle("editor-save",args|kwargs)

    def test_editor_publish_follows_sandbox(self):
        self.start()
        project.CLIENT.set(None)
        self.runner.side_effect=lambda *a,**kw:dict(GREEN,state="failed")
        self.assertEqual(self.save()["state"],"staged")
        self.assertEqual(self.file.read_bytes(),b"x=1\r\n")
        self.runner.side_effect=lambda *a,**kw:dict(GREEN)
        self.assertEqual(self.save(text="x=10\r\n")["state"],"written")
        self.assertEqual(self.file.read_bytes(),b"x=10\r\n")
        self.denied("TEST_LOCKED",self.save,"test_unit.py")
        self.denied("SOURCE_SCOPE",self.save,"other/new.py")
        self.denied("MODE",self.save,publish=False)
        self.denied("ACCESS",self.modify)

    def batch(self,docs,**options):
        w=next(t for t in self.s.state()["works"] if t["id"]==self.w)
        return self.c.handle("editor-save",dict(work=self.w,checkpoint=self.ref(self.w),epoch=w["epoch"],
            publish=w["mode"]=="project",documents=[dict(path=p,text=t) for p,t in docs])|options)

    def test_editor_batch_checks_all_paths_before_commit(self):
        self.start()
        initial=self.ref(self.w)
        ran=self.runner.call_count
        for code,p in (("TEST_LOCKED","test_unit.py"),("SOURCE_SCOPE","missing/other.py"),
                       ("EXISTS","SRC.PY"),("EXISTS","src.py"),("SOURCE","manual.pdf.txt")):
            self.denied(code,self.batch,[("src.py","x=2"),(p,"x=4")])
        self.assertEqual(self.ref(self.w),initial)
        self.assertEqual(self.runner.call_count,ran)
        self.assertEqual(self.file.read_bytes(),b"x=1\r\n")

    def test_batch_version_and_conflict_boundaries(self):
        initial=self.ref(self.w)
        self.denied("EXISTS",self.batch,[("fresh.py",""),("fresh.py/other.py","")])
        self.denied("EXISTS",self.batch,[("fresh.py",""),("FRESH.py","")])
        self.denied("STALE",self.batch,[("src.py","x=5")],checkpoint=self.ca)
        self.denied("MODE",self.batch,[("src.py","x=5")],publish=True)
        self.assertEqual(self.ref(self.w),initial)
        result=self.batch([("src.py","x=4"),("child/extra.py","n=7")])
        self.assertEqual(result["rev"],1)
        self.denied("STALE",self.batch,[("src.py","x=6")],checkpoint=initial)
        self.assertEqual(self.batch([("src.py","x=4")])["state"],"unchanged")
        self.assertEqual(self.ref(self.w),result["checkpoint_ref"])
        self.assertEqual(self.file.read_bytes(),b"x=1\r\n")

    def test_project_reservations_exclude_desktop_writers(self):
        from webagy.store import begin, end, work
        self.start()
        for op in ("editor_save","project_retest"):
            with self.s.db(True) as c:
                call=begin(c,work(c,self.w),op,"local")
            self.denied("BUSY",self.modify)
            with self.s.db(True) as c:
                end(c,call,"done")

    def test_loop_editor_respects_test_baseline(self):
        with patch("webagy.loop.check_enable"):
            self.s.access(self.w,"http","loop",15,checkpoint=self.ref(self.w),expected_epoch=0)
        self.denied("TEST_LOCKED",self.save,"test_unit.py")
        self.assertEqual(self.save("test_more.py","a=2")["state"],"copy")
        self.s.access(self.w,"local")
        self.assertEqual(self.save("test_unit.py","test=2")["state"],"copy")

    def test_editor_local_snapshot_and_stale(self):
        self.assertEqual(self.save()["state"],"copy")
        self.assertEqual(self.file.read_bytes(),b"x=1\r\n")
        self.denied("STALE",self.save,checkpoint=self.setup_args["checkpoint"])
        self.denied("STALE",self.save,epoch=7)
        self.denied("PATH",self.save,"../file.py")
        self.denied("SENSITIVE",self.save,text="password='synthetic-test-only'")
        self.denied("SOURCE",self.save,"sample.pdf.txt")
        self.denied("EXISTS",self.save,"SRC.py")
        self.denied("MODE",self.save,publish=True)
        self.assertEqual(self.save("notes.py",text="")["state"],"copy")
        self.assertEqual(self.save("notes.py",text="a=3")["state"],"copy")
        self.runner.assert_not_called()

    def test_watch_and_external_change(self):
        q=lambda **args:self.c.handle("watch",dict(work=self.w,**args))
        self.assertIsNone(q())
        self.c.handle("watch-set",self.setup_args)
        self.assertEqual(q()["files"],[])
        self.file.write_text("x=555")
        self.assertEqual(q()["files"],[dict(path="src.py",status="已修改")])
        self.assertEqual(q(path="src.py")["new"],"x=555")
        self.save()
        self.assertEqual(q()["files"][0]["status"],"冲突")
        self.assertEqual(self.file.read_text(),"x=555")
        self.file.write_text("password='synthetic-test-only'")
        self.denied("WATCH",q,path="src.py")
        (self.root/"unselected.py").write_text("owned=42")
        self.denied("SCOPE",q,path="unselected.py")
        self.file.unlink()
        self.assertEqual(q()["files"][0]["status"],"已移除")
        self.c.handle("watch-set",dict(work=self.w))
        self.assertIsNone(q())

    def test_watch_stops_at_revocation(self):
        self.start()
        self.assertEqual(self.c.handle("watch",dict(work=self.w))["files"],[])
        self.file.write_text("x=2")
        self.denied("DISK_CONFLICT",self.save)
        self.s.access(self.w,"local")
        self.assertIsNone(self.c.handle("watch",dict(work=self.w)))

    def test_session_across_controller_restart(self):
        from webagy.store import Store
        scene=dict(v=1,studio=dict(edit="offline-recovery-unique-text",cursor=42))
        self.c.handle("desk-session",dict(work=self.w,layout=scene))
        restarted=Controller(Store(self.home))
        self.assertEqual(restarted.handle("desk-session",dict(work=self.w)),scene)
        self.assertIsNone(restarted.handle("desk-session",dict(work=self.b)))
        import subprocess,sys,json
        code=("import sys,json;from webagy.store import Store;from webagy.desktop import Controller;"
              "s=Controller(Store(sys.argv[1]));v=s.handle('desk-session',dict(work=sys.argv[2]));"
              "print(json.dumps(v))")
        restored=subprocess.check_output([sys.executable,"-X","utf8","-B","-c",code,str(self.home),self.w],
                                         timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(json.loads(restored),scene)
        with self.s.db() as c:
            self.assertNotIn(b"offline-recovery",c.execute("SELECT protected FROM desk_sessions").fetchone()[0])
        self.assertEqual(self.ref(self.w),self.setup_args["checkpoint"])
        self.runner.assert_not_called()

    def test_grant_exact_confirmation_and_directory(self):
        p=self.c.handle("project-preview",self.setup_args)
        self.assertNotIn("family",p)
        self.assertNotIn("test_unit.py",p["editable"]["python"])
        args=dict(work=self.w,token=p["token"],engine="python",minutes=0)
        self.denied("PROJECT",self.c.handle,"project-grant",args)
        self.denied("PROJECT",self.c.handle,"project-grant",dict(**args,confirm=True))
        self.file.write_text("x=4")
        self.denied("DISK_CONFLICT",self.start)
        self.runner.assert_not_called()

    def test_family_and_transport(self):
        self.start()
        self.denied("ACCESS",Engine(self.s,"stdio").call,"resume_work",self.w)
        self.denied("SCOPE",self.api.call,"propose_patch",self.w,request_key="forbidden")
        project.CLIENT.set("another")
        self.denied("ACCESS",self.api.call,"resume_work",self.w)
        self.denied("ACCESS",self.modify)
        project.CLIENT.set("ok")
        with self.s.db(True) as db:db.execute("DELETE FROM oauth_grants")
        self.denied("REVOKED",self.modify)
        self.assertEqual(self.runner.call_count,1)

    def test_entry_requires_local_selection(self):
        p=self.c.handle("project-preview",self.setup_args)
        self.denied("ENTRY",self.c.handle,"project-grant",dict(work=self.w,token=p["token"],
                    engine="python",minutes=480,confirm=True,entry="test_unit.py"))
        self.runner.assert_not_called()
        self.start()
        self.modify()
        self.assertIsNone(self.runner.call_args.kwargs["entry"])

    def test_desktop_retest_no_write_or_arguments(self):
        self.start()
        self.runner.side_effect=lambda *a,**kw:dict(GREEN,state="failed",passed=1)
        self.assertEqual(self.modify()["state"],"staged")
        args=dict(work=self.w,checkpoint=self.ref(self.w),epoch=self.s.state(self.w)["works"][0]["epoch"])
        self.runner.side_effect=lambda *a,**kw:dict(GREEN)
        run=lambda **kw:self.c.handle("project-retest",args|kw)
        self.denied("SCOPE",run,entry="src.py")
        self.denied("STALE",run,epoch=0)
        self.denied("STALE",run,checkpoint=self.setup_args["checkpoint"])
        project.CLIENT.set(None)
        self.assertEqual(run()["passed"],2)
        self.assertEqual(self.file.read_bytes(),b"x=1\r\n")
        self.assertEqual(self.s.state(self.w)["direct"]["disk_rev"],0)
        self.assertEqual(self.s.state(self.w)["jobs"][0]["origin"],"local")
        self.s.access(self.w,"local")
        self.denied("STALE",run)

    def test_desktop_retest_cancel_if_revoked(self):
        self.start()
        args=dict(work=self.w,checkpoint=self.ref(self.w),epoch=self.s.state(self.w)["works"][0]["epoch"])
        def stop(*a,**kw):
            self.s.access(self.w,"local")
            a[3]()
            self.fail("should abort")
        self.runner.side_effect=stop
        self.denied("STALE",self.c.handle,"project-retest",args)
        self.assertEqual([c["state"] for c in self.s.state(self.w)["calls"] if c["op"]=="project_retest"],["failed"])

    def test_files_and_test_scope(self):
        self.start()
        self.denied("TEST_LOCKED",self.modify,"test_unit.py","test=1","test=2")
        self.denied("SOURCE_SCOPE",self.modify,"startup.pyw","","x")
        self.denied("SOURCE_SCOPE",self.modify,"scripts/a.py","","x")
        self.denied("SOURCE_SCOPE",self.modify,"setup.py","","x")
        self.denied("SOURCE_SCOPE",self.modify,"score.js","","x")
        self.denied("PATH",self.modify,"../escape.py","","x")
        (self.root/"notselected.py").write_text("keep")
        self.denied("DISK_CONFLICT",self.modify,"notselected.py","","x")
        self.assertEqual((self.root/"notselected.py").read_text(),"keep")
        self.assertEqual(self.runner.call_count,1)

    def test_revoke_mid_run(self):
        self.start()
        def revoke(files,*args,**kw):
            self.s.access(self.w,"local")
            return dict(GREEN)
        self.runner.side_effect=revoke
        self.denied("ACCESS",self.modify)
        self.assertEqual(self.file.read_bytes(),b"x=1\r\n")
        self.assertEqual(self.ref(self.w),self.setup_args["checkpoint"])

    def test_conflict_during_test_and_undo(self):
        self.start()
        result=self.modify()
        def race(*a,**kw):
            self.file.write_text("unrelated")
            return dict(GREEN)
        self.runner.side_effect=race
        self.denied("DISK_CONFLICT",self.modify,old="x=2",new="x=3")
        self.denied("DISK_CONFLICT",project.undo,self.s,self.w,result["checkpoint_ref"],1)
        self.assertEqual(self.file.read_text(),"unrelated")

    def test_multi_file_recovery(self):
        self.start()
        original=project.swap
        def interrupted(p,a,b):
            if p==self.file:raise OSError("fixture")
            original(p,a,b)
        with patch.object(project,"swap",side_effect=interrupted):
            self.denied("INTERNAL",self.modify,edits=[dict(path="other.py",old="",new="ok"),
                         dict(path="src.py",old="x=1",new="x=2")])
        self.assertFalse((self.root/"other.py").exists())
        self.assertFalse(list(self.home.glob("recovery*")))
        self.assertEqual(self.ref(self.w),self.setup_args["checkpoint"])
        self.assertEqual(self.file.read_bytes(),b"x=1\r\n")

    def test_conflicting_workspace(self):
        self.start()
        for root in [self.root,self.root/"child"]:
            pid=self.s.publish_snapshot(scan(root,allow_test_root=True))
            other=self.s.new_work(pid,"开发二")
            self.denied("OVERLAP",project.preview,self.s,other,self.ref(other),0,root)

    def test_stale_and_no_test_regression(self):
        self.start(480)
        initial=self.ref(self.w)
        self.runner.side_effect=lambda *a,**kw:dict(GREEN,passed=1,total=1)
        staged=self.modify()
        self.assertEqual(staged["state"],"staged")
        self.assertEqual(self.file.read_bytes(),b"x=1\r\n")
        self.denied("STALE",self.modify,checkpoint_ref=initial)
        self.denied("PROJECT",edits.restore,self.s,self.w,self.ref(self.w),initial)
        self.denied("SCOPE",self.s.access,self.w,"http")
        self.s.access(self.w,"local")
        edits.restore(self.s,self.w,self.ref(self.w),initial)

    def test_no_lost_update_or_retroactive_undo(self):
        self.start()
        self.modify()
        self.assertEqual(self.file.read_bytes(),b"x=2\r\n")
        self.s.access(self.w,"local")
        edits.restore(self.s,self.w,self.ref(self.w),self.setup_args["checkpoint"])
        self.denied("STALE",project.undo,self.s,self.w,self.ref(self.w),1)
        self.assertEqual(self.file.read_bytes(),b"x=2\r\n")
