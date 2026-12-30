import concurrent.futures as cf
from collections import Counter
import io
import json
import os
import sqlite3
import tarfile
import threading
import time
import unittest
import zipfile
from unittest.mock import patch

from webagy import edits, jobs
from webagy.desktop import Controller
from webagy.engine import Engine, file_page
from webagy.guard import ROOT, Fault, Snapshot, relative, safe_text, scan, source_root
from webagy.store import Store, all_rows, file_at, one, paths, work
from .support import Fixture


def proposal(e, wid, cp, old="/ 10000", new="/ 100000", path="units.py", key="edit-1234", reason="修改副本"):
    return e.call("propose_patch",wid,checkpoint_ref=cp,request_key=key,reason=reason,
                  edits=[{"path":path,"old":old,"new":new}])


class TestGuards(Fixture,unittest.TestCase):
    def test_reject_invalid_paths(self):
        for name in ("../secret.txt","a/../b.py","file.py:stream","C:/source/a.py","/tmp/test.txt",
                     r"\\server\folder\a.py",r"x\y.py",".env","ok/.ssh/password.txt","x/NUL.txt","x/CON.log",
                     "secrets.csv","token.json","private-key.txt","build/a.py","x/credential.json",
                     "trailing. /file.md","x/\x00.js","a//ok.py","a/bin.exe","CONIN$.js","x/\u202egpj.py"):
            with self.subTest(name=name), self.assertRaises(Fault):
                relative(name)

    def test_unicode_source(self):
        self.assertEqual(relative("甲烷/分离·1.py"),"甲烷/分离·1.py")

    def test_consumer_directory_denied(self):
        from pathlib import Path
        for loc in (Path.home(),ROOT,ROOT.parent,self.home,Path(ROOT.anchor)):
            with self.subTest(loc=loc), self.assertRaises(Fault):
                source_root(loc)

    def test_privacy_scan(self):
        root = self.home/"fixtures"
        root.mkdir()
        for n,t in {"ok.py":"print(1)",".env":"local","notes.txt":"api_key = 'mock_example_012345'",
                    "archive.bin":"binary","weird.md":"\0blob","credentials.json":"{}",
                    "ssh.txt":"-----BEGIN "+"PRIVATE KEY-----","bearer.log":"Bearer "+"v"*32}.items():
            (root/n).write_text(t,encoding="utf-8")
        (root/".git").mkdir()
        (root/".git"/"visible.txt").write_text("internal")
        snap=scan(root,allow_test_root=True)
        self.assertEqual(snap.files,{"ok.py":"print(1)"})
        self.assertGreaterEqual(snap.excluded["SENSITIVE"],3)

    def test_hard_link(self):
        root = self.home/"fixtures"
        root.mkdir()
        (root/"plain.txt").write_text("data")
        (root/"linked.txt").write_text("other")
        os.link(root/"linked.txt",self.home/"outside.txt")
        self.assertEqual(list(scan(root,allow_test_root=True).files),["plain.txt"])

    def test_size_limit(self):
        with self.assertRaises(Fault):
            safe_text("大"*300000)

    def test_pagination_single_long_line(self):
        text="b"*14201+"\nline\n"+"c"*1000
        args = [1,2,0]; got=""
        for _ in range(10):
            a=file_page(text,*args)
            got+=a["text"]
            if a["next_line"] is None:
                break
            args=[a["next_line"],2,a["next_column"]]
        self.assertEqual(got,text)

    def test_preview_selection(self):
        ctrl=Controller(self.s)
        p=ctrl.handle("preview",{"folder":str(ROOT/"examples"/"MOF 吸附")})
        self.assertIn("10000",ctrl.handle("preview_text",{"token":p["token"],"path":"units.py"})["text"])
        project=ctrl.handle("import",{"token":p["token"],"title":"测试快照","selected":["units.py"]})
        w=self.s.new_work(project,"new")
        self.assertEqual(self.s.state(w)["files"],["units.py"])
        with self.assertRaises(Fault):
            ctrl.handle("import",{"token":p["token"],"title":"x","selected":["units.py"]})


