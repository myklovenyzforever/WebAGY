"""Synthetic test only. No browser, actual grant or network used."""
import asyncio
import json
import unittest
from unittest.mock import patch
from . import test_computer as files
from .test_mcp import call,LIST,INIT
from .support import Fixture
from webagy import native,computer,chat_mirror,turn_trace
from webagy.disk_history import Index
from webagy.store import Store,now,uid
from webagy.guard import Fault


A="a"*64
B="b"*64
PROFILE="d"*64
ROWS=[[A,"相同标题"],[B,"相同标题"]]


def message(i,active,receipts,turns,items=ROWS,**more):
    return dict(type="sidebar",profile=PROFILE,seq=i,at=now(),items=items,active=active,
                receipts=receipts,turns=turns,partial=False)|more


def view(store,route):
    return Index(store).view({"group":"c"+route[:32],"oldest":True})["page"]


class ReceiptHTTP(Fixture,unittest.IsolatedAsyncioTestCase):
    asyncSetUp=files.HttpFiles.asyncSetUp
    invoke=files.HttpFiles.invoke
    servers=files.HttpFiles.servers
    connect=files.HttpFiles.connect
    grant=files.HttpFiles.grant

    async def request(self,auth,op,prev="",error=False,**args):
        if prev:args["after_receipt"]=prev
        reply=await self.invoke(auth,call(op,**args))
        self.assertEqual(reply["isError"],error)
        return json.loads(reply["content"][0]["text"])

    async def test_59_calls_interleaved_two_same_project_chats_two_turns(self):
        async with self.servers():
            auth=await self.connect()
            self.grant()
            init=await self.invoke(auth,INIT)
            self.assertIn("after_receipt",init["instructions"])
            tools=(await self.invoke(auth,LIST))["tools"]
            self.assertEqual(len(tools),48)
            self.assertTrue(all("after_receipt" in t["inputSchema"]["properties"] and
                "after_receipt" not in t["inputSchema"].get("required",[]) for t in tools))
            tickets=["","",""]
            expected=[set(),set(),set()]
            # Indistinguishable directory, same grant, interleaved within a second.
            for lane in [0,1]*15+[2,1]*10+[2]*9:
                r=await self.request(auth,"list_directory",tickets[lane],path="S:/")
                self.assertEqual(r["linked_previous"],bool(tickets[lane]))
                tickets[lane]=r["webagy_receipt"]
                with self.s.db() as c:
                    seq=c.execute("SELECT rowid FROM disk_ops ORDER BY rowid DESC LIMIT 1").fetchone()[0]
                expected[lane].add(seq)
            native.handle(self.s,message(1,B,[tickets[1]],[[0]]))
            native.handle(self.s,message(2,A,[tickets[0],tickets[2]],[[0],[1]]))
            s=Store(self.home)
            index=Index(s)
            self.assertEqual(index.view({})["unlinked"],0)
            self.assertEqual(index.view({})["total"],59)
            a,b=view(s,A),view(s,B)
            self.assertEqual([a["chat"]["turns"],b["chat"]["turns"]],[2,1])
            self.assertEqual({r["seq"] for r in a["rows"] if r["round"]==1},expected[0])
            self.assertEqual({r["seq"] for r in a["rows"] if r["round"]==2},expected[2])
            self.assertEqual({r["seq"] for r in b["rows"]},expected[1])
            self.assertNotIn("wa_",json.dumps(a))
            self.assertNotIn("entry_",json.dumps(b))
            result=native.handle(s,dict(type="mirror-status",profile=PROFILE))
            self.assertEqual((result["status"],result["count"],result["turns"],result["calls"]),("verified",2,2,34))
            self.assertNotIn("相同",str(result))
            # Previously seen chains cannot be inadvertently resumed on the next turn.
            r=await self.request(auth,"list_directory",tickets[0],path="S:/")
            self.assertFalse(r["linked_previous"])
            self.assertEqual(index.view({})["unlinked"],1)
            self.assertEqual(index.view({"group":"unlinked"})["page"]["count"],1)

    async def test_old_client_polls_errors_and_retries_get_one_row_per_request(self):
        async with self.servers():
            auth=await self.connect()
            self.grant()
            change=dict(path="S:/good.txt",text="tiny",request_key="file-1234")
            a=await self.request(auth,"create_file",**change)
            b=await self.request(auth,"create_file",a["webagy_receipt"],**change)
            self.assertTrue(b["replayed"])
            self.assertNotEqual(a["operation_id"],b["operation_id"])
            self.assertFalse(b["executed"])
            c=await self.request(auth,"get_development_result",b["webagy_receipt"],True,operation_id=a["operation_id"])
            d=await self.request(auth,"read_disk_file",c["webagy_receipt"],path=change["path"])
            self.assertEqual(d["text"],"tiny")
            self.s.access(self.a,"http","read")
            e=await self.request(auth,"resume_work",d["webagy_receipt"],work_ref=self.a)
            native.handle(self.s,message(1,A,[e["webagy_receipt"],a["operation_id"]],[[0,1]]))
            page=view(self.s,A)
            self.assertEqual(page["count"],5)
            self.assertEqual(page["chat"]["turns"],1)
            self.assertEqual(page["problems"],1)
            self.assertEqual(sum(r["details"].get("request")=="replay" for r in page["rows"]),1)
            with self.s.db() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM disk_ops WHERE op='create_file'").fetchone()[0],1)
                traces=[tuple(row) for row in c.execute("SELECT * FROM bridge_calls")]
                self.assertNotIn("tiny",str(traces))
                self.assertNotIn("good.txt",str(traces))
                self.assertNotIn("file-1234",str(traces))
                self.assertNotIn(self.a,str(traces))

    async def test_concurrent_read_tasks_have_independent_journal_ids_even_with_equal_rpc_id(self):
        async with self.servers():
            auth=await self.connect()
            self.grant()
            responses=await asyncio.gather(*(self.request(auth,"list_directory",path=p) for p in ("S:/","R:/")))
            for n,route in enumerate((A,B)):
                native.handle(self.s,message(n+1,route,[responses[n]["webagy_receipt"]],[[0]]))
                self.assertEqual(view(self.s,route)["rows"][0]["paths"],[("S:/","R:/")[n]])

    async def test_journal_failure_does_not_retry_or_convert_a_successful_write_to_error(self):
        async with self.servers():
            auth=await self.connect()
            self.grant()
            with patch.object(turn_trace,"record",side_effect=RuntimeError("unavailable")):
                x=await self.request(auth,"create_file",path="S:/x.txt",text="1",request_key="receipt-123")
            self.assertEqual(x["state"],"applied")
            self.assertNotIn("webagy_receipt",x)
            self.assertEqual(Index(self.s).view({})["total"],1)


