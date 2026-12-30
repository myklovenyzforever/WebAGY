"""Desktop-only destructive controls are exercised in disposable SQLite stores."""
import unittest
from . import test_history_bin as testbin
from .support import Fixture
from .test_turn_trace import A,B,ROWS,view
from webagy import history_bin,chat_mirror
from webagy.guard import Fault
from webagy.disk_history import PAGE

class LocalHistory(Fixture,unittest.TestCase):
    add=testbin.Archive.add
    sync=testbin.Archive.sync
    seed=testbin.Archive.seed

    def setUp(self):
        super().setUp()
        from webagy.computer import FileStore
        from webagy.desktop import Controller
        from webagy.store import now
        self.f=FileStore(self.s)
        self.ctrl=Controller(self.s)
        self.rpc=self.ctrl.handle
        self.idx=self.ctrl.disk_history
        self.t=now()
        self.ka,self.kb=["c"+route[:32] for route in (A,B)]

    def purge(self,**target):
        preview=self.rpc("history-preview",target)
        return self.rpc("history-permanent",dict(**target,confirm=True,check=preview["check"]))

    def empty(self,check):
        return self.rpc("history-empty",{"confirm":True,"check":check})

    def test_empty_entire_bin_rechecks_membership_and_ack(self):
        self.seed()
        testbin.erase(self.ctrl,self.ka)
        first=self.rpc("history-overview",{})
        self.assertEqual(len(first["rows"]),1)
        testbin.erase(self.ctrl,self.kb)
        with self.assertRaises(Fault):self.empty(first["check"])
        check=self.rpc("history-overview",{})["check"]
        with self.assertRaises(Fault):self.rpc("history-empty",{"check":check,"confirm":1})
        self.assertEqual(len(history_bin.listing(self.s)),2)
        self.assertTrue(self.empty(check))
        self.assertEqual(history_bin.listing(self.s),[])
        self.assertEqual(self.idx.view({})["total"],1)
        with self.assertRaises(Fault):self.empty(check)
        with self.assertRaises(Fault):self.rpc("history-restore",dict(id=first["rows"][0]["id"],at=first["rows"][0]["at"],confirm=True))

    def test_interrupted_operation_rolls_back_entire_purge(self):
        a,b=self.seed()
        testbin.erase(self.ctrl,self.ka)
        testbin.erase(self.ctrl,self.kb)
        check=self.rpc("history-overview",{})["check"]
        with self.s.db(True) as c:c.execute("UPDATE disk_ops SET state='uncertain' WHERE id=?",(b,))
        with self.assertRaises(Fault):self.empty(check)
        self.assertEqual(len(history_bin.listing(self.s)),2)
        with self.s.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM disk_ops WHERE op='removed'").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM hidden_history WHERE bin!=''").fetchone()[0],2)

    def test_prompt_is_bound_to_confirmed_round_searchable_and_removable(self):
        a,b,c=[self.add(offset=n) for n in range(3)]
        question="只运行样本校验，不要重写文件"
        self.sync(1,A,[a,b,c],[[0,1],[2]],questions=[question,"第二轮"])
        page=view(self.s,A)
        self.assertEqual(page["questions"],{1:question,2:"第二轮"})
        self.assertEqual(self.idx.view(dict(group=self.ka,query="样本校验"))["page"]["matches"],2)
        self.assertNotIn(question,str(self.idx.view({"group":"all"})))
        with self.s.db() as db:
            self.assertFalse(any(question.encode() in row[0] for row in db.execute("SELECT body FROM turn_questions")))
        first=page["rows"][0]
        self.assertTrue(self.purge(group=self.ka,kind="turn",seq=first["seq"],at=first["at"]))
        self.assertEqual(view(self.s,A)["questions"],{1:"第二轮"})
        self.assertEqual(history_bin.listing(self.s),[])
        self.assertTrue(self.purge(group=self.ka))
        with self.s.db() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM turn_questions").fetchone()[0],0)
        self.sync(2,A,[a,b,c],[[0,1],[2]],questions=[question,"第二轮"])
        self.assertEqual(self.idx.view({})["total"],0)

    def test_question_conflicts_same_project_same_title_and_no_secret_copy(self):
        a,b,c,d=[self.add(offset=n) for n in range(4)]
        self.sync(1,A,[a,b,c,d],[[0],[1],[2],[3]],questions=["甲轮","wa_"+"3"*20,"地址?token=dummy","保留的轮次"])
        self.assertEqual(view(self.s,A)["questions"],{1:"甲轮",4:"保留的轮次"})
        self.sync(2,B,[a],[[0]],questions=["乙轮"])
        self.assertEqual(view(self.s,B)["questions"],{})
        self.assertEqual(view(self.s,A)["questions"],{3:"保留的轮次"})
        with self.assertRaises(Fault):self.rpc("forget-questions",{"confirmed":False})
        self.assertTrue(self.rpc("forget-questions",{"confirmed":True}))
        self.assertFalse(view(self.s,A)["questions"])
        for q in (["x","y"],["X"*1601],[{}],[123],None):
            with self.assertRaises(Fault):self.sync(3,A,[a],[[0]],questions=q)

    def test_manual_filing_undo_and_real_receipt_precedence(self):
        a,b=self.seed()
        row=self.idx.view(dict(group="unlinked"))["page"]["rows"][0]
        refs=[[row["seq"],row["at"]]]
        def link():
            targets=self.rpc("history-targets",dict(refs=refs))
            pick=next(r for r in targets["choices"] if r["key"]==self.ka)
            self.assertTrue(self.rpc("history-file",dict(refs=refs,confirm=True,target=pick["seq"],check=targets["check"])))
            self.assertEqual(view(self.s,A)["local"],1)
            self.assertEqual(view(self.s,B)["local"],0)
        link()
        for bad in ([],self.kb):
            with self.assertRaises(Fault):self.rpc("history-unfile",dict(refs=refs,confirm=True,key=bad))
        self.assertTrue(self.rpc("history-unfile",dict(refs=refs,confirm=True,key=self.ka)))
        self.assertEqual(self.idx.view({})["unlinked"],1)
        link()
        with self.s.db() as db:third=db.execute("SELECT id FROM disk_ops WHERE rowid=?",(row["seq"],)).fetchone()[0]
        self.sync(3,B,[b,third],[[0,1]])
        self.assertEqual((view(self.s,A)["count"],view(self.s,B)["count"]),(1,2))
        self.assertEqual(view(self.s,B)["local"],0)
        self.sync(4,A,[third],[[0]])
        self.assertEqual(self.idx.view({})["unlinked"],1)
        with self.assertRaises(Fault):self.rpc("history-targets",dict(refs=refs))

    def test_retire_restore_cannot_show_one_local_record_in_two_conversations(self):
        self.seed()
        r=self.idx.view(dict(group="unlinked"))["page"]["rows"][0]
        refs=[[r["seq"],r["at"]]]
        def file_into(key):
            t=self.rpc("history-targets",dict(refs=refs))
            pick=next(x for x in t["choices"] if x["key"]==key)
            self.rpc("history-file",dict(refs=refs,target=pick["seq"],check=t["check"],confirm=True))
        file_into(self.ka)
        self.sync(3,B,[],[],items=ROWS[1:])
        file_into(self.kb)
        self.sync(4,B,[],[])
        self.assertLessEqual(view(self.s,A)["local"]+view(self.s,B)["local"],1)

    def test_tail_respects_direction_filters_and_rejects_bad_options(self):
        for i in range(PAGE+3):self.add(offset=i)
        self.add(op="run_pytest",offset=PAGE+5)
        for oldest in (True,False):
            base=dict(group="all",filter="read",oldest=oldest)
            first=self.idx.view(base)["page"]["rows"]
            last=self.idx.view(dict(base,tail=True))["page"]["rows"]
            self.assertEqual((len(first),len(last)),(PAGE,PAGE))
            self.assertNotEqual(first[0]["seq"],last[0]["seq"])
            self.assertEqual(last[-1]["seq"],PAGE+3 if oldest else 1)
        with self.assertRaises(Fault):self.idx.view(dict(group="all",tail=1))
