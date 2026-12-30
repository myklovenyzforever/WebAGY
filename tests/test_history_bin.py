"""Only temporary stores, synthetic Chrome messages and mock disk roots."""
import unittest
from . import test_computer as files
from . import test_disk_history as history
from .support import Fixture
from .test_turn_trace import A,B,ROWS,PROFILE,message,view
from webagy import native,computer,chat_mirror,history_bin as binstore,turn_trace,workspace
from webagy.desktop import Controller
from webagy.guard import Fault
from webagy.disk_history import Index
from webagy.store import Store,now

def erase(ctrl,key):
    target=key if isinstance(key,dict) else {"group":key}
    preview=ctrl.handle("history-preview",target)
    item=ctrl.handle("history-remove",dict(**target,check=preview["check"],confirm=True))
    row=next(x for x in ctrl.handle("history-bin",{}) if x["id"]==item)
    return dict(id=item,at=row["at"],confirm=True)

class Archive(Fixture,unittest.TestCase):
    add=history.History.add
    def setUp(self):
        super().setUp()
        self.f=computer.FileStore(self.s)
        self.ctrl=Controller(self.s)
        self.idx=self.ctrl.disk_history
        self.t=now()
        self.ka="c"+A[:32]
        self.kb="c"+B[:32]

    def sync(self,*args,**kw):
        return native.handle(self.s,message(*args,**kw))

    def seed(self):
        a=self.add(path="R:/work",op="run_pytest",log="synthetic pytest")
        b=self.add()
        self.add()
        self.sync(1,A,[a],[[0]])
        self.sync(2,B,[b],[[0]])
        return a,b

    def test_remove_restore_same_folder_separate_chats_and_stats(self):
        a,b=self.seed()
        info=self.idx.view({"group":self.ka})["page"]
        r=info["rows"][0]
        log={"seq":r["seq"],"at":r["at"]}
        self.assertTrue(self.idx.log(log))
        ref=erase(self.ctrl,self.ka)
        self.assertEqual(len(self.idx.view({})["mirror"]["chats"]),1)
        self.assertEqual(len(self.idx.rows),2)
        self.assertEqual(self.idx.view({})["unlinked"],1)
        self.assertEqual(self.idx.view({})["retired"],1)
        self.assertEqual(len(computer.status(self.f)["records"]),2)
        self.assertEqual(sum(x["calls"] for x in workspace.usage(self.s,"")["direct"]),2)
        with self.assertRaises(Fault):self.idx.log(log)
        self.sync(3,A,[a],[[0]])
        self.assertEqual(view(self.s,B)["count"],1)
        self.assertEqual(Index(Store(self.home)).view({})["total"],2)
        self.assertEqual(len(self.idx.view({})["mirror"]["chats"]),1)
        self.ctrl.handle("history-restore",ref)
        self.assertEqual(view(self.s,A)["count"],1)
        self.assertEqual(view(self.s,B)["count"],1)
        self.assertEqual(self.idx.view({})["retired"],0)
        self.assertEqual(self.idx.view({})["total"],3)
        self.assertTrue(self.idx.log(log))
        self.sync(4,A,[a],[[0]])
        self.assertFalse(view(self.s,A)["chat"]["restored"])

    def test_complete_removal_only_partial_or_reappearing_sidebar_preserves_rows(self):
        a,b=self.seed()
        self.sync(3,B,[b],[[0]],items=ROWS[1:],partial=True)
        self.assertEqual(self.idx.view({})["total"],3)
        self.assertEqual(self.idx.view({})["retired"],0)
        self.sync(4,B,[b],[[0]],items=ROWS[1:])
        self.assertEqual(self.idx.view({})["total"],2)
        self.assertEqual(self.idx.view({})["unlinked"],1)
        row=binstore.listing(self.s)[0]
        self.assertEqual((row["count"],row["manual"]),(1,False))
        self.sync(5,B,[b],[[0]])
        self.assertEqual(view(self.s,A)["chat"]["turns"],1)
        self.assertEqual(self.idx.view({})["retired"],0)
        self.assertEqual(self.idx.view({})["total"],3)
        self.sync(6,"",[],[],items=[])
        self.assertEqual(self.idx.view({})["total"],1)
        self.assertEqual(len(binstore.listing(self.s)),2)

    def test_single_missing_chat_cross_reference_quarantined_before_delete(self):
        a=self.add()
        self.sync(1,A,[a],[[0]])
        self.sync(2,B,[a],[[0]],items=ROWS[1:])
        self.assertEqual(binstore.listing(self.s)[0]["count"],0)
        self.assertEqual(self.idx.view({})["mirror"]["conflicts"],1)
        self.assertEqual(self.idx.view({})["unlinked"],1)
        self.assertEqual(view(self.s,B)["count"],0)

    def test_scoped_turn_and_single_removal_restore_without_crossing_chats(self):
        a,b=self.seed()
        x,y=self.add(),self.add()
        self.sync(3,A,[a,x,y],[[0,1],[2]])
        first=view(self.s,A)["rows"][0]
        target=dict(group=self.ka,kind="turn",seq=first["seq"],at=first["at"])
        for change in ({"group":self.kb},{"group":"all"},{"group":"unlinked"},{"at":first["at"]-1},{"kind":"segment"}):
            with self.assertRaises(Fault):erase(self.ctrl,target|change)
        group=erase(self.ctrl,target)
        self.assertEqual(binstore.listing(self.s)[0]["count"],2)
        self.assertEqual(view(self.s,A)["count"],1)
        self.assertEqual(view(self.s,B)["count"],1)
        self.assertEqual(self.idx.view({})["total"],3)
        self.ctrl.handle("history-restore",group)
        single=erase(self.ctrl,target|{"kind":"call"})
        self.assertEqual(view(self.s,A)["count"],2)
        self.assertEqual(view(self.s,A)["chat"]["turns"],2)
        self.ctrl.handle("history-restore",single)
        self.assertEqual([r["round"] for r in view(self.s,A)["rows"]],[1,1,2])

    def test_unlinked_selection_cannot_delete_a_later_linked_record(self):
        a,b=self.seed()
        row=self.idx.view({"group":"unlinked"})["page"]["rows"][0]
        target=dict(group="unlinked",kind="call",seq=row["seq"],at=row["at"])
        p=self.ctrl.handle("history-preview",target)
        with self.s.db() as c:oid=c.execute("SELECT id FROM disk_ops WHERE rowid=?",(row["seq"],)).fetchone()[0]
        self.sync(3,A,[a,oid],[[0],[1]])
        with self.assertRaises(Fault):self.ctrl.handle("history-remove",target|dict(check=p["check"],confirm=True))
        self.assertEqual(self.idx.view({})["total"],3)
        self.assertEqual(self.idx.view({})["retired"],0)

    def test_busy_or_unconfirmed_and_changed_preview_never_deletes(self):
        a,b=self.seed()
        hint=self.ctrl.handle("history-preview",dict(group=self.ka))
        c=self.add()
        self.sync(3,A,[a,c],[[0],[1]])
        with self.assertRaises(Fault):self.ctrl.handle("history-remove",dict(group=self.ka,check=hint["check"],confirm=True))
        for state in ("running","pending","uncertain"):
            with self.s.db(True) as db:db.execute("UPDATE disk_ops SET state=? WHERE id=?",(state,c))
            with self.assertRaises(Fault):erase(Controller(self.s),self.ka)
        self.sync(4,B,[b],[[0]],items=ROWS[1:])
        self.assertEqual(self.idx.view({})["total"],3)
        self.assertEqual(binstore.listing(self.s)[0]["count"],1)
        self.assertEqual(self.idx.view({"group":"all"})["page"]["problems"],1)

    def test_folder_removal_restore_and_purge_never_deletes_titles(self):
        a,b=self.seed()
        key=self.idx.view({})["groups"][0]["key"]
        ref=erase(self.ctrl,key)
        self.assertEqual(self.idx.view({})["total"],0)
        self.assertEqual(self.idx.view({})["retired"],1)
        self.assertEqual([v["count"] for v in self.idx.view({})["mirror"]["chats"]],[0,0])
        self.assertEqual(native.handle(self.s,dict(type="mirror-status",profile=PROFILE))["calls"],0)
        self.ctrl.handle("history-restore",ref)
        self.assertEqual(self.idx.view({})["total"],3)
        ref=erase(self.ctrl,key)
        with self.assertRaises(Fault):self.ctrl.handle("history-purge",ref|{"at":ref["at"]+1})
        with self.assertRaises(Fault):self.ctrl.handle("history-purge",ref|{"confirm":1})
        self.ctrl.handle("history-purge",ref)
        self.sync(3,A,[a],[[0]])
        self.assertEqual(self.idx.view({})["retired"],0)
        self.assertEqual(view(self.s,A)["count"],0)
        self.assertEqual(self.idx.view({})["total"],0)
        self.assertFalse(self.idx.rows)
        with self.s.db() as db:
            self.assertTrue(all(computer.unprotect(r[0])==dict(names=[]) for r in db.execute("SELECT entry FROM disk_ops")))
        with self.assertRaises(Fault):self.ctrl.handle("history-restore",ref)

    def test_native_no_admin_or_broad_deletion(self):
        self.seed()
        for k in ("all","unlinked",self.ka+"x","",None):
            with self.assertRaises(Fault):self.ctrl.handle("history-preview",{"group":k})
        for method in ("history-preview","history-bin","history-remove","history-restore","history-purge"):
            with self.assertRaises(Fault):native.handle(self.s,{"type":method})
        with self.assertRaises(Fault):self.ctrl.handle("history-remove",{"group":self.ka,"check":"","confirm":False})
        self.assertEqual(self.idx.view({})["total"],3)

    def test_standalone_receipts_are_restored_and_purged_after_reopen(self):
        rec=turn_trace.record(self.s,"family","get_development_result",now(),"",{},"ok")["webagy_receipt"]
        self.sync(1,A,[rec],[[0]])
        self.assertEqual(self.idx.view({})["total"],1)
        ref=erase(self.ctrl,self.ka)
        self.assertEqual(self.idx.view({})["total"],0)
        self.assertFalse(self.idx.rows)
        self.ctrl.handle("history-restore",ref)
        self.assertEqual(self.idx.view({})["total"],1)
        ref=erase(self.ctrl,self.ka)
        self.ctrl.handle("history-purge",ref)
        self.assertEqual(Index(Store(self.home)).view({})["total"],0)
        with self.s.db() as db:self.assertFalse(turn_trace.lookup(db,[rec]))
        self.sync(2,A,[rec],[[0]])
        self.assertEqual(len(self.idx.view({})["mirror"]["chats"]),1)
        chat_mirror.clear(self.s)
        self.sync(3,A,[rec],[[0]])
        self.assertEqual(view(self.s,A)["count"],0)

    def test_empty_and_local_restore_remain_distinct_from_chrome(self):
        self.sync(1,A,[],[])
        self.sync(2,B,[],[],items=ROWS[1:])
        row=binstore.listing(self.s)[0]
        self.ctrl.handle("history-restore",dict(id=row["id"],at=row["at"],confirm=True))
        self.sync(3,B,[],[],items=ROWS[1:])
        self.assertTrue(view(self.s,A)["chat"]["restored"])
        self.assertEqual(native.handle(self.s,dict(type="mirror-status",profile=PROFILE))["count"],1)
        self.assertEqual(self.idx.view({})["retired"],0)

