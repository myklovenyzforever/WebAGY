"""Quota and Native Messaging boundary. No real Chrome profile or Google account."""
import copy
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from webagy import companion, native, quotas
from webagy.desktop import Controller
from webagy.guard import ROOT, Fault
from webagy.store import Store, now


class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT/"out")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.start = now()
        self.message = dict(type="quota", event="sample", profile="a"*24, slot=-1, seq=1,
                            at=self.start, windows=[{"used":1800,"reset":self.start+3200000},
                                                    {"used":7025,"reset":self.start+172800000}])

    def send(self, seq=1, event="sample", **changes):
        msg = {**copy.deepcopy(self.message), "seq":seq, "at":self.start+seq, "event":event}
        if event != "sample":
            del msg["slot"],msg["windows"]
        return quotas.receive(self.base, {**msg, **changes})["status"]

    def test_local_snapshot_only(self):
        self.assertEqual(quotas.read(self.base)["status"],"empty")
        self.assertFalse(list(self.base.iterdir()))
        self.assertEqual(self.send(1,"enabled"), "waiting")
        self.assertEqual(self.send(2), "synced")
        read=quotas.read(self.base)
        self.assertEqual(read["windows"],self.message["windows"])
        self.assertEqual(set(read), {"status","seen","at","windows"})
        self.assertEqual([p.name for p in self.base.iterdir()],["usage.sqlite3"])
        self.assertNotIn(b"a"*24,(self.base/"usage.sqlite3").read_bytes())

    def test_reject_unexpected_identifiers_text_and_capabilities(self):
        for diff in ({"type":"view"},{"profile":"not an opaque id"},{"email":"ignored@example.invalid"},
                     {"url":"https://example.invalid/"},{"command":"noop"},{"event":"register"},
                     {"event":"paused"},{"slot":True},{"slot":-2},{"slot":1000},{"seq":True},
                     {"seq":0},{"seq":2**53},{"at":now()-61000},{"at":now()+61000}):
            with self.subTest(fields=list(diff)),self.assertRaises(Fault):
                quotas.receive(self.base,{**self.message,**diff})
        self.assertFalse(list(self.base.iterdir()))

    def test_reject_unbounded_and_incomplete_samples(self):
        a,b=self.message["windows"]
        for pair in (None,[],[a],[a,b,b],[a,{}],[{**a,"text":"something"},b],
                     [{**a,"used":-1},b],[{**a,"used":10001},b],[{**a,"used":True},b],
                     [{**a,"used":1.5},b],[{**a,"reset":True},b],
                     [{**a,"reset":self.start+6*3600000},b],[a,{**b,"reset":self.start+8*86400000}]):
            with self.assertRaises(Fault):
                self.send(windows=pair)
        full=[{"used":0,"reset":None},{"used":10000,"reset":None}]
        self.assertEqual(self.send(windows=full),"synced")
        self.assertEqual(quotas.read(self.base)["windows"],full)

    def test_slot_and_profile_are_separate(self):
        self.assertEqual(self.send(slot=3),"synced")
        self.assertEqual(self.send(2,profile="b"*24),"other-profile")
        self.assertEqual(self.send(2,"paused",profile="b"*24),"other-profile")
        self.assertEqual(self.send(2,slot=0),"changed")
        self.assertNotIn("windows",quotas.read(self.base))
        self.assertEqual(self.send(3,"unreadable"),"changed")
        self.assertNotIn("windows",quotas.read(self.base))
        self.assertEqual(self.send(4,slot=3),"synced")
        self.assertEqual(self.send(5,"unreadable"),"unreadable")
        self.assertNotIn("windows",quotas.read(self.base))
        self.assertEqual(self.send(6,slot=3),"synced")
        quotas.control(self.base,"forget")
        self.assertEqual(self.send(7,slot=2,profile="b"*24,at=now()+10),"synced")

    def test_expired_clock_not_revived_by_an_unchanged_card(self):
        a,b = self.message["windows"]
        self.send(1, windows=[{**a, "reset":self.start+2},b])
        self.send(3, windows=[{**a, "reset":None},{**b,"used":7777}])
        current = quotas.read(self.base)["windows"]
        self.assertEqual(current[0]["reset"],self.start+2)
        self.assertEqual(current[1]["used"],7777)
        self.send(4, windows=[{"used":0,"reset":None},b])
        self.assertIsNone(quotas.read(self.base)["windows"][0]["reset"])

    def test_pause_revocation_and_replays(self):
        self.assertEqual(self.send(3),"synced")
        self.assertEqual(self.send(2),"stale")
        self.assertEqual(self.send(4,at=self.start),"stale")
        self.assertEqual(self.send(4,"paused"),"paused")
        self.assertEqual(self.send(3,at=self.start+4),"stale")
        self.assertEqual(self.send(5),"paused")
        self.assertNotIn("windows",quotas.read(self.base))
        self.assertEqual(self.send(6,"enabled"),"waiting")
        self.assertEqual(self.send(7),"synced")
        self.assertEqual(quotas.control(self.base,"block")["status"],"blocked")
        self.assertEqual(quotas.control(self.base,"forget")["status"],"blocked")
        self.assertEqual(self.send(8,"enabled"),"blocked")
        self.assertEqual(self.send(9),"blocked")
        self.assertEqual(quotas.control(self.base,"allow")["status"],"empty")
        self.assertEqual(self.send(10,at=self.start-1),"stale")
        self.assertEqual(self.send(11,at=now()+10),"synced")

    def test_symlink_or_hardlink_never_followed(self):
        path=self.base/"file.txt"
        path.write_bytes(b"keep")
        os.link(path,self.base/"usage.sqlite3")
        with self.assertRaises(Fault):
            self.send()
        with self.assertRaises(Fault):
            quotas.read(self.base)
        self.assertEqual(path.read_bytes(),b"keep")

    def test_desktop_controls_are_not_native_methods(self):
        store=Store(self.base)
        desk=Controller(store)
        self.assertEqual(desk.handle("quota-status",{})["host"],"isolated")
        for args in ({"action":"forget"},{"action":"block","confirm":1},
                     {"action":"register","confirm":True},{"action":"unregister","confirm":True}):
            with self.assertRaises(Fault):
                desk.handle("quota-control",args)
            with self.assertRaises(Fault):
                native.handle(store,{"type":"quota-control",**args})
        for method in ("open-usage","companion-path"):
            with self.assertRaises(Fault):
                desk.handle(method,{"gesture":True})
        self.assertEqual(native.handle(store,self.message)["status"],"synced")
        self.assertEqual(desk.handle("quota-status",{})["windows"],self.message["windows"])
        desk.handle("quota-control",{"action":"block","confirm":True})
        self.assertEqual(native.handle(store,self.message)["status"],"blocked")
        with store.db() as c:
            for table in ("routes","calls","jobs"):
                self.assertEqual(c.execute("SELECT COUNT(*) FROM "+table).fetchone()[0],0)

    def test_real_host_in_disposable_folder(self):
        companion.verify()
        exe=self.base/"WebAGY.Native.exe"
        shutil.copyfile(ROOT/exe.name,exe)
        (self.base/"webagy").mkdir()
        for src in (ROOT/"webagy").glob("*.py"):
            shutil.copyfile(src,self.base/"webagy"/src.name)
        def run(origin,msg):
            return subprocess.run([str(exe),origin,"--smoke"],cwd=self.base,capture_output=True,
                                  input=native.encode_frame(msg),timeout=20)
        self.assertEqual(run("chrome-extension://"+"a"*32+"/",self.message).returncode,2)
        for msg,status in [({"type":"ping"},"ready"),(self.message,"synced"),(self.message,"stale"),
                           ({**self.message,"page":"invalid"},"invalid")]:
            p=run(native.ORIGIN,msg)
            self.assertEqual(p.returncode,0)
            self.assertEqual(native.read_frame(io.BytesIO(p.stdout)),{"status":status})
        check=self.base/"out"/"desktop-test"
        self.assertEqual(quotas.read(check)["windows"],self.message["windows"])
        self.assertEqual([f.name for f in check.iterdir()],["usage.sqlite3"])
        self.assertFalse((self.base/"local").exists())
