import tempfile
from pathlib import Path
from webagy.store import Store
from webagy.guard import ROOT, scan


class Fixture:
    def setUp(self):
        (ROOT/"out").mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT/"out")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.s = Store(self.home)
        self.pid = self.s.publish_snapshot(scan(ROOT/"examples"/"MOF 吸附"))
        self.a = self.s.new_work(self.pid, "A")
        self.b = self.s.new_work(self.pid, "B")
        self.ca = self.ref(self.a)
        self.cb = self.ref(self.b)

    def ref(self,wid):
        return next(w["checkpoint_ref"] for w in self.s.state()["works"] if w["id"]==wid)
