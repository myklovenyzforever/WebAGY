"""Synthetic ordinary WebAGY messages, real v4 ASGI requests, no task aliases."""
import asyncio
import unittest
from unittest.mock import patch
from . import test_execution_guard as eg,test_turn_trace as chat
from .support import Fixture
from .test_history_bin import erase
from webagy import native,disk_history,env_run,chat_mirror,observed
from webagy.guard import Fault
from webagy.store import Store,now


def interval(i,route,text,start=None,*,nonce=None,end=False,edge=None,anchor=-1,refs=None,**extra):
    stamp=now()
    return chat.message(i,route,refs or [],[[0]] if refs else [],observation=dict(
        start=start or stamp,edge=edge or stamp,nonce=nonce or ("%032x"%i),text=text,
        end=end,anchor=anchor),**extra)


class Ordinary(Fixture,unittest.IsolatedAsyncioTestCase):
    asyncSetUp=eg.Gateway.asyncSetUp
    invoke=eg.Gateway.invoke
    servers=eg.Gateway.servers
    connect=eg.Gateway.connect
    request=eg.Gateway.request
    enable=eg.Gateway.enable

    def start(self):
        self.enable()
        root=self.app.files.fixture/"S"/"twin"
        root.mkdir()
        for name in ["clock.py","rank.ts","source.py"]:
            (root/name).write_text("# demo\n",encoding="utf8")
        return root

    def expect(self,na,nb,unassigned):
        a,b=[chat.view(self.s,k) for k in (chat.A,chat.B)]
        index=disk_history.Index(self.s)
        summary=index.view({})
        self.assertEqual((a["count"],b["count"],summary["unlinked"]),(na,nb,unassigned))
        self.assertFalse({r["seq"] for r in a["rows"]}&{r["seq"] for r in b["rows"]})
        self.assertEqual(summary["total"],na+nb+unassigned)
        return a,b

    async def test_normal_two_tabs_74_calls_same_project_disjoint_files_and_no_receipts(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            t=now()-1
            left=interval(1,chat.A,"@WebAGY 核对 clock.py 的时间单位。",t)
            right=interval(2,chat.B,"@WebAGY 检查 rank.ts 的候选排序。",t)
            native.handle(self.s,left)
            for _ in range(37):
                await asyncio.gather(*(self.request(auth,"file_info",path="S:/twin/"+path)
                                       for path in ["clock.py","rank.ts"]))
            right["at"]=now()
            right["observation"].update(end=True,edge=now())
            native.handle(self.s,right)
            a,b=self.expect(37,37,0)
            for page,name in ((a,"clock.py"),(b,"rank.ts")):
                self.assertTrue(all(r["paths"][0].endswith(name) and r["estimate"]=="target"
                                    and not r["manual"] and r["roundSource"]=="activity" for r in page["rows"]))
                self.assertIn(name,page["questions"][1])
                self.assertEqual(page["chat"]["estimatedGroups"],1)
            self.assertEqual(chat.view(Store(self.home),chat.A)["count"],37)
            with self.s.db() as c:
                data=chat_mirror.load(c)[1]
                self.assertTrue(all(not ch["refs"] and not ch.get("local") for ch in data["chats"]))
                self.assertNotIn(b"clock.py",bytes(c.execute("SELECT body FROM observed_turns LIMIT 1").fetchone()[0]))
            status=native.handle(self.s,{"type":"mirror-status","profile":chat.PROFILE})
            self.assertEqual((status["estimated"],status["calls"]),(37,0))

    async def test_identical_chats_lose_an_initial_single_guess_when_second_tab_arrives_late(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            t=now()-1
            q="@WebAGY 检查 S:/twin/clock.py 的时间戳。"
            native.handle(self.s,interval(1,chat.A,q,t))
            r=await self.request(auth,"file_info",path="S:/twin/clock.py")
            self.expect(1,0,0)
            native.handle(self.s,interval(2,chat.B,q,t))
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            self.expect(0,0,2)
            native.handle(self.s,chat.message(3,chat.B,[r["webagy_receipt"]],[[0]],questions=["实际核对"]))
            a,b=self.expect(0,1,1)
            self.assertEqual(b["rows"][0]["roundSource"],"reply")
            self.assertEqual(b["questions"][1],"实际核对")
            self.assertFalse(b["rows"][0]["estimate"])

    async def test_ordinary_same_directory_distinct_tools_and_unaddressed_shared_call(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            t=now()-1
            native.handle(self.s,interval(1,chat.A,"@WebAGY 请列出可访问的磁盘",t))
            native.handle(self.s,interval(2,chat.B,"@WebAGY 只检查开发环境",t))
            with patch.object(eg.rt,"versions",return_value={"limits":{}}):
                for _ in range(2):
                    await self.request(auth,"list_drives")
                    await self.request(auth,"inspect_dev_environment")
            await self.request(auth,"file_info",path="S:/twin/source.py")
            a,b=self.expect(2,2,1)
            self.assertEqual({i["op"] for i in a["rows"]},{"list_drives"})
            self.assertEqual({i["op"] for i in b["rows"]},{"inspect_dev_environment"})

    async def test_poll_uses_exact_request_handle_and_shared_test_runs_once(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            t=now()-1
            native.handle(self.s,interval(1,chat.A,"@WebAGY 跑 pytest",t))
            with patch.object(env_run.Project,"run",return_value=eg.REPORT) as launched:
                result=await self.request(auth,"run_pytest",directory="S:/twin")
                await self.request(auth,"get_development_result",operation_id=result["operation_id"])
                a,b=self.expect(2,0,0)
                self.assertEqual(a["rows"][1]["estimate"],"job")
                native.handle(self.s,interval(2,chat.B,"@WebAGY 跑 pytest",t))
                other=await self.request(auth,"run_pytest",directory="S:/twin")
                self.assertTrue(other["replayed"])
                await self.request(auth,"get_development_result",operation_id=other["operation_id"])
                self.expect(0,0,4)
                self.assertEqual(launched.call_count,1)
                self.assertNotEqual(result["operation_id"],other["operation_id"])

    async def test_two_distinct_turns_same_chat_and_filter_use_their_own_excerpt(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            t=now()-2
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            native.handle(self.s,interval(1,chat.A,"@WebAGY 查 clock.py",t,end=True))
            await asyncio.sleep(.012)
            native.handle(self.s,interval(2,chat.A,"@WebAGY 再看 rank.ts"))
            await self.request(auth,"file_info",path="S:/twin/rank.ts")
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            a,b=self.expect(2,0,1)
            self.assertEqual(a["chat"]["turns"],2)
            self.assertIn("再看",a["questions"][2])
            part=disk_history.Index(self.s).view({"group":a["key"],"query":"再看"})
            self.assertEqual(part["page"]["matches"],1)

    async def test_explicit_chain_joins_one_reply_and_does_not_duplicate_or_capture_neighbors(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            t=now()-1
            r=await self.request(auth,"file_info",path="S:/twin/clock.py")
            await self.request(auth,"list_drives",r["webagy_receipt"])
            await self.request(auth,"list_directory",path="S:/twin")
            native.handle(self.s,interval(1,chat.A,"@WebAGY 检查 clock.py",t,end=True,
                refs=[r["webagy_receipt"]],anchor=0))
            a,b=self.expect(2,0,1)
            self.assertEqual(a["chat"]["turns"],1)
            self.assertEqual(a["rows"][1]["estimate"],"chain")
            self.assertFalse(a["rows"][0]["estimate"])

    async def test_dismiss_is_local_reversible_by_exact_receipt_and_not_deletion(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            native.handle(self.s,interval(1,chat.A,"@WebAGY 核对 clock.py"))
            r=await self.request(auth,"file_info",path="S:/twin/clock.py")
            a,b=self.expect(1,0,0)
            row=a["rows"][0]
            args=dict(key=a["key"],seq=row["seq"],at=row["at"],whole=True)
            with self.assertRaises(Fault):self.c.handle("history-dismiss",args|{"at":row["at"]+1})
            self.assertEqual(self.c.handle("history-dismiss",args),1)
            self.expect(0,0,1)
            native.handle(self.s,chat.message(2,chat.A,[r["webagy_receipt"]],[[0]]))
            a,b=self.expect(1,0,0)
            self.assertEqual(a["rows"][0]["roundSource"],"reply")
            self.assertEqual(self.c.handle("history-bin",{}),[])

    async def test_dismiss_does_not_erase_overlapping_second_chat_or_adopt_future_calls(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            t=now()-1
            for i,key,name in [(1,chat.A,"clock.py"),(2,chat.B,"rank.ts")]:
                native.handle(self.s,interval(i,key,"@WebAGY 查 "+name,t))
                await self.request(auth,"file_info",path="S:/twin/"+name)
            a,b=self.expect(1,1,0)
            row=a["rows"][0]
            self.assertEqual(self.c.handle("history-dismiss",dict(key=a["key"],seq=row["seq"],at=row["at"],whole=True)),1)
            self.expect(0,1,1)
            native.handle(self.s,interval(3,chat.A,"@WebAGY 查 clock.py",t,nonce="%032x"%1,end=True))
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            self.expect(0,1,2)
            self.c.handle("forget-questions",dict(confirmed=True))
            with self.s.db() as c:self.assertEqual(c.execute("SELECT count(body) FROM observed_turns").fetchone()[0],0)

    async def test_untrusted_clock_no_preceding_request_no_time_only_no_cross_scope(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            await asyncio.sleep(.012)
            native.handle(self.s,interval(1,chat.A,"@WebAGY 请做一下"))
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            self.expect(0,0,2)
            native.handle(self.s,interval(2,chat.B,"@WebAGY 请检查 clock.py"))
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            self.expect(0,0,3)
            with self.assertRaises(Fault):
                native.handle(self.s,interval(3,chat.A,"@WebAGY 读文件",now()+5000))
            bad=interval(3,chat.A,"@WebAGY 查文件",now()-50000)
            native.handle(self.s,bad)
            with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM observed_turns").fetchone()[0],2)

    async def test_duplicate_nonce_is_not_transferable_same_text_no_new_assignment(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            t=now()-1
            native.handle(self.s,interval(1,chat.A,"@WebAGY 检查 clock.py",t,nonce="1"*32))
            native.handle(self.s,interval(2,chat.B,"@WebAGY 检查 rank.ts",t,nonce="1"*32))
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            await self.request(auth,"file_info",path="S:/twin/rank.ts")
            self.expect(1,0,1)

    async def test_clear_questions_forgets_encrypted_hint_and_preserves_journal(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            native.handle(self.s,interval(1,chat.A,"@WebAGY 检查 clock.py",items=None,partial=True))
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            self.assertEqual(chat.view(self.s,chat.A)["count"],1)
            self.c.handle("forget-questions",dict(confirmed=True))
            self.assertEqual(chat.view(self.s,chat.A)["count"],0)
            self.assertEqual(disk_history.Index(self.s).view({})["unlinked"],1)
            with self.s.db() as c:self.assertEqual(c.execute("SELECT count(body) FROM observed_turns").fetchone()[0],0)

    async def test_side_removal_ignores_unverified_calls_and_keeps_other_competing_owners_blocked(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            t=now()-1
            for i,k in enumerate([chat.A,chat.B],1):
                native.handle(self.s,interval(i,k,"@WebAGY 查看 clock.py",t))
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            self.expect(0,0,1)
            ref=erase(self.c,"c"+chat.A[:32])
            self.c.handle("history-purge",ref)
            self.assertEqual(chat.view(self.s,chat.B)["count"],0)
            self.assertEqual(disk_history.Index(self.s).view({})["unlinked"],1)

    async def test_alias_like_marker_or_secret_never_becomes_a_question(self):
        async with self.servers():
            await self.connect()
            self.start()
            for i,q in enumerate(["@WebAGY password=synthetic", "@WebAGY WAG-"+"0"*20+":/clock.py"],1):
                native.handle(self.s,interval(i,chat.A,q))
            with self.s.db() as c:self.assertFalse(c.execute("SELECT 1 FROM observed_turns").fetchone())

    async def test_projection_cache_is_display_only_and_an_erasure_or_new_event_invalidates_it(self):
        async with self.servers():
            auth=await self.connect()
            self.start()
            native.handle(self.s,interval(1,chat.A,"@WebAGY 查看 clock.py"))
            await self.request(auth,"file_info",path="S:/twin/clock.py")
            idx=disk_history.Index(self.s)
            with patch.object(observed,"_project",wraps=observed._project) as actual:
                self.assertEqual(idx.view({})["estimated"],1)
                self.assertEqual(idx.view({})["estimated"],1)
                self.assertEqual(actual.call_count,1)
                self.assertNotIn("@WebAGY",repr(idx.overlay))
                await self.request(auth,"file_info",path="S:/twin/clock.py")
                self.assertEqual(idx.view({})["estimated"],2)
                self.assertEqual(actual.call_count,2)
                self.c.handle("forget-questions",dict(confirmed=True))
                self.assertEqual(idx.view({})["estimated"],0)

    def test_only_positive_named_actions_and_chinese_file_targets(self):
        cases=[
            ("只看 S:/twin/model 的文件列表","run_pytest",["S:/twin/model"],False),
            ("不要调用 list_drives","list_drives",[],False),
            ("请帮我核对「进料浓度.csv」","file_info",["S:/twin/进料浓度.csv"],True),
            ("请核对 S:/twin/时钟.py，不要修改","edit_text",["S:/twin/时钟.py"],False),
            ("不要运行 pytest，只阅读源码","run_pytest",[],False),
            ("请跑 pytest 核对计算结果","run_pytest",["S:/twin"],True),
            ("查看 test_curve.py","run_pytest",["S:/twin"],False)]
        for text,op,paths,ok in cases:
            with self.subTest(text=text):self.assertEqual(bool(observed._evidence(observed._query(text),op,paths)),ok)

    def test_windows_targets_respect_component_boundaries(self):
        for prompt,path in [("clock.py","baClock.py"),("S:/twin","twins/x.py"),("T:/twin/clock.py","twin/clock.py"),
                            ("S:/twin/clock.py","twin/clock.py.bak")]:
            self.assertFalse(observed._evidence(observed._query(prompt),"read_file",["S:/"+path]))
