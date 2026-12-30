"""Sanitized evidence for the six-file synthetic demo only. Never send a chat or issue tokens."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json

from webagy import loop
from webagy.guard import ROOT, digest, require, scan
from webagy.store import Store, flag, now, one, js, work


# Only the three production modules accompany these tests. The project-supplied
# test modules, README, CSV and any new files are deliberately left out.
HOLDOUT="""import unittest
from units import to_bar
from metrics import selectivity
from screening import rank_materials


def row(name='Z',p=1,unit='bar',q=2,k=1,y=.5):
    return dict(material=name,pressure=p,unit=unit,q_ch4=k,q_c2h6=q,y_c2h6=y)


class Independent(unittest.TestCase):
    def test_mixed_scales(self):
        for p,u in [('375000', ' pa '),('375.0','KPA'),('0.375',' MPa'),(3.75,'BAR')]:
            self.assertAlmostEqual(to_bar(p,u),3.75)
        self.assertEqual(to_bar(0,'MPa'),0)
    def test_pressure_bounds(self):
        for p,u in [(-1e-20,'Pa'),('nan','kPa'),('-inf','bar'),(1,'torr')]:
            with self.assertRaises(ValueError):
                to_bar(p,u)
    def test_selectivity_limit_and_unit_scaling(self):
        for factor in (1e-4,1,2500):
            self.assertAlmostEqual(selectivity(3*factor,7*factor,.7),1.0)
            self.assertEqual(selectivity(factor,0,.99),0.0)
    def test_dilution(self):
        self.assertAlmostEqual(selectivity('4','2','0.001'),499.5)
        self.assertAlmostEqual(selectivity(3,6,.8),.5)
    def test_invalid(self):
        for triple in ((float('nan'),4,.1),(1,float('inf'),.2),(1,1,1.1),(0,0,.5)):
            with self.assertRaises(ValueError):
                selectivity(*triple)
    def test_mean_of_ratios(self):
        rows=[row('K',q=9,k=3),row('K',100,'kPa',q=2,k=4),row('K',.1,'MPa',q=8,k=2)]
        self.assertEqual(rank_materials(rows,1),[('K',2.5,3)])
    def test_absolute_pressure_tolerance(self):
        rows=[row('near',p=4e-13),row('far',p=4e-12)]
        self.assertEqual(rank_materials(rows,0),[('near',2,1)])
    def test_relative_pressure_tolerance(self):
        rows=[row('ok',p=5000.000002),row('far',p=5000.00002,k=0)]
        self.assertEqual(rank_materials(rows,5000),[('ok',2,1)])
    def test_no_early_rounding(self):
        rows=[row('A',q=1),row('Z',q=1.0000000002)]
        self.assertEqual(rank_materials(rows,1),[('Z',1.0000000002,1),('A',1,1)])
    def test_single_pass_and_immutable(self):
        rows=[row('Y',q=0),row('N',q=0),row('X',p=3,q=4,k=0),row('P',q=4)]
        saved=[s.copy() for s in rows]
        self.assertEqual(rank_materials(iter(rows),1),[('P',4,1),('N',0,1),('Y',0,1)])
        self.assertEqual(saved,rows)
    def test_compute_multiple_pressures(self):
        rows=[row('other',p=1,k=0),row('H',p=750,unit='kPa',k='2',q='0.3',y='0.1')]
        self.assertEqual(rank_materials(rows,7.49),[])
        self.assertAlmostEqual(rank_materials(rows,7.5)[0][1],1.35)
    def test_larger_table(self):
        rows=(row('A' if i%2 else 'B',q=(i%4)+1) for i in range(2048))
        self.assertEqual(rank_materials(rows,1),[('A',3,1024),('B',2,1024)])
"""


def check_holdouts(store,files):
    src={n:files[n] for n in ("units.py","metrics.py","screening.py")}
    src["test_independent.py"]=HOLDOUT
    r=loop.run(store,src)
    return {k:r[k] for k in ("passed","total","state","snapshot_sha256","failed","errors")}


def summarize(store,*,verify=False):
    with store.db() as c:
        wid=flag(c,"loop_example")
        w=work(c,wid)
        base=loop.sources(c,{**w,"rev":0})
        require(not w["parent"] and digest(js(base))==loop.EXAMPLE_HASH,"WORK","只接受原版开发示例")
        current=loop.sources(c,w)
        history=[]
        for row in c.execute("""SELECT seq,op,rev,state,start,finish FROM calls
                           WHERE work=? AND origin='http' ORDER BY seq""",(wid,)):
            history.append(dict(row))
        runs=[]
        for row in c.execute("""SELECT j.rev,j.report,j.origin,c.seq FROM jobs j
                  JOIN calls c ON j.call_id=c.id AND j.work=c.work
                  WHERE j.work=? AND j.kind=? ORDER BY j.rowid""",(wid,loop.KIND)):
            r=json.loads(row["report"])
            runs.append({"rev":row["rev"],"origin":row["origin"],"seq":row["seq"],
                "snapshot_match":r["snapshot_sha256"]==digest(js(loop.sources(c,{**w,"rev":row["rev"]}))),
                **{k:r[k] for k in ("passed","total","failed","errors","skipped","state","snapshot_sha256")}})
        pending=one(c,"SELECT COUNT(*) FROM plans WHERE work=? AND state='pending'",wid)[0]
        manual=one(c,"SELECT COUNT(*) FROM calls WHERE work=? AND origin='local' AND op IN ('apply','approve_test','restore')",wid)[0]
        applied=one(c,"SELECT COUNT(*) FROM plans WHERE work=? AND state='applied' AND origin='http'",wid)[0]
    summary={"checked_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "scope":"Only the synthetic development work. HTTP activity does not verify Google UI prompts, the chat ID or the final answer.",
             "current_rev":w["rev"],"authorization_active":w["access"]=="http" and w["expires"]>now(),
             "authorization_expires_ms":w["expires"],"http_activity":history,"tests":runs,
             "remote_edits_applied":applied,"local_apply_approve_restore_events":manual,"pending":pending,
             "current_digest":digest(js(current)),
             "changed_files":sum(base.get(n)!=current.get(n) for n in set(base)|set(current)),
             "source_unchanged":digest(js(scan(ROOT/"examples"/"吸附筛选").files))==loop.EXAMPLE_HASH,
             "original_tests_unchanged":base["test_screening.py"]==current.get("test_screening.py"),
             "diff_read_at_current_rev":any(x["op"]=="workspace_diff" and x["rev"]==w["rev"] and x["state"]=="ok" for x in history)}
    if verify:
        require(applied>0 and applied==w["rev"] and not manual,"WORK","尚无独立的远程修复可复核")
        summary["independent"]=check_holdouts(store,current)
        with store.db() as c:
            require(flag(c,"loop_example")==wid and work(c,wid)["rev"]==w["rev"],"STALE","复核时示例版本已变化")
    return summary


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live-example",action="store_true",required=True)
    cli.add_argument("--holdout",action="store_true")
    args=cli.parse_args()
    result=summarize(Store(),verify=args.holdout)
    name="gemini-development-check" if args.holdout else "gemini-development-status"
    dest=ROOT/"out"/(name+".json")
    dest.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
    print("Revision",result["current_rev"],"· remote activity",len(result["http_activity"]),
          "· patches",result["remote_edits_applied"],"· holdout",result.get("independent","not run"))


if __name__=="__main__":
    main()
