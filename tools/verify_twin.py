"""Two concurrent synthetic v4 clients. No network, original projects, web accounts or imports."""
from __future__ import annotations
import asyncio
import json
import logging
import unittest
from datetime import datetime,timezone
from pathlib import Path
from .verify_environments import LocalEnvironments
from .twin_sample import write,manifest
from .console_check import check_npm_windows
from tests import test_turn_trace as chat
from webagy import native, disk_history, guard, __version__


class Twin(LocalEnvironments):
    async def repair(self,root,before,x,y):
        """Repeat the same real failing and corrected suites in both attribution modes."""
        run=self.run_tool
        model=x+"model"
        web=y+"web"
        a,b=await asyncio.gather(run("run_pytest",directory=model),run("run_npm_test",directory=web))
        d=await run("run_npm_build",directory=web)
        self.record["before"]=[(r.get("passed"),r.get("total"),r.get("exit_code")) for r in (a,b,d)]
        print("Initial failures",self.record["before"],flush=True)
        self.assertTrue(all(r["state"]=="failed" for r in (a,b,d)),str([r.get("log","")[:180] for r in (a,b,d)]))
        self.assertTrue("TS2322" in d["log"],d["log"][:600])
        self.assertEqual((a.get("total"),b.get("total")),(20,10))
        async def edit(directory,path,old,new):
            data=await run("read_disk_file",path=directory+"/"+path)
            self.assertIn(old,data["text"])
            return dict(path=path,version=data["version"],old=old,new=new)
        p=[await edit(model,"src/breakthrough/clock.py","1 / 600","1 / 60"),
           await edit(model,"src/breakthrough/integration.py","(left + right)","(left + right) / 2")]
        q=[await edit(web,"src/front.mjs","a.capacity > b.capacity && a.recovery > b.recovery",
                    "a.capacity >= b.capacity && a.recovery >= b.recovery && (a.capacity > b.capacity || a.recovery > b.recovery)"),
           await edit(web,"src/view.ts","capacity: point.capacity.toFixed(2)","capacity: point.capacity")]
        def batch(i,repeat=False):
            return run("apply_tested_patch",directory=(model,web)[i],suite=("pytest","npm_test_build")[i],
                       request_key="twin-patch-%s-%s"%(i,repeat),edits=(p,q)[i])
        fixed=await asyncio.gather(batch(0),batch(1))
        self.assertEqual([row["state"] for row in fixed],["written","written"],str([r.get("tests",{}).get("log","")[:350] for r in fixed]))
        self.assertTrue(all(row["written_count"]==2 for row in fixed))
        retries=await asyncio.gather(batch(1,True),batch(0,True))
        self.assertTrue(all(row["replayed"] and row["state"]=="written" and not row["executed"] for row in retries))
        print("Two independent publications; two delayed patch retries suppressed.",flush=True)
        a,b=await asyncio.gather(run("run_pytest",directory=model),run("run_npm_test",directory=web))
        d=await run("run_npm_build",directory=web)
        self.assertTrue(all(r["state"]=="ok" for r in (a,b,d)),str([r.get("log","")[:180] for r in (a,b,d)]))
        self.assertEqual([a["passed"],b["passed"]],[20,10])
        self.record["after"]=[(r.get("passed"),r.get("total"),r.get("exit_code")) for r in (a,b,d)]
        self.record["outputs"]=d.get("outputs")
        after=manifest(root)
        changed={path for path in set(before)|set(after) if before.get(path)!=after.get(path)}
        self.assertEqual(changed,{"READY.txt",*("model/"+r["path"] for r in p),*("web/"+r["path"] for r in q)})
        return changed

    async def exercise(self):
        self.record={"version":__version__,"at":datetime.now(timezone.utc).isoformat(),
                     "real_google":False,"mode":"local v4 HTTP / synthetic OAuth + user-side markers",
                     "shared_physical_root":True,"printed_receipts":0}
        async with self.servers():
            self.auth=await self.connect(no_resource=True)
            self.grant_env()
            root=write(self.app.files.fixture/"S"/"twin")
            before=manifest(root)
            folders=[self.c.handle("files-task-path",{"folder":"S:/twin"})["path"] for _ in range(2)]
            x,y=folders
            self.assertNotEqual(x,y)
            def observe(n,who,folder):
                item=chat.message(n,who,["wgt_"+folder[4:24]],[[0]])
                self.assertEqual(native.handle(self.s,item)["status"],"mirrored")
            observe(1,chat.A,x)
            run=self.run_tool
            first=await asyncio.gather(*(run("run_pytest",directory=f+"shared") for f in folders))
            for data in first:self.assertEqual((data["state"],data["total"],data["passed"]),("ok",4,4),str(data)[:650])
            self.assertEqual(sum(1 for r in first if r.get("replayed")),1)
            self.assertNotEqual(first[0]["operation_id"],first[1]["operation_id"])
            self.assertTrue(self.record.get("polled"))
            print("Shared pytest concurrently requested. 4/4 passed, one replay.",flush=True)
            created=await asyncio.gather(*(run("create_file",path=f+"READY.txt",text="TWIN-READY",
                  request_key="twin-ready-"+str(i)) for i,f in enumerate(folders)))
            self.assertEqual(sum(1 for r in created if r.get("replayed")),1)
            self.assertEqual((root/"READY.txt").read_text(),"TWIN-READY")
            for f in folders:
                files=(await run("list_directory",path=f))["entries"]
                self.assertTrue(files and all(t["path"].startswith(f) for t in files))
                self.assertNotIn(folders[1-folders.index(f)],repr(files))
            changed=await self.repair(root,before,x,y)
            observe(2,chat.B,y)
            self.record["changed"]=sorted(changed)
            index=disk_history.Index(self.s)
            a,b=[chat.view(self.s,k) for k in (chat.A,chat.B)]
            left,right=[{r["seq"] for r in page["rows"]} for page in (a,b)]
            self.assertTrue(left and right and not left&right)
            self.assertTrue(all(r["taskPath"] for r in a["rows"]+b["rows"]))
            self.assertEqual(index.view({})["unlinked"],0)
            self.assertEqual(index.view({})["total"],len(left|right))
            self.assertFalse(any(r["op"].startswith("run_npm") for r in a["rows"]))
            self.assertFalse(any("model" in str(r["paths"]) for r in b["rows"]))
            self.assertFalse(any("web\\" in str(r["paths"]) for r in a["rows"]))
            with self.s.db() as c:
                jobs=[tuple(row) for row in c.execute("""SELECT d.op,COUNT(*),SUM(s.launches)
                       FROM disk_ops d LEFT JOIN local_starts s ON d.id=s.entry GROUP BY d.op ORDER BY d.op""")]
                self.record["jobs"]=jobs
                totals={op:(count,starts) for op,count,starts in jobs}
                print("Physical jobs and launches",totals,flush=True)
                self.assertEqual(totals["create_file"],(1,None))
                self.assertEqual(totals["run_pytest"],(3,3))
                self.assertEqual(totals["apply_tested_patch"],(2,3))
                self.assertEqual(totals["run_npm_test"],(2,2))
                self.assertEqual(totals["run_npm_build"],(2,2))
                self.assertEqual(c.execute("SELECT COUNT(*) FROM task_dispatch").fetchone()[0],len(left|right))
            self.record.update(left=len(left),right=len(right),intersection=len(left&right),unassigned=0,
                               replay_count=index.view({"group":"all"})["page"]["reuseCount"])
            self.assertEqual(self.record["replay_count"],4)
            print("Two disjoint chats, no unmatched requests or replies used as evidence.",flush=True)


def main():
    logging.getLogger("asyncio").setLevel(logging.ERROR)
    run=Twin("exercise")
    with check_npm_windows(with_python=True) as windows:
        result=unittest.TextTestRunner().run(unittest.TestSuite([run]))
    if not result.wasSuccessful():return 1
    run.record["windows"]=windows
    (guard.ROOT/"out"/"twin-check.json").write_text(json.dumps(run.record,indent=2)+"\n",encoding="utf-8")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