class TestSessions(Fixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.local=Engine(self.s)
        self.http=Engine(self.s,"http")

    def test_default_deny_and_unassigned(self):
        for ref in (self.a,"","missing"):
            with self.assertRaisesRegex(Fault,"工作引用或授权"):
                self.http.call("resume_work",ref)
        self.assertEqual(len(self.s.state(self.a)["inbox"]),3)
        self.assertFalse(self.s.state(self.a)["calls"])

    def test_large_snapshot_and_last_module(self):
        files={f"src/module{n//60:03}/item{n:04}.py":
               f"def item_{n:04}(x):\n    return x * {n}\n"+"# numerical model\n"*40 for n in range(2400)}
        p=self.s.publish_snapshot(Snapshot("Scale",files,Counter(),sum(len(x) for x in files.values())))
        a=self.s.new_work(p,"A"); b=self.s.new_work(p,"B")
        cp=self.ref(a)
        result=self.local.call("search_code",a,checkpoint_ref=cp,query="item_2399")
        self.assertEqual(result["hits"][0]["path"],"src/module039/item2399.py")
        self.assertEqual(len(self.s.state(a)["files"]),2400)
        batch=self.local.call("batch_read",a,checkpoint_ref=cp,slices=[dict(path=k) for k in list(files)[:8]])
        self.assertEqual(len(batch["slices"]),8)
        self.assertFalse(self.s.state(b)["calls"])

    def test_wrong_transport_and_read_only(self):
        self.s.access(self.a,"http","read")
        self.http.call("resume_work",self.a)
        with self.assertRaises(Fault):
            Engine(self.s,"stdio").call("resume_work",self.a)
        with self.assertRaises(Fault):
            proposal(self.http,self.a,self.ca)
        with self.assertRaises(Fault):
            self.http.call("run_check",self.a,kind="syntax",checkpoint_ref=self.ca)
        self.assertFalse(self.s.state(self.a)["plans"])

    def test_no_cross_project_or_same_project_version(self):
        self.s.access(self.a,"http","auto");self.s.access(self.b,"http","auto")
        with self.assertRaises(Fault):
            proposal(self.http,self.a,self.cb,key="wrong-version")
        self.assertEqual([c["op"] for c in self.s.state(self.a)["calls"]],["access"])
        self.assertEqual([c["op"] for c in self.s.state(self.b)["calls"]],["access"])
        self.assertEqual(len(self.s.state()["inbox"]),1)
        r=proposal(self.http,self.a,self.ca)
        self.assertEqual(r["state"],"applied")
        self.assertNotEqual(self.ref(self.a),self.ca)
        self.assertEqual(self.ref(self.b),self.cb)
        self.assertNotIn("100000",self.http.call("read_file",self.b,checkpoint_ref=self.cb,path="units.py")["text"])
        with self.assertRaises(Fault):
            self.http.call("workspace_diff",self.b,checkpoint_ref=self.cb,plan_id=r["plan_id"])

    def test_cross_day_restart(self):
        r=proposal(self.local,self.a,self.ca)
        cp=edits.decide(self.s,self.a,r["plan_id"],True)["checkpoint_ref"]
        self.local.call("save_checkpoint",self.a,checkpoint_ref=cp,summary="修复压力换算",request_key="summary-1")
        with self.s.db(True) as c:
            c.execute("UPDATE calls SET start=start-3*86400000 WHERE work=?",(self.a,))
        reboot=Store(self.home)
        d=Engine(reboot).call("resume_work",self.a)
        self.assertEqual(d["summary"],"修复压力换算")
        self.assertEqual(d["checkpoint_ref"],cp)
        calls=reboot.state(self.a)["calls"]
        self.assertEqual([c["seq"] for c in calls],[1,2,3,4])
        self.assertGreater(calls[3]["start"]-calls[0]["start"],2*86400000)

    def test_stale_cannot_auto_refresh(self):
        self.s.access(self.a,"http","auto")
        proposal(self.http,self.a,self.ca)
        with self.assertRaisesRegex(Fault,"检查点"):
            self.http.call("read_file",self.a,checkpoint_ref=self.ca,path="units.py")

    def test_idempotency_applied(self):
        self.s.access(self.a,"http","auto")
        r=proposal(self.http,self.a,self.ca)
        retry=proposal(self.http,self.a,self.ca)
        self.assertTrue(retry["replayed"])
        self.assertEqual(r["checkpoint_ref"],retry["checkpoint_ref"])
        with self.assertRaisesRegex(Fault,"编号"):
            proposal(self.http,self.a,self.ca,new="/ 999")
        self.assertEqual(len(self.s.state(self.a)["versions"]),2)

    def test_revocation_invalidates_plan(self):
        self.s.access(self.a,"http","review")
        p=proposal(self.http,self.a,self.ca)
        self.s.access(self.a,"local")
        with self.assertRaises(Fault):
            edits.decide(self.s,self.a,p["plan_id"],True)
        self.assertEqual(self.ref(self.a),self.ca)
        self.assertEqual(self.s.state(self.a)["plans"][0]["state"],"expired")

    def test_expired_access(self):
        self.s.access(self.a,"http","auto")
        with self.s.db(True) as c:
            c.execute("UPDATE works SET expires=0 WHERE id=?",(self.a,))
        with self.assertRaises(Fault):
            self.http.call("resume_work",self.a)

    def test_grant_exhaustion_returns_to_review(self):
        self.s.access(self.a,"http","auto")
        with self.s.db(True) as c:
            c.execute("UPDATE works SET auto_left=1 WHERE id=?",(self.a,))
        r=proposal(self.http,self.a,self.ca)
        r2=proposal(self.http,self.a,r["checkpoint_ref"],old="def ",new="async def ",key="second")
        self.assertEqual(r2["state"],"pending")
        self.assertEqual(self.ref(self.a),r["checkpoint_ref"])

    def test_bad_syntax_holds_even_when_auto(self):
        self.s.access(self.a,"http","auto")
        r=proposal(self.http,self.a,self.ca,old="def ",new="def ( ")
        self.assertTrue(r["requires_syntax_review"])
        self.assertEqual(r["syntax"]["passed"],0)
        self.assertEqual(self.ref(self.a),self.ca)
        self.assertIn("units.py",self.s.state(self.a)["plans"][0]["diagnostics"])
        self.assertEqual(self.http.call("resume_work",self.a)["auto_left"],12)

    def test_batch_order_budget_and_access(self):
        r=self.local.call("batch_read",self.a,checkpoint_ref=self.ca,
            slices=[{"path":"units.py","start_line":4,"lines":1},{"path":"test_units.py"}])
        self.assertEqual([p["path"] for p in r["slices"]],["units.py","test_units.py"])
        self.assertIn("def pa_to_bar",r["slices"][0]["text"])
        with self.assertRaises(Fault):
            self.local.call("batch_read",self.a,checkpoint_ref=self.ca,slices=[{"path":"units.py"},{"path":"../b.py"}])

    def test_branch_revert_and_tombstone(self):
        r=proposal(self.local,self.a,self.ca,"","value = 2","new_file.py")
        cp=edits.decide(self.s,self.a,r["plan_id"],True)["checkpoint_ref"]
        b=self.s.new_work(self.pid,"C",cp)
        edits.restore(self.s,self.a,cp,self.ca)
        self.assertNotIn("new_file.py",self.s.state(self.a)["files"])
        self.assertIn("new_file.py",self.s.state(b)["files"])
        self.assertFalse(self.s.state(self.a)["plans"][0]["state"]=="pending")
        with self.assertRaises(Fault):
            edits.restore(self.s,b,self.ref(b),self.ca)
        self.assertEqual(self.local.call("workspace_diff",self.a,checkpoint_ref=self.ref(self.a))["text"],"")

    def test_precise_edits(self):
        for i,(old,new,path) in enumerate([(" ",".", "units.py"),("","x","UNITS.PY"),
                ("","x","../target.py"),("","x","units.py/sub.py"),("","x","sub/.git/test.py"),
                ("","Bearer "+"x"*20,"new.py"),("missing","ok","units.py")]):
            with self.subTest(path=path), self.assertRaises(Fault):
                proposal(self.local,self.a,self.ca,old,new,path,key=f"patch-{i}")
        self.assertEqual(self.s.state(self.a)["plans"],[])

    def test_two_plans_one_revision(self):
        p1=proposal(self.local,self.a,self.ca)
        p2=proposal(self.local,self.a,self.ca,key="change-B",new="/ 1e5")
        edits.decide(self.s,self.a,p2["plan_id"],True)
        with self.assertRaises(Fault):
            edits.decide(self.s,self.a,p1["plan_id"],True)

    def test_multi_edit_atomic(self):
        self.s.access(self.a,"http","auto")
        with self.assertRaises(Fault):
            self.http.call("propose_patch",self.a,checkpoint_ref=self.ca,request_key="multiple",
                           reason="两项修改",edits=[{"path":"units.py","old":"10000","new":"100000"},
                           {"path":"absent.py","old":"not there","new":"pass"}])
        self.assertEqual(self.ref(self.a),self.ca)

    def test_calls_order_when_completion_reversed(self):
        import webagy.engine as engine_module
        entered,release=threading.Event(),threading.Event()
        original=engine_module.read_op
        def delay(c,w,op,a):
            if op=="read_file":
                entered.set();release.wait(5)
            return original(c,w,op,a)
        with patch.object(engine_module,"read_op",delay), cf.ThreadPoolExecutor(2) as pool:
            slow=pool.submit(self.local.call,"read_file",self.a,checkpoint_ref=self.ca,path="units.py")
            self.assertTrue(entered.wait(5))
            self.local.call("resume_work",self.a)
            self.assertEqual(self.s.state(self.a)["calls"][0]["state"],"running")
            release.set();slow.result()
        calls=self.s.state(self.a)["calls"]
        self.assertEqual([r["seq"] for r in calls],[1,2])
        self.assertGreaterEqual(calls[0]["finish"],calls[1]["finish"])

    def test_inflight_revoke_suppresses_response(self):
        import webagy.engine as em
        self.s.access(self.a,"http","read")
        original=em.read_op
        def revoke(c,w,op,a):
            self.s.access(self.a,"local")
            return original(c,w,op,a)
        with patch.object(em,"read_op",revoke), self.assertRaises(Fault):
            self.http.call("read_file",self.a,checkpoint_ref=self.ca,path="units.py")

    def test_concurrent_calls_two_works(self):
        with cf.ThreadPoolExecutor(8) as pool:
            jobs=[pool.submit(self.local.call,"resume_work",w) for w in [self.a,self.b]*15]
            for task in jobs:
                self.assertIn(task.result()["work_ref"],(self.a,self.b))
        for w in (self.a,self.b):
            self.assertEqual([r["seq"] for r in self.s.state(w)["calls"]],list(range(1,16)))

    def test_no_report_or_job_leak(self):
        report=self.local.call("save_report",self.a,checkpoint_ref=self.ca,request_key="result1",title="report",body="test")
        check=self.local.call("run_check",self.a,checkpoint_ref=self.ca,kind="pressure",path="units.py")
        with self.assertRaises(Fault):
            self.local.call("read_artifact",self.b,checkpoint_ref=self.cb,artifact_id=report["artifact_id"])
        with self.assertRaises(Fault):
            self.local.call("job_status",self.b,checkpoint_ref=self.cb,job_id=check["job_id"])
        self.assertEqual(check["passed"],1)

    def test_export_does_not_touch_baseline(self):
        c=Controller(self.s)
        source=ROOT/"examples"/"MOF 吸附"/"units.py"
        before=source.read_bytes()
        p=proposal(self.local,self.a,self.ca)
        cp=edits.decide(self.s,self.a,p["plan_id"],True)["checkpoint_ref"]
        r=c.handle("export",{"kind":"copy","work":self.a,"checkpoint":cp})
        with zipfile.ZipFile(self.home/"exports"/r["name"]) as z:
            self.assertIn("100000",z.read("units.py").decode())
        d=c.handle("export",{"kind":"diff","work":self.a,"checkpoint":cp})
        patchtext=(self.home/"exports"/d["name"]).read_text(encoding="utf-8")
        self.assertIn("+    return pressure_pa / 100000",patchtext)
        self.assertEqual(before,source.read_bytes())

    def test_delete_local_only(self):
        with self.assertRaises(Fault):
            self.s.delete_project(self.pid,"different")
        self.s.delete_project(self.pid,"MOF 吸附")
        self.assertFalse(self.s.state()["projects"])
        self.assertFalse(self.s.state()["works"])
        with self.s.db() as c:
            self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchall())

    def test_container_disabled(self):
        j=self.local.call("request_test",self.a,checkpoint_ref=self.ca,kind="python_unittest",request_key="job-123")
        with self.assertRaises(Fault):
            jobs.decide_job(self.s,self.a,j["job_id"],True)
        self.assertEqual(jobs.decide_job(self.s,self.a,j["job_id"],False),"rejected")
        cmd = jobs.command("sha256:"+"0"*64,"webagy-"+"f"*16)
        self.assertIn("--network=none",cmd)
        self.assertIn("--pull=never",cmd)
        self.assertIn("--read-only",cmd)
        self.assertNotIn("-v",cmd)
        with self.s.db() as c:
            data = jobs.archive(c,work(c,self.a))
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            self.assertTrue(all(t.isfile() and t.name.startswith("src/") for t in archive))
