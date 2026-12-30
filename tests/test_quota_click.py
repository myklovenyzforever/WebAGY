import io
import json
import secrets
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from webagy import native,quota_click as click,quotas
from webagy.guard import ROOT,Fault,digest
from webagy.store import now


class ButtonTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir=ROOT/"out")
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.base=self.folder/"out"/"desktop-test"
        self.profile=secrets.token_hex(12)
        self.data=dict(type="quota",profile=self.profile,seq=2,event="sample",at=now(),slot=-1,
                       windows=[dict(used=1400,reset=None),dict(used=2100,reset=None)])
        self.claim=dict(type="claim-refresh",profile=self.profile,slot=-1)
        quotas.receive(self.base,self.data)

    def launch(self):
        exe=self.folder/"WebAGY.Native.exe"
        shutil.copyfile(ROOT/exe.name,exe)
        (self.folder/"webagy").mkdir()
        for src in (ROOT/"webagy").glob("*.py"):shutil.copyfile(src,self.folder/"webagy"/src.name)
        p=subprocess.Popen([str(exe),native.ORIGIN,"--smoke"],cwd=self.folder,
               stdout=subprocess.PIPE,stdin=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
        def close():
            if not p.stdin.closed:p.stdin.close()
            try:p.wait(4)
            except subprocess.TimeoutExpired:p.kill();p.wait(4)
            p.stdout.close();p.stderr.close()
        self.addCleanup(close)
        p.stdin.write(native.encode_frame(dict(type="watch-usage",profile=self.profile)))
        p.stdin.flush()
        for _ in range(100):
            try:
                h=click._event(self.base,digest("usage:"+self.profile));h.Close()
                break
            except Exception:time.sleep(.03)
        else:self.fail("Native subscription did not become ready")
        self.exe=exe
        return p

    def rpc(self,msg):
        result=subprocess.run([str(self.exe),native.ORIGIN,"--smoke"],cwd=self.folder,
             input=native.encode_frame(msg),capture_output=True,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode,0)
        return native.read_frame(io.BytesIO(result.stdout))

    def test_persistent_port_click_and_same_percentage_fresh_sample(self):
        p=self.launch()
        self.assertEqual(self.rpc(self.claim),{"status":"none"})
        started=click.start(self.base)
        self.assertEqual(started["status"],"waiting")
        self.assertEqual(click.start(self.base),started)
        self.assertEqual(native.read_frame(p.stdout),{"type":"quota-button"})
        for change in (dict(profile="d"*24),dict(slot=3)):
            self.assertEqual(self.rpc(dict(self.claim,**change)),{"status":"none"})
        active=self.rpc(self.claim)
        self.assertEqual(active["status"],"claimed")
        self.assertEqual(self.rpc(self.claim),{"status":"none"})
        finish=dict(type="finish-refresh",profile=self.profile,key=active["key"],result="sampled")
        self.assertEqual(self.rpc(finish),{"status":"none"})
        self.assertEqual(self.rpc(dict(self.data,seq=3,at=now())),{"status":"synced"})
        self.assertEqual(self.rpc(dict(finish,key="e"*24)),{"status":"none"})
        self.assertEqual(self.rpc(finish),{"status":"accepted"})
        self.assertEqual(self.rpc(finish),{"status":"none"})
        self.assertEqual(quotas.read(self.base)["refresh"]["status"],"sampled")
        self.assertNotIn(self.profile,json.dumps(quotas.read(self.base)))
        self.assertEqual(click.start(self.base),{"status":"cooldown"})
        p.stdin.close()
        self.assertEqual(p.wait(4),0)

    def test_offline_timeout_revoke_and_no_arbitrary_command(self):
        self.assertEqual(click.start(self.base),{"status":"offline"})
        self.assertEqual(click.handle(self.base,self.claim),{"status":"none"})
        with self.assertRaises(Fault):click.handle(self.base,dict(self.claim,url="about:blank"))
        self.launch()
        t=click.start(self.base)["at"]
        with patch.object(click,"now",return_value=t+click.WAIT):
            self.assertEqual(click.handle(self.base,self.claim),{"status":"none"})
        quotas.control(self.base,"block")
        self.assertEqual(click.start(self.base),{"status":"off"})
        self.assertEqual(click.handle(self.base,self.claim),{"status":"none"})
