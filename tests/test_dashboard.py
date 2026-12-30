"""Offline desktop behavior using only temporary synthetic projects."""
import json
import unittest
from unittest.mock import patch

from tests.support import Fixture
from webagy import consent
from webagy.desktop import Controller
from webagy.guard import Fault, Snapshot, digest
from webagy.store import begin, end, now, work


class Dashboard(Fixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.desktop=Controller(self.s)
        self.permit=dict(work=self.a,checkpoint=self.ca,epoch=0,channel="http",mode="read",minutes=60)

    def call(self,method,**args):
        return self.desktop.handle(method,args)

    def add(self,wid,origin="http",age=0,state="ok",name="read_file",detail="units.py",sizes=True):
        with self.s.db(True) as c:
            ident=begin(c,work(c,wid),name,origin,detail,"temporary-"+str(now())+str(wid),"private-key-marker")
            if state!="running":
                end(c,ident,"合成记录",state,{"private":"no-payload"})
            c.execute("UPDATE calls SET start=? WHERE id=?",(now()-age,ident))
            if sizes:
                c.execute("INSERT INTO tool_sizes VALUES(?,?,?,?)",(ident,21,34,40))
            return ident

    def test_connection_display_projects_only_non_secret_flags(self):
        origin="https://offline.example.invalid"
        (self.home/"owner.json").write_text(json.dumps(dict(origin=origin,redirect_uri="google-dcr")))
        consent.setup(self.s)
        target=digest(origin+"|google-dcr")
        t=now()
        with self.s.db(True) as c:
            c.execute("INSERT INTO oauth_clients VALUES('client',X'00',?,?)",(target,t+240000))
            c.execute("INSERT INTO oauth_grants VALUES('token',?,'client','private-demo','refresh',?)",(target,t+120000))
            c.execute("INSERT INTO oauth_grants VALUES('old',?,'client','past','refresh',?)",(target,t-100))
            c.execute("INSERT INTO oauth_grants VALUES('other','different','client','other','refresh',?)",(t+160000,))
        with patch("webagy.live.status",return_value=dict(available=True,running=False,connected=False,error="private-error")):
            b=self.call("state",work=self.a)["bridge"]
        self.assertEqual(b,dict(available=True,configured=True,running=False,connected=False,expires=t+120000,
                                grants=1,bound=False,last_http=0))

    def test_preflight_and_old_dialog_cannot_authorize(self):
        self.call("access",**self.permit)
        self.assertRaises(Fault,self.call,"access",**self.permit)
        self.assertRaises(Fault,self.call,"access",work=self.a,channel="http",mode="auto",minutes=15)
        self.assertRaises(Fault,self.call,"work-status",work=self.a,epoch=0,checkpoint=self.ca)
        self.assertRaises(Fault,self.call,"work-status",work=self.a,epoch=1,checkpoint=self.cb)
        s=self.call("work-status",work=self.a,epoch=1,checkpoint=self.ca)
        self.assertEqual(s["work"]["mode"],"read")
        self.assertNotIn("summary",s["work"])
        self.assertFalse(s["bridge"]["connected"])
        self.call("access",work=self.a,channel="local",mode="read",minutes=15)
        self.assertRaises(Fault,self.call,"access",**(self.permit|{"epoch":1}))

    def test_explicit_stop_all_http_respects_other_channels_and_oauth(self):
        self.call("access",**self.permit)
        self.s.access(self.b,"stdio","review")
        other=self.s.new_work(self.pid,"Other")
        self.s.access(other,"http","review")
        consent.setup(self.s)
        with self.s.db(True) as c:
            c.execute("INSERT INTO oauth_clients VALUES('client',X'00','audience',?)",(now()+60000,))
            for i,(owner,source) in enumerate(((self.a,"http"),(self.b,"stdio"),(other,"local"))):
                c.execute("INSERT INTO plans VALUES(?,?,0,0,'r','{}','pending',1,?,NULL)",(f"p{i}",owner,source))
                c.execute("INSERT INTO jobs VALUES(?,?,0,0,'syntax','pending',NULL,NULL,1,?,NULL)",(f"j{i}",owner,source))
            c.execute("INSERT INTO receipts VALUES('pending',?,?,0)",(self.a,now()+120000))
        expected={self.a:1,other:1}
        self.assertRaises(Fault,self.call,"revoke-http-work",expected=expected,confirm=False)
        self.assertRaises(Fault,self.call,"revoke-http-work",expected={self.a:1},confirm=True)
        self.assertEqual(self.call("revoke-http-work",expected=expected,confirm=True),2)
        with self.s.db() as c:
            self.assertEqual(work(c,self.b)["access"],"stdio")
            self.assertEqual(work(c,other)["access"],"local")
            self.assertEqual(work(c,self.a)["epoch"],2)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM receipts").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM oauth_clients").fetchone()[0],1)
            for table in ("plans","jobs"):
                self.assertEqual([r[0] for r in c.execute(f"SELECT state FROM {table} ORDER BY id")],
                                 ["expired","pending","pending"])

    def test_delete_rejects_running_calls(self):
        wid=self.a
        running=self.add(wid,state="running",sizes=False)
        name=self.s.state()["projects"][0]["name"]
        self.assertRaises(Fault,self.call,"delete",project=self.pid,name=name)
        with self.s.db(True) as c:
            end(c,running,"done")
        self.call("delete",project=self.pid,name=name)
        self.assertEqual(self.call("ledger",scope="all")["rows"],[])

    def test_pagination_stable_for_same_millisecond_and_newer_work(self):
        with self.s.db(True) as c:
            for i in range(121):
                ident=begin(c,work(c,self.a),"read_file","http","units.py")
                end(c,ident,"ok")
            c.execute("UPDATE calls SET start=?",(now()-10000,))
        page=self.call("ledger",work=self.a)
        self.assertEqual(len(page["rows"]),50)
        self.add(self.a)
        entries=page["rows"]
        while page["before"]:
            page=self.call("ledger",work=self.a,before=page["before"])
            entries.extend(page["rows"])
        self.assertEqual([r["seq"] for r in entries],list(range(121,0,-1)))
        for pos in ([0,"",1],[1,"work",0],[1,"work"],42):
            self.assertRaises(Fault,self.call,"ledger",scope="all",before=pos)

    def test_work_project_filters_and_no_payloads(self):
        second=self.s.new_work(self.pid,"第三条")
        self.add(self.a,detail="src/Rate.PY")
        self.add(self.b,"local",state="failed",sizes=False)
        self.add(second,"stdio",state="running",sizes=False)
        other=self.s.publish_snapshot(Snapshot("另一项目",{"a.py":"pass"},{},4))
        self.add(self.s.new_work(other,"另一条"))
        rows=self.call("ledger",work=self.a,scope="project")["rows"]
        self.assertEqual(len(rows),3)
        self.assertEqual(len(self.call("ledger",scope="all")["rows"]),4)
        self.assertEqual(len(self.call("ledger",work=self.a,query="rate.py")["rows"]),1)
        self.assertEqual(self.call("ledger",work=self.a,query="%")["rows"],[])
        self.assertEqual(self.call("ledger",work=self.a,source="stdio")["rows"],[])
        self.assertEqual(self.call("ledger",scope="all",state="running")["rows"][0]["work"],second)
        self.assertEqual(self.call("ledger",scope="all",state="failed")["rows"][0]["work"],self.b)
        for key in ("private-key-marker","request_key","fingerprint","replay","no-payload","temporary-"):
            self.assertNotIn(key,json.dumps(rows))
        for args in ({"period":"year"},{"scope":"source"},{"state":"closed"},{"source":"network"},{"query":"a"*121}):
            self.assertRaises(Fault,self.call,"ledger",work=self.a,**args)

    def test_test_output_requires_owning_work_and_call(self):
        cid=self.add(self.a)
        with self.s.db(True) as c:
            c.execute("INSERT INTO jobs VALUES('one',?,0,0,'syntax','failed','{}',?,1,'http',0)",(self.a,cid))
        self.assertEqual(self.call("ledger",work=self.a,state="ok")["rows"],[])
        item=self.call("ledger",work=self.a,state="failed")["rows"][0]
        self.assertEqual(item["test_state"],"failed")
        self.assertEqual(self.call("ledger-job",work=self.a,call=cid,job="one")["state"],"failed")
        self.assertRaises(Fault,self.call,"ledger-job",work=self.b,call=cid,job="one")
        self.assertRaises(Fault,self.call,"ledger-job",work=self.a,call="wrong",job="one")

    def test_meter_grouping_period_history_and_missing(self):
        self.add(self.a,age=6*3600000)
        self.add(self.a,age=8*86400000,sizes=False)
        self.add(self.b,name="workspace_snapshot")
        self.add(self.a,"local",sizes=False)
        recent=self.call("meter",period="5h",work=self.a)
        self.assertEqual(recent["recent"],[])
        self.assertEqual(recent["tools"][0]["op"],"workspace_snapshot")
        daily=self.call("meter",period="24h",work=self.a)
        self.assertEqual(sum(row["chars"] for row in daily["rows"]),80)
        self.assertEqual(len(self.call("meter",period="7d",work=self.a)["tools"]),2)
        total=self.call("meter",work=self.a)
        self.assertEqual(sum(row["metered"] for row in total["rows"]),2)
        self.assertEqual(sum(row["calls"] for row in total["rows"]),3)
        rows=self.call("state",work=self.a)["calls"]
        self.assertEqual([r["chars"] for r in rows],[40,None,None])
        self.assertEqual(self.call("history",work=self.a,before=3),rows[:2])
