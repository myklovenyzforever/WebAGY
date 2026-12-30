import io
import time
import struct
import subprocess
import sys
import unittest
from webagy.engine import Engine
from webagy.guard import Fault, ROOT
from webagy.native import ORIGIN, encode_frame, handle, read_frame, local_pair, detach
from webagy.store import Store, now
from .support import Fixture


class TestNative(Fixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.r1="1"*64
        self.r2="2"*64
        self.profile="a"*24

    def frame(self,n,route,ticket=None):
        msg={"type":"view","seq":n,"profile":self.profile,"at":now(),"route":route}
        if ticket:
            msg.update(type="pair",ticket=ticket)
        return msg

    def ticket(self,wid,cp,key="ticket-1"):
        e=Engine(self.s)
        r=e.call("pair_receipt",wid,checkpoint_ref=cp,request_key=key)
        return r["receipt_link"].split("#")[1]

    def test_pair_persists_and_replay_fails(self):
        ticket=self.ticket(self.a,self.ca)
        self.assertEqual(handle(self.s,self.frame(1,self.r1,ticket))["status"],"paired")
        self.assertEqual(handle(self.s,self.frame(2,self.r2,ticket))["status"],"invalid")
        reopened=Store(self.home)
        self.assertEqual(reopened.state()["route_work"],self.a)
        self.assertEqual(reopened.state()["works"][0]["access"],"local")

    def test_old_receipt_and_unique_work(self):
        ticket=self.ticket(self.a,self.ca)
        with self.s.db(True) as c:
            c.execute("UPDATE receipts SET expires=0")
        self.assertEqual(handle(self.s,self.frame(1,self.r1,ticket))["status"],"invalid")
        handle(self.s,self.frame(2,self.r1))
        local_pair(self.s,self.a,self.r1)
        self.assertEqual(local_pair(self.s,self.b,self.r1),"conflict")
        self.assertEqual(self.s.state()["route_work"],self.a)
        handle(self.s,self.frame(3,self.r2))
        self.assertEqual(local_pair(self.s,self.a,self.r2),"conflict")
        self.assertIsNone(self.s.state()["route_work"])
        detach(self.s,self.a)
        self.assertEqual(local_pair(self.s,self.a,self.r2),"paired")

    def test_disordered_tabs_and_stale_events(self):
        handle(self.s,self.frame(1,self.r1))
        local_pair(self.s,self.a,self.r1)
        handle(self.s,self.frame(3,self.r2))
        local_pair(self.s,self.b,self.r2)
        self.assertEqual(handle(self.s,self.frame(2,self.r1))["status"],"stale")
        self.assertEqual(self.s.state()["route_work"],self.b)
        handle(self.s,self.frame(4,self.r1))
        self.assertEqual(self.s.state()["route_work"],self.a)
        handle(self.s,self.frame(5,""))
        self.assertIsNone(self.s.state()["route_work"])
        self.assertFalse(self.s.state(self.a)["calls"])
        self.assertFalse(self.s.state(self.b)["calls"])

    def test_no_native_work_access(self):
        for m in ({"type":"read_file","path":"a.txt"},{"type":"access","work":self.a},
                  {**self.frame(2,self.r1),"url":"https://example.invalid"},
                  self.frame(3,"not-a-route"),self.frame(4,"a"*65),{"type":"ping","extra":1}):
            with self.assertRaises(Fault): handle(self.s,m)

    def test_foreground_cannot_bind_tools(self):
        handle(self.s,self.frame(1,self.r1))
        local_pair(self.s,self.b,self.r1)
        self.s.access(self.a,"http","read")
        self.s.access(self.b,"http","read")
        rows=Engine(self.s,"http").call("read_file",self.a,checkpoint_ref=self.ca,path="units.py")
        self.assertEqual(rows["work_ref"],self.a)
        self.assertEqual(self.s.state()["route_work"],self.b)
        self.assertEqual(len(self.s.state(self.b)["calls"]),1)  # local grant only

    def test_frame_validation(self):
        for data in (b"\x01", struct.pack("<I",9000), struct.pack("<I",10)+b"abc"):
            with self.assertRaises(Fault):
                read_frame(io.BytesIO(data))

    def test_python_and_native_host_windows(self):
        programs=[[sys.executable,"-B","-X","utf8","-m","webagy.native",ORIGIN,"--test-data",str(self.home)]]
        if sys.platform=="win32":
            programs.append([str(ROOT/"WebAGY.Native.exe"),ORIGIN,"--smoke"])
        for p in programs:
            with self.subTest(program=p[0]):
                r=subprocess.run(p,cwd=ROOT,input=encode_frame({"type":"ping"}),capture_output=True,timeout=25)
                self.assertEqual(r.returncode,0)
                self.assertEqual(read_frame(io.BytesIO(r.stdout)),{"status":"ready"})
                wrong=[s if s!=ORIGIN else "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/" for s in p]
                r=subprocess.run(wrong,cwd=ROOT,input=encode_frame({"type":"ping"}),capture_output=True,timeout=25)
                self.assertNotEqual(r.returncode,0)
                self.assertEqual(r.stdout,b"")