class Backups(Fixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        import json
        (self.home/"owner.json").write_text(json.dumps({"origin":files.ORIGIN,"redirect_uri":"google-dcr"}))
        self.desk=computer.Desk(self.s)
        self.f=self.desk.files
        self.root=self.f.fixture/"R"
        self.family="fixture"
        self.i=0
        self.gate()
    gate=files.Files.gate
    run_op=files.Files.run_op

    def test_purging_does_not_allow_replay_or_prevent_original_file_undo(self):
        ctrl=Controller(self.s)
        first=self.root/"preserve.txt"
        first.write_text("first")
        version=self.run_op("file_info",path="R:/preserve.txt")["version"]
        args=dict(request_key="change-one",path="R:/preserve.txt",text="second",version=version)
        op=self.run_op("write_file",**args)["operation_id"]
        native.handle(self.s,message(1,A,[op],[[0]]))
        ref=erase(ctrl,"c"+A[:32])
        ctrl.handle("history-purge",ref)
        self.assertEqual(first.read_text(),"second")
        self.assertTrue(computer.status(self.f,recoverable=True)["records"][0]["canUndo"])
        with self.assertRaises(Fault):self.run_op("write_file",**args)
        computer.undo(self.f,op)
        self.assertEqual(first.read_text(),"first")
