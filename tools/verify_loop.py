"""Isolated real WASI + official SDK HTTP runs. No live login, tunnel or project access."""
import json
import logging
import tempfile
import unittest
from datetime import datetime, timezone

from tests.test_edge import LiveEdge
from tests.test_mcp import INIT, LIST, call
from tools.development_evidence import summarize
from webagy import loop, edits
from webagy.desktop import Controller
from webagy.guard import ROOT, Fault, digest, scan
from webagy.store import Store, js

STEP1=[
    {"path":"units.py","old":"1e-4","new":"1e-5"},
    {"path":"units.py","old":"    return pressure * FACTORS[unit]","new":"""    unit = unit.strip().lower()
    if unit not in FACTORS or not isfinite(pressure) or pressure < 0:
        raise ValueError("invalid pressure or unit")
    return pressure * FACTORS[unit]"""},
    {"path":"metrics.py","old":"    return (ethane / methane) * (y / (1.0 - y))","new":"""    if not all(map(isfinite, (methane, ethane, y))) or methane <= 0 or ethane < 0 or not 0 < y < 1:
        raise ValueError("invalid composition or loading")
    return (ethane / methane) / (y / (1.0 - y))"""}]

STEP2=[{"path":"screening.py","old":'    raise NotImplementedError("Implement mixed-unit grouping and stable ranking")',
        "new":"""    by_material = {}
    for row in rows:
        p = to_bar(row["pressure"], row["unit"])
        if isclose(p, target_bar, rel_tol=1e-9, abs_tol=1e-12):
            score = selectivity(row["q_ch4"], row["q_c2h6"], row["y_c2h6"])
            by_material.setdefault(row["material"], []).append(score)
    result = [(name, sum(values)/len(values), len(values)) for name, values in by_material.items()]
    return sorted(result, key=lambda item: (-item[1], item[0]))"""},
    {"path":"test_regression.py","old":"","new":"""import unittest
from screening import rank_materials

class Regression(unittest.TestCase):
    def test_zero_ethane_row_is_kept(self):
        rows = [dict(material='ZZ',pressure=0.1,unit='MPa',q_ch4=1,q_c2h6=0,y_c2h6=0.2)]
        self.assertEqual(rank_materials(rows,1),[('ZZ',0.0,1)])
"""}]


