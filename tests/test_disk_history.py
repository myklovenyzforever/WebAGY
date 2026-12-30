import io
import json
import shutil
import subprocess
import unittest
from unittest.mock import patch
from webagy import chat_mirror as mirror, computer, live, native, workspace
from webagy.desktop import Controller
from webagy.disk_history import Index
from webagy.guard import DATA,ROOT,Fault
from webagy.store import Store,now,uid,set_flag
from .support import Fixture


class History(Fixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        computer.FileStore(self.s)
        self.index=Index(self.s)
        self.t=now()
        self.a1="a"*64
        self.b1="b"*64
        self.items=[[self.a1,"吸附对照"],[self.b1,"吸附对照"]]

    def add(self,path="R:/work/src/data.py",op="read_file",state="done",offset=0,**kw):
        entry=uid("entry")
        d={"names":[path] if path else [],**kw}
        with self.s.db(True) as c:
            c.execute("INSERT INTO disk_ops(id,at,op,state,entry,amount) VALUES(?,?,?,?,?,?)",
                (entry,self.t+offset,op,state,computer.protect(d),57))
        return entry

    def sidebar(self,n=1,**changes):
        return dict(dict(type="sidebar",seq=n,at=self.t,profile="d"*64,items=self.items,
                        active=self.a1,receipts=[]),**changes)

    def test_existing_rows_and_directory_boundaries(self):
        for path in ("R:/work","R:/work/sub","S:/work"):self.add(path,"inspect_project_environment")
        for path in ("R:/WORK/src/u.py","R:/work/sub/n/u.py","R:/workbook/u.py","S:/work/f.js"):self.add(path)
        view=Index(Store(self.home)).view({"group":"all"})
        self.assertEqual(view["total"],7)
        self.assertEqual({r["folder"].lower():r["count"] for r in view["groups"]},
            {"r:\\work":2,"r:\\work\\sub":2,"s:\\work":2,"r:\\workbook":1})

    def test_order_search_latest_problem_and_log(self):
        self.add("R:/work","run_pytest",exit_code=1,total=17,passed=12,log="details-only")
        self.add("R:/work","run_pytest",exit_code=0,total=17,passed=17)
        self.add("R:/work","run_npm_build",offset=1,exit_code=0,outputs={"bytes":42,"files":1})
        self.add("R:/work","apply_tested_patch","blocked",offset=-1,error="CHANGED")
        k=self.index.view({})["groups"][0]["key"]
        v=self.index.view({"group":k})["page"]
        self.assertEqual([x["seq"] for x in v["rows"]],[3,2,1,4])
        self.assertNotIn("details-only",json.dumps(v))
        self.assertEqual(v["latest"][-1]["details"]["passed"],17)
        self.assertEqual(self.index.view({"group":k,"query":"构建"})["page"]["matches"],1)
        self.assertEqual(self.index.view({"group":k,"filter":"problem","oldest":True})["page"]["rows"][0]["seq"],4)
        self.assertEqual(self.index.log({"seq":1,"at":self.t}),"details-only")
        for a in ({"seq":1,"at":1},{"seq":True,"at":self.t},{"seq":2,"at":self.t}):
            with self.assertRaises(Fault):self.index.log(a)

    def test_pending_and_running_update_without_new_row(self):
        x=self.add("R:/work","apply_tested_patch","pending")
        page=lambda:self.index.view({"group":"all"})["page"]
        self.assertEqual(page()["problems"],1)
        for state in ("running","done","undone"):
            with self.s.db(True) as c:c.execute("UPDATE disk_ops SET state=? WHERE id=?",(state,x))
            self.assertEqual(page()["rows"][0]["state"],state)
        self.assertEqual(page()["group"],None)
        self.assertEqual(self.index.view({})["groups"][0]["changes"],0)

    def test_bad_entry_and_hidden_undo(self):
        self.add(None,"undo")
        self.add(None,"read_file")
        with self.s.db(True) as c:c.execute("UPDATE disk_ops SET entry=? WHERE op='read_file'",(b'x',))
        self.assertEqual(self.index.view({"group":"all"})["page"]["problems"],1)
        direct=workspace.usage(self.s,None)["direct"]
        self.assertEqual(len(direct),1)
        self.assertEqual(direct[0]["chars"],57)
        self.assertEqual(direct[0]["op"],"read_file")

    def test_paging_incremental_and_invalid_filters(self):
        blob=computer.protect({"names":["R:/work/data.txt"]})
        with self.s.db(True) as c:
            c.executemany("INSERT INTO disk_ops(id,at,op,state,entry) VALUES(?,?,'read_file','done',?)",
                          [(uid("entry"),self.t-i,blob) for i in range(179)])
        view=self.index.view({"group":"all"})
        self.assertTrue(view["loading"])
        self.assertEqual(len(view["page"]["rows"]),100)
        view=self.index.view({"group":"all","pages":2})
        self.assertEqual(len(view["page"]["rows"]),179)
        self.assertFalse(view["loading"])
        for a in ({"group":".."},{"pages":0},{"pages":True},{"filter":"??"},{"id":"bad"},{"query":"x"*121}):
            with self.assertRaises(Fault):self.index.view(a)

    def test_exact_receipts_not_proximity_or_title(self):
        a=self.add();b=self.add();self.add()
        native.handle(self.s,self.sidebar(receipts=[a,uid("entry")]))
        native.handle(self.s,self.sidebar(2,active=self.b1,receipts=[b]))
        index=Index(Store(self.home))
        m=index.view({})["mirror"]
        self.assertEqual([c["count"] for c in m["chats"]],[1,1])
        first=index.view({"group":m["chats"][0]["key"]})["page"]
        self.assertEqual([r["seq"] for r in first["rows"]],[1])
        self.assertEqual(first["related"][0]["count"],3)
        self.assertEqual(first["related"][0]["inChat"],1)
        self.assertEqual(first["rows"][0]["directory"],"src")
        self.assertNotIn(a,json.dumps(first))
        self.assertEqual(self.s.state()["route"],"")
        self.assertFalse(self.s.state(self.a)["calls"])
        with self.s.db() as c:
            self.assertNotIn("吸附对照".encode(),c.execute("SELECT body FROM chat_mirror").fetchone()[0])

    def test_shared_receipt_excluded_and_hidden_entry_removed(self):
        a=self.add()
        native.handle(self.s,self.sidebar(receipts=[a]))
        native.handle(self.s,self.sidebar(2,active=self.b1,receipts=[a]))
        m=self.index.view({})["mirror"]
        self.assertEqual(m["conflicts"],1)
        self.assertEqual([c["count"] for c in m["chats"]],[0,0])
        native.handle(self.s,self.sidebar(3,items=[[self.a1,"改名"]]))
        m=self.index.view({})["mirror"]
        self.assertEqual([c["title"] for c in m["chats"]],["改名"])
        native.handle(self.s,self.sidebar(4,items=[],active=""))
        self.assertEqual(self.index.view({})["mirror"]["chats"],[])
        self.assertEqual(self.index.view({})["total"],1)
        native.handle(self.s,self.sidebar(5))
        self.assertEqual(self.index.view({})["mirror"]["chats"][0]["count"],0)

    def test_source_replay_invalid_and_listing_clear(self):
        self.assertEqual(native.handle(self.s,self.sidebar())["status"],"mirrored")
        self.assertEqual(native.handle(self.s,self.sidebar())["status"],"stale")
        self.assertEqual(native.handle(self.s,self.sidebar(2,profile="e"*64))["status"],"other-profile")
        for kw in [dict(items=[self.items[0]]*2),dict(receipts=["other"]),dict(active="e"*64),dict(at=1),
                   dict(text="must never be accepted"),dict(items=None),dict(items=[[self.a1,"T"*121]])]:
            with self.assertRaises(Fault):native.handle(self.s,self.sidebar(2,**kw))
        self.assertEqual(len(self.index.view({})["mirror"]["chats"]),2)
        with self.assertRaises(Fault):native.handle(self.s,{"type":"forget-sidebar","confirmed":True})
        ctrl=Controller(self.s)
        with self.assertRaises(Fault):ctrl.handle("forget-sidebar",{})
        self.assertNotIn("activity",ctrl.handle("state",{}))
        self.assertIn("mirror",ctrl.handle("state",{"activity":{}})["activity"])
        self.assertTrue(ctrl.handle("forget-sidebar",{"confirmed":True}))
        self.assertEqual(self.index.view({})["mirror"]["at"],0)

    def test_first_bound_source_and_oversize_frames(self):
        a=self.add()
        mirror.receive(self.s,self.sidebar(items=[self.items[0]],receipts=[a]),bootstrap=True)
        self.assertTrue(self.index.view({})["mirror"]["imported"])
        with self.assertRaises(Fault):mirror.receive(self.s,self.sidebar(),bootstrap=True)
        native.handle(self.s,self.sidebar(1,profile="e"*64))
        result=self.index.view({})["mirror"]
        self.assertFalse(result["imported"])
        self.assertEqual(result["chats"][0]["count"],0)  # no import promoted into a browser match
        with self.assertRaises(Fault):native.read_frame(io.BytesIO(native.encode_frame({"type":"view","a":"x"*4096})))
        with self.assertRaises(Fault):native.read_frame(io.BytesIO(native.encode_frame({"type":"sidebar","a":"x"*131072})))

    def test_native_large_sidebar_and_origin(self):
        dst=self.home/"WebAGY.Native.exe"
        shutil.copyfile(ROOT/dst.name,dst)
        (self.home/"webagy").mkdir()
        for f in (ROOT/"webagy").glob("*.py"):shutil.copyfile(f,self.home/"webagy"/f.name)
        frames=[[format(i,"064x"),"项目"+"测"*100] for i in range(120)]
        packet=native.encode_frame(self.sidebar(items=frames,active=frames[0][0]))
        self.assertGreater(len(packet),2048)
        result=subprocess.run([str(dst),native.ORIGIN,"--smoke"],input=packet,capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0)
        self.assertEqual(native.read_frame(io.BytesIO(result.stdout)),{"status":"mirrored"})
        self.assertFalse((self.home/"local").exists())

    def test_shortcut_last_session_only(self):
        state=dict(available=True,configured=True,running=False,grants=1,expires=now()+60000)
        prior=dict(running=True,instance="c"*24,started=now()-100000)
        self.assertTrue(live.may_resume(DATA,state,prior,"old"))
        for base,service,record,stop in [(self.home,state,prior,""),(DATA,state,prior,"c"*24),
             (DATA,state,{**prior,"running":False},""),(DATA,state,{**prior,"error":"exit"},""),
             (DATA,state,None,"")]+[(DATA,{**state,k:v},prior,"") for k,v in
                [("available",False),("configured",False),("grants",0),("grants",2),("expires",1),("running",True)]]:
            self.assertFalse(live.may_resume(base,service,record,stop))

    def test_shortcut_reboot_hold_and_no_restart(self):
        state=dict(available=True,configured=True,running=False,grants=1,expires=now()+60000)
        record=json.dumps(dict(running=True,instance="f"*24,started=now()-500000)).encode()
        with patch("webagy.live.DATA",self.home),patch("webagy.live.begin") as start,patch("webagy.live.read_regular",side_effect=[record,FileNotFoundError()]),patch("webagy.dashboard.bridge",return_value=state):
            self.assertEqual(live.resume(self.s),"started")
            start.assert_called_once_with(self.home)
            with self.s.db(True) as c:set_flag(c,"shortcut_paused","1")
            self.assertEqual(live.resume(self.s),"paused")
            state["running"]=True
            self.assertEqual(live.resume(self.s),"unchanged")
            start.assert_called_once()
