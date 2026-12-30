"""Development session permissions and atomicity. Real WASI runs are in tools.verify_loop."""
import unittest
from unittest.mock import patch
from .support import Fixture
from webagy import consent, loop
from webagy.guard import Fault, digest
from webagy.store import js, now, work
from webagy.engine import Engine


def simulated(store,files):
    return {"state":"failed","total":14,"passed":3,"failed":3,"errors":8,"log":"synthetic",
            "snapshot_sha256":digest(js(files)),"runtime":"fixture"}


class LoopSession(Fixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        runtime=patch.object(loop,"run",side_effect=simulated)
        self.run_tests=runtime.start()
        self.addCleanup(runtime.stop)
        self.w=loop.example(self.s)
        self.http=Engine(self.s,"http")
        self.cp=self.ref(self.w)
        self.edit=dict(path="units.py",old="1e-4",new="1e-5")

    def values(self):
        with self.s.db() as c:
            return work(c,self.w)

    def propose(self,edits=None,key="batch-01",cp=None):
        return self.http.call("propose_patch",self.w,checkpoint_ref=cp or self.cp,reason="修复",
                              edits=edits or [self.edit],request_key=key)

    def fails(self,code,fn,*args,**kwargs):
        with self.assertRaises(Fault) as exc:
            fn(*args,**kwargs)
        self.assertEqual(exc.exception.code,code)

    def test_scope_baseline_is_attached_to_same_work_only(self):
        info=self.http.call("resume_work",self.w)
        self.assertEqual(info["development"]["remaining"],12)
        self.assertEqual(info["development"]["tests"]["total"],14)
        data=self.s.state(self.w)
        self.assertEqual(data["jobs"][0]["call_id"],data["calls"][0]["id"])
        self.assertLessEqual(self.values()["expires"]-now(),30*60000)
        self.fails("ACCESS",self.http.call,"resume_work",self.a)
        self.fails("ACCESS",Engine(self.s,"stdio").call,"resume_work",self.w)
        self.fails("ACTIVE",loop.example,self.s)
        self.fails("STALE",self.propose,cp=self.ca)
        self.assertEqual(self.values()["auto_left"],12)

    def test_changed_example_refused(self):
        self.s.access(self.w,"local")
        with patch.object(loop,"EXAMPLE_HASH","unexpected"):
            self.fails("CHANGED",loop.example,self.s)
        self.assertEqual(self.values()["access"],"local")

    def test_local_baseline_tracks_start_and_failure_without_changing_grant(self):
        def timed_out(store,files):
            state=store.state(self.w)
            self.assertEqual(state["calls"][-1]["op"],"wasi_check")
            self.assertEqual(state["calls"][-1]["state"],"running")
            raise Fault("TIMEOUT","隔离单测到期")
        self.run_tests.side_effect=timed_out
        self.fails("TIMEOUT",loop.baseline,self.s,self.w,self.cp)
        state=self.s.state(self.w)
        self.assertEqual(state["calls"][-1]["state"],"failed")
        self.assertEqual(state["calls"][-1]["outcome"],"隔离单测到期")
        self.assertEqual(len(state["jobs"]),1)
        self.assertEqual(state["jobs"][0]["created"],state["calls"][0]["start"])
        self.assertEqual(self.values()["epoch"],1)

    def test_preconditions_cannot_be_skipped(self):
        with self.s.db() as c:
            project=work(c,self.w)["project"]
        fresh=self.s.new_work(project,"untested")
        ck=self.ref(fresh)
        self.fails("BASELINE",self.s.access,fresh,"http","loop",30,checkpoint=ck,expected_epoch=0)
        self.fails("STALE",loop.grant,self.s,fresh,self.cp,0,"http",30)
        self.fails("SCOPE",loop.grant,self.s,fresh,ck,0,"http",60)
        self.fails("STALE",loop.grant,self.s,fresh,ck,2,"http",30)
        self.run_tests.side_effect=Fault("WASI","fixture")
        self.fails("WASI",loop.grant,self.s,fresh,ck,0,"http",30)
        with self.s.db() as c:
            self.assertEqual(work(c,fresh)["access"],"local")
        self.assertEqual(self.run_tests.call_count,2)

    def test_only_patch_and_read_tools(self):
        for op in ("request_test","save_report","pair_receipt","save_checkpoint","run_check"):
            self.fails("LOOP_SCOPE",self.http.call,op,self.w,checkpoint_ref=self.cp,request_key="unused-id")
        self.assertEqual(self.values()["auto_left"],12)

    def test_replay_and_conflict_do_not_consume_attempts(self):
        first=self.propose()
        self.assertEqual(first["tests"]["state"],"failed")
        self.assertEqual(first["state"],"applied")
        self.assertEqual(first["rev"],1)
        self.assertTrue(self.propose()["replayed"])
        self.fails("KEY_CONFLICT",self.propose,[{**self.edit,"new":"1e-6"}])
        self.fails("STALE",self.propose,key="new-key")
        self.assertEqual(self.values()["auto_left"],11)
        self.assertEqual(self.run_tests.call_count,2)

    def test_existing_tests_and_files_protected(self):
        with self.s.db() as c:
            src=loop.sources(c,work(c,self.w))
        for i,(name,code) in enumerate([("test_screening.py","TEST_LOCKED"),("mixtures.csv","LOOP_PATH")]):
            self.fails(code,self.propose,[self.edit,dict(path=name,old=src[name],new="pass\n")],"deny-key"+str(i))
        self.assertEqual(self.ref(self.w),self.cp)
        self.assertEqual(self.run_tests.call_count,1)
        self.assertEqual(self.s.state(self.w)["plans"],[])

    def test_new_regression_test_repairable_only_until_regrant(self):
        create=dict(path="test_fix.py",old="",new="value = 2\n")
        change=dict(path=create["path"],old="2",new="3")
        first=self.propose([create])
        other=self.propose([change],"repair-test",first["checkpoint_ref"])
        cp=other["checkpoint_ref"]
        loop.grant(self.s,self.w,cp,1,"http",15)
        self.fails("TEST_LOCKED",self.propose,[{**change,"old":"3","new":"4"}],"later-fix",cp)

    def test_syntax_error_returns_actionable_no_change(self):
        err=[{**self.edit,"new":"//+("}]
        result=self.propose(err)
        self.assertEqual(result["state"],"syntax_failed")
        self.assertEqual(result["rev"],0)
        self.assertEqual(result["remaining"],11)
        self.assertTrue(self.propose(err)["replayed"])
        self.assertEqual(self.run_tests.call_count,1)

    def test_exhaustion_deadline_and_revoke(self):
        with self.s.db(True) as c:
            c.execute("UPDATE works SET auto_left=0 WHERE id=?",(self.w,))
        self.fails("BUDGET",self.propose)
        self.assertEqual(self.http.call("resume_work",self.w)["development"]["remaining"],0)
        with self.s.db(True) as c:
            c.execute("UPDATE works SET auto_left=1,expires=? WHERE id=?",(now()-1,self.w))
        self.fails("ACCESS",self.propose)
        self.fails("ACCESS",self.http.call,"resume_work",self.w)
        self.s.access(self.w,"local")
        self.fails("ACCESS",self.propose)

    def test_revoke_during_run_invalidates_final_commit(self):
        def revoked(store,files):
            consent.revoke_all(store)
            return simulated(store,files)
        self.run_tests.side_effect=revoked
        self.fails("ACCESS",self.propose)
        self.assertEqual(self.ref(self.w),self.cp)
        self.assertEqual(len(self.s.state(self.w)["jobs"]),1)

    def test_concurrent_write_refused_and_epoch_checked(self):
        def concurrent(store,files):
            self.fails("BUSY",self.propose,key="other-key")
            store.access(self.w,"http","review")
            return simulated(store,files)
        self.run_tests.side_effect=concurrent
        self.fails("REVOKED",self.propose)
        self.assertEqual(self.ref(self.w),self.cp)
        self.assertEqual(self.values()["mode"],"review")

    def test_runner_failure_does_not_apply_or_retry(self):
        self.run_tests.side_effect=Fault("TIMEOUT","fixture")
        self.fails("TIMEOUT",self.propose)
        self.fails("UNCERTAIN",self.propose)
        self.assertEqual(self.ref(self.w),self.cp)
        self.assertEqual(self.values()["auto_left"],11)
        self.assertEqual(self.s.state(self.w)["plans"],[])

    def test_empty_or_untrusted_result_is_not_success(self):
        base=dict(runtime="3.15.3",platform="wasi",failed=0,errors=0,skipped=0,unexpected=0,
                  expected_failures=0,total=0,log="")
        self.assertEqual(loop.parse_result(js(base).encode())["state"],"failed")
        self.fails("TEST_OUTPUT",loop.parse_result,js(dict(base,total=-1)).encode())
        self.fails("SENSITIVE",loop.parse_result,js(dict(base,log="password = dummy_value")).encode())
        self.assertEqual(loop.parse_result(js(dict(base,total=1,skipped=1)).encode())["state"],"failed")