class Workflow(LiveEdge):
    async def workflow(self):
        self.assertTrue(loop.ready())
        self.assertEqual(digest(js(scan(ROOT/"examples"/"吸附筛选").files)),loop.EXAMPLE_HASH)
        control=Controller(self.s)
        wid=control.handle("development-example",{})
        observations=[]
        stages=[]
        async with self.g.router.lifespan_context(self.g.gateway.app):
            payload=await self.approve()
            tok=await self.client.post("/token",data=payload,headers={"Authorization":self.auth})
            self.assertEqual(tok.status_code,200)
            headers={"Authorization":"Bearer "+tok.json()["access_token"]}
            async def send(body):
                res=await self.client.post("/mcp",headers=headers,json=body)
                self.assertEqual(res.status_code,200)
                return res.json()["result"]
            async def invoke(name,**kwargs):
                r=await send(call(name,work_ref=wid,**kwargs))
                self.assertFalse(r["isError"],str(r)[:300])
                stages.append(name)
                return json.loads(r["content"][0]["text"])
            await send(INIT)
            advertised=(await send(LIST))["tools"]
            spec=next(x for x in advertised if x["name"]=="propose_patch")
            self.assertTrue(spec["annotations"]["destructiveHint"])
            self.assertFalse(spec["annotations"]["readOnlyHint"])
            self.assertIn("WASI",spec["description"])
            info=await invoke("resume_work")
            ck=info["checkpoint_ref"]
            def observe(test,expected):
                observations.append({k:test[k] for k in ("source_rev","total","passed","failed","errors","state","runtime","snapshot_sha256")})
                self.assertEqual((test["passed"],test["total"]),expected)
            observe(info["development"]["tests"],(3,14))
            names=await invoke("workspace_snapshot",checkpoint_ref=ck)
            r=await invoke("batch_read",checkpoint_ref=ck,slices=[{"path":p} for p in names["files"]])
            self.assertEqual(len(r["slices"]),6)
            for i,(edits_list,expected) in enumerate(((STEP1,(10,14)),(STEP2,(15,15))),1):
                args=dict(checkpoint_ref=ck,request_key="fixture-edit-"+str(i),
                          reason="Synthetic development stage "+str(i),edits=edits_list)
                result=await invoke("propose_patch",**args)
                self.assertEqual(result["state"],"applied")
                self.assertEqual(result["rev"],i)
                self.assertEqual(result["remaining"],12-i)
                observe(result["tests"],expected)
                if i==1:
                    self.assertIn("NotImplementedError",result["tests"]["log"])
                previous=ck
                ck=result["checkpoint_ref"]
                self.assertNotEqual(previous,ck)
                again=await invoke("propose_patch",**args)
                self.assertTrue(again["replayed"])
                self.assertEqual(again["tests"]["job_id"],result["tests"]["job_id"])
                job=await invoke("job_status",checkpoint_ref=ck,job_id=result["tests"]["job_id"])
                self.assertEqual(job["source_rev"],i)
            diff=await invoke("workspace_diff",checkpoint_ref=ck)
            self.assertEqual(diff["file_count"],4)
            state=control.handle("state",{"work":wid})
            self.assertEqual(len(state["jobs"]),3)
            self.assertEqual(len(state["plans"]),2)
            self.assertEqual(sum(x["op"]=="propose_patch" for x in state["calls"]),2)
            self.assertEqual(sum(x["state"]=="pending" for x in state["plans"]),0)
            audit=summarize(self.s,verify=True)
            self.assertEqual(audit["remote_edits_applied"],2)
            self.assertTrue(audit["diff_read_at_current_rev"])
            self.assertTrue(all(r["snapshot_match"] for r in audit["tests"]))
            self.assertEqual((audit["independent"]["passed"],audit["independent"]["total"]),(12,12))
            self.assertEqual(self.s.state(self.b)["files"],self.s.state(self.a)["files"])
            self.s.access(wid,"local")
            forbidden=await send(call("resume_work",work_ref=wid))
            self.assertTrue(forbidden["isError"])
            edits.restore(self.s,wid,ck,info["checkpoint_ref"])
            state=self.s.state(wid)
            self.assertEqual(state["versions"][0]["rev"],3)
            self.assertNotIn("test_regression.py",state["files"])
            self.assertEqual(digest(js(scan(ROOT/"examples"/"吸附筛选").files)),loop.EXAMPLE_HASH)
        evidence={"time_utc":datetime.now(timezone.utc).isoformat(),"scope":"Local HTTP ASGI with test OAuth client, real Wasmtime and CPython. No Gemini UI or account.",
            "stages":stages,"tests":observations,"diff_file_count":diff["file_count"],"independent":audit["independent"],
            "repeated_submissions_replayed":2,"patches_applied":2,"unresolved_local_reviews":0,
            "revoke_blocks_read":True,"source_unchanged":True,"rollback_new_revision":3}
        (ROOT/"out"/"development-loop-check.json").write_text(json.dumps(evidence,indent=2)+"\n",encoding="utf8")
        print("WASI test progression",[(x["passed"],x["total"]) for x in observations])


class Boundaries(unittest.TestCase):
    def test_wasi_limits(self):
        with tempfile.TemporaryDirectory(dir=ROOT/"out") as d:
            store=Store(d)
            files={"test_sandbox.py":"""import unittest,os,sys

class Isolation(unittest.TestCase):
    def test_platform(self):
        self.assertEqual(sys.platform,'wasi')
        self.assertNotIn('SYSTEMROOT',os.environ)
        self.assertNotIn('USERPROFILE',os.environ)
        self.assertNotIn('PATH',os.environ)
    def test_no_write(self):
        with self.assertRaises(OSError):
            open('/project/note.txt','w')
    def test_no_parent(self):
        with self.assertRaises(OSError):
            open('/project/../canary.txt','rb')
    def test_no_socket(self):
        try:
            import socket
        except ImportError:
            return
        with self.assertRaises(OSError):
            socket.socket()
    def test_no_process(self):
        self.assertFalse(hasattr(os,'system'))
        self.assertFalse(hasattr(os,'fork'))
"""}
            (store.base/"canary.txt").write_text("only a local synthetic canary")
            out=loop.run(store,files)
            self.assertEqual((out["passed"],out["total"]),(5,5),out["log"][:700])
            zero=loop.run(store,{"test_empty.py":"# no tests"})
            self.assertEqual(zero["state"],"failed")
            with self.assertRaises(Fault) as e:
                loop.run(store,{"test_slow.py":"while True: pass"},timeout=.3)
            self.assertEqual(e.exception.code,"TIMEOUT")
            self.assertEqual(list(store.base.glob("wasi-*")),[])
            print("Isolation, empty suite and child termination passed")


if __name__=="__main__":
    logging.getLogger("asyncio").setLevel(logging.ERROR)
    suite=unittest.TestSuite([Workflow("workflow"),Boundaries("test_wasi_limits")])
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
