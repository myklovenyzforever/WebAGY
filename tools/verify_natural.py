"""Two ordinary prompts, no markers. Test oracle sees client responses, matcher never does."""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import unittest
from datetime import datetime, timezone

from tests import test_turn_trace as chat
from tests.test_observed import interval
from webagy import __version__, disk_history, guard, native, turn_trace
from webagy.store import now
from .console_check import check_npm_windows
from .twin_sample import write, manifest
from .verify_twin import Twin


class Natural(Twin):
    async def run_tool(self,name,denied=False,**args):
        # Test-only oracle. Track each top-level client request AND its own polls,
        # never send the oracle, a parent token or a task annotation to the server.
        value=args.get("directory",args.get("path",""))
        self.assertTrue(value.startswith("S:/twin/"))
        self.assertNotIn("after_receipt",args)
        branch=value.split("/")[2]
        which={"model":"left","web":"right","shared":"shared","READY.txt":"shared"}[branch]
        token=self.who.set(which)
        try:return await super().run_tool(name,denied,**args)
        finally:self.who.reset(token)

    async def invoke(self,auth,body,**opts):
        reply=await super().invoke(auth,body,**opts)
        if self.who.get():
            receipt=json.loads(reply["content"][0]["text"])["webagy_receipt"]
            self.assertNotIn(receipt,self.truth)
            self.truth[receipt]=self.who.get()
        return reply

    async def exercise(self):
        self.who=contextvars.ContextVar("synthetic_client",default=None)
        self.truth={}
        self.record={"version":__version__,"at":datetime.now(timezone.utc).isoformat(),
                     "real_google":False,"mode":"local v4 HTTP / synthetic sent questions",
                     "shared_physical_root":True,"printed_receipts":0,"task_paths":0}
        async with self.servers():
            self.auth=await self.connect(no_resource=True)
            self.grant_env()
            root=write(self.app.files.fixture/"S"/"twin")
            before=manifest(root)
            # Same project and title. Only explicit paths and task-specific
            # operations can distinguish these two live questions.
            prompts=[
                "@WebAGY 先在 S:/twin/shared 跑 pytest，新建 S:/twin/READY.txt。再检查 S:/twin/model 的乙烷穿透曲线，修复时钟与积分，用 pytest 复测。",
                "@WebAGY 先在 S:/twin/shared 跑 pytest，新建 S:/twin/READY.txt。再修复 S:/twin/web 的筛选和精度，用 npm test 和 npm run build 验证。"]
            start=now()-2
            def observe(offset,end=False):
                for i,route in enumerate((chat.A,chat.B)):
                    frame=interval(offset+i,route,prompts[i],start,nonce=("%032x"%(i+1)),end=end)
                    self.assertEqual(native.handle(self.s,frame)["status"],"mirrored")
            observe(1)
            # Duplicate commands really run once even when ownership is unresolved.
            run=self.run_tool
            shared=await asyncio.gather(*(run("run_pytest",directory="S:/twin/shared") for _ in range(2)))
            self.assertEqual([r["passed"] for r in shared],[4,4])
            self.assertEqual(sum(bool(r.get("replayed")) for r in shared),1)
            ready=await asyncio.gather(*(run("create_file",path="S:/twin/READY.txt",
                         text="TWIN-READY",request_key="plain-ready-"+str(i)) for i in (1,2)))
            self.assertEqual(sum(bool(r.get("replayed")) for r in ready),1)
            self.assertEqual((root/"READY.txt").read_bytes(),b"TWIN-READY")
            print("Identical shared checks and writes deduplicated.",flush=True)
            changed=await self.repair(root,before,"S:/twin/","S:/twin/")
            observe(3,True)
            self.record["changed"]=sorted(changed)
            with self.s.db() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM task_dispatch").fetchone()[0],0)
                ids={receipt:n if n else turn_trace.RAISED+serial for receipt,n,serial in c.execute(
                    "SELECT b.receipt,d.rowid,b.serial FROM bridge_calls b LEFT JOIN disk_ops d ON b.disk=d.id")}
                self.assertEqual(ids.keys(),self.truth.keys())
                ground={ids[receipt]:who for receipt,who in self.truth.items()}
                launches=dict(c.execute("""SELECT d.op,SUM(s.launches) FROM disk_ops d
                           JOIN local_starts s ON d.id=s.entry GROUP BY d.op"""))
                self.assertEqual(launches,{"run_pytest":3,"run_npm_test":2,"run_npm_build":2,"apply_tested_patch":3})
                self.assertEqual(c.execute("SELECT COUNT(*) FROM disk_ops WHERE op='create_file'").fetchone()[0],1)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM disk_ops WHERE op='apply_tested_patch'").fetchone()[0],2)
            index=disk_history.Index(self.s)
            assigned=set()
            for who,route in (("left",chat.A),("right",chat.B)):
                page=chat.view(self.s,route)
                got={r["seq"] for r in page["rows"]}
                expected={n for n,label in ground.items() if label==who}
                self.assertTrue(got and not got&assigned)
                self.assertEqual(got,expected,[(r["op"],ground[r["seq"]]) for r in
                    index.view({"group":"all"})["page"]["rows"] if r["seq"] in got^expected])
                self.assertTrue(all(r["estimate"] and not r["manual"] and not r["taskPath"] for r in page["rows"]))
                self.assertEqual(page["chat"]["estimatedGroups"],1)
                self.record[who]=len(got)
                assigned.update(got)
            pending={r["seq"] for r in index.view({"group":"unlinked"})["page"]["rows"]}
            self.assertEqual(pending,{n for n,who in ground.items() if who=="shared"})
            self.assertGreaterEqual(len(pending),4)
            self.assertEqual(set(ground),pending|assigned)
            stats=index.view({"group":"all"})["page"]
            self.assertEqual(stats["reuseCount"],4)
            self.record.update(launches=launches,shared_creations=1,intersection=0,wrong=0,
                correct=len(assigned),ambiguous=len(pending),replays=stats["reuseCount"],total=len(ground))
            print("Distinct requests assigned:",len(assigned),"ambiguous intentionally separate:",len(pending),
                  "cross-chat errors: 0",flush=True)


def main():
    logging.getLogger("asyncio").setLevel(logging.ERROR)
    run=Natural("exercise")
    with check_npm_windows(with_python=True) as windows:
        result=unittest.TextTestRunner().run(unittest.TestSuite([run]))
    if not result.wasSuccessful():return 1
    run.record["windows"]=windows
    (guard.ROOT/"out"/"natural-check.json").write_text(json.dumps(run.record,indent=2)+"\n",encoding="utf8")
    return 0


if __name__=="__main__":raise SystemExit(main())