class RoundEvidence(Fixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        computer.FileStore(self.s)

    def add(self):
        with self.s.db(True) as c:
            return computer._audit(c,"read_file","done",["S:/same/data.csv"])

    def test_both_profiles_quarantine_and_removed_chat_cannot_reassign(self):
        item=self.add()
        native.handle(self.s,message(1,A,[item],[[0]]))
        native.handle(self.s,message(2,B,[item],[[0]],items=[ROWS[1]]))
        self.assertEqual(view(self.s,B)["count"],0)
        native.handle(self.s,message(3,B,[item],[[0]]))
        self.assertEqual(Index(self.s).view({})["mirror"]["conflicts"],1)
        self.assertEqual(view(self.s,A)["count"],0)
        self.assertEqual(native.handle(self.s,dict(type="mirror-status",profile="e"*64)),{"status":"other-profile"})
        chat_mirror.clear(self.s)
        self.assertEqual(native.handle(self.s,dict(type="mirror-status",profile=PROFILE)),{"status":"unconfirmed"})

    def test_streaming_duplicates_same_reply_multiple_replies_and_partial_navigation(self):
        a,b,c,d=(self.add() for _ in range(4))
        native.handle(self.s,message(1,A,[a],[[0]]))
        native.handle(self.s,message(2,A,[a,b],[[0,1]],items=[ROWS[0]],partial=True))
        self.assertEqual(len(Index(self.s).view({})["mirror"]["chats"]),2)
        native.handle(self.s,message(3,A,[a,b,c,d],[[0,1],[1,2,3]]))
        native.handle(self.s,message(4,A,[c,d],[[0,1]]))
        page=view(self.s,A)
        self.assertEqual([r["round"] for r in page["rows"]],[1,0,2,2])
        self.assertEqual(page["chat"]["placed"],3)
        self.assertEqual(page["count"],4)
        native.handle(self.s,message(5,A,[a],[[0]],items=[ROWS[0]]))
        self.assertEqual(len(Index(self.s).view({})["mirror"]["chats"]),1)

    def test_exact_input_scope_limits_and_no_partial_clearing(self):
        r=self.add()
        for change in (dict(turns=[[1]]),dict(turns=[[False]]),dict(turns=[[0,0]]),dict(turns=[]),
                       dict(partial=1),dict(text="no"),dict(receipts=["wa_x"]),dict(turns=[["raw text"]])):
            with self.assertRaises(Fault):native.handle(self.s,message(1,A,[r],[[0]])|change)
        with self.assertRaises(Fault):native.handle(self.s,message(1,"",[],[],items=[],partial=True))
        self.assertFalse(Index(self.s).view({})["mirror"]["verified"])

    def test_receipt_is_not_authority_and_never_links_another_grant(self):
        x=turn_trace.record(self.s,"one","test",now(),"",{},"ok")["webagy_receipt"]
        y=turn_trace.record(self.s,"two","test",now(),x,{},"ok")
        self.assertFalse(y["linked_previous"])
        native.handle(self.s,message(1,A,[y["webagy_receipt"]],[[0]]))
        self.assertEqual(view(self.s,A)["count"],1)
        self.assertEqual(self.s.state()["route"],"")
