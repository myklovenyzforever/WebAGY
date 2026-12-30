import subprocess
import shutil
import unittest
from unittest.mock import patch
from webagy import compare, edits
from webagy.desktop import Controller
from webagy.engine import Engine
from webagy.store import Store,one,begin,work
from webagy.guard import Fault,ROOT,scan
from .support import Fixture
from .test_core import proposal


class TestVersions(Fixture,unittest.TestCase):
    def test_directory_conflicts_and_outside_names(self):
        e=Engine(self.s)
        p=proposal(e,self.a,self.ca)
        cp=edits.decide(self.s,self.a,p["plan_id"],True)["checkpoint_ref"]
        snap=scan(ROOT/"examples"/"MOF 吸附")
        snap.files["unapproved.py"]="print(123)"
        snap.files.pop("isotherm.csv")
        diff=compare.inspect(self.s,self.a,cp,snap)
        self.assertEqual(diff["changed"][0]["path"],"units.py")
        self.assertTrue(diff["changed"][0]["conflict"])
        self.assertTrue(diff["changed"][0]["same_as_import"])
        self.assertEqual((diff["outside"],diff["unseen"]),(1,1))
        with self.assertRaises(Fault):
            compare.submit(self.s,diff,snap,["unapproved.py"])

    def test_local_proposal_not_visible_before_approval(self):
        self.s.access(self.a,"http","read")
        snap=scan(ROOT/"examples"/"MOF 吸附")
        snap.files["units.py"]="value=12\n"
        diff=compare.inspect(self.s,self.a,self.ca,snap)
        plan=compare.submit(self.s,diff,snap,["units.py"])
        remote=Engine(self.s,"http")
        self.assertFalse(remote.call("resume_work",self.a)["pending"])
        with self.assertRaises(Fault):
            remote.call("workspace_diff",self.a,checkpoint_ref=self.ca,plan_id=plan)
        cp=edits.decide(self.s,self.a,plan,True)["checkpoint_ref"]
        self.assertIn("value=12",remote.call("workspace_diff",self.a,checkpoint_ref=cp)["text"])

    def test_uncertain_history_on_reopen(self):
        with self.s.db(True) as c:
            r=begin(c,work(c,self.a),"propose_patch","local","pending")
            c.execute("UPDATE calls SET start=0 WHERE id=?",(r,))
        reopened=Store(self.home)
        self.assertEqual(reopened.state(self.a)["calls"][0]["state"],"unknown")
        self.assertEqual(reopened.state(self.a)["versions"][0]["rev"],0)

    def test_unified_patch_valid_for_git(self):
        source=self.home/"target"
        source.mkdir()
        shutil.copyfile(ROOT/"examples"/"MOF 吸附"/"units.py",source/"units.py")
        e=Engine(self.s)
        p=proposal(e,self.a,self.ca)
        cp=edits.decide(self.s,self.a,p["plan_id"],True)["checkpoint_ref"]
        p=proposal(e,self.a,cp,"","new = 1\n","新文件 2.py",key="new-file")
        cp=edits.decide(self.s,self.a,p["plan_id"],True)["checkpoint_ref"]
        data=Controller(self.s).handle("export",{"work":self.a,"checkpoint":cp,"kind":"diff"})
        output=self.home/"exports"/data["name"]
        check=subprocess.run(["git","--no-pager","apply","--check","--no-index",str(output)],
                             capture_output=True,cwd=source,timeout=10)
        self.assertEqual(check.returncode,0,check.stderr)
        self.assertFalse((source/"新文件 2.py").exists())
