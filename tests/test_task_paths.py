"""v4 HTTP + desktop + native mirror, on two synthetic chats over the same folder."""
import asyncio
import unittest
from unittest.mock import patch
from . import test_execution_guard as eg, test_turn_trace as chat
from .support import Fixture
from .test_history_bin import erase
from webagy import env_run, native, disk_history, task_paths, computer
from webagy.guard import Fault
from webagy.store import Store, now


def marker(path):
    return "wgt_"+path[4:24]


class TaskPaths(Fixture,unittest.IsolatedAsyncioTestCase):
    asyncSetUp=eg.Gateway.asyncSetUp
    invoke=eg.Gateway.invoke
    servers=eg.Gateway.servers
    connect=eg.Gateway.connect
    request=eg.Gateway.request
    enable=eg.Gateway.enable

    def start(self):
        self.enable()
        self.root=self.app.files.fixture/"S"/"twin"
        self.root.mkdir()
        (self.root/"calc.py").write_text("value = 2\n")
        return [self.c.handle("files-task-path",{"folder":"S:/twin"})["path"] for _ in range(2)]

    def observe(self,n,who,path,**more):
        payload=chat.message(n,who,[marker(path)],[[0]],**more)
        self.assertEqual(native.handle(self.s,payload)["status"],"mirrored")

    def check(self,count_a,count_b,count_extra=0):
        a,b=[chat.view(self.s,key) for key in (chat.A,chat.B)]
        self.assertEqual((a["count"],b["count"]),(count_a,count_b))
        self.assertEqual(disk_history.Index(self.s).view({})["unlinked"],count_extra)
        self.assertFalse({r["seq"] for r in a["rows"]}&{r["seq"] for r in b["rows"]})
        return a,b

    async def test_partial_task_without_navigation_needs_real_path_and_preserves_other_chats(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            await self.request(auth,"read_disk_file",path=x+"calc.py")
            await self.request(auth,"list_directory",path=y)
            self.observe(1,chat.A,x,items=[chat.ROWS[0]])
            invalid=chat.message(2,chat.B,["wgt_"+"0"*20],[[0]],items=None,partial=True)
            self.assertEqual(native.handle(self.s,invalid)["status"],"need-sidebar")
            self.observe(3,chat.B,y,items=None,partial=True,questions=["材料筛选"])
            a,b=self.check(1,1)
            self.assertIn("待同步",b["chat"]["title"])
            self.assertEqual(b["questions"][1],"材料筛选")
            self.observe(4,chat.B,y)
            self.assertEqual(self.check(1,1)[1]["chat"]["title"],"相同标题")

    async def test_user_side_only_early_and_late_without_any_answer_receipt(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            self.assertNotEqual(x,y)
            self.observe(1,chat.A,x,questions=["用 "+x+" 核对"])
            a=await self.request(auth,"list_directory",path=x)
            self.assertEqual(a["entries"][0]["path"],x+"calc.py")
            await self.request(auth,"read_disk_file",path=y+"calc.py")
            await self.request(auth,"file_info",path=x+"calc.py")
            await self.request(auth,"list_directory",path="S:/twin")
            self.check(2,0,2)
            self.observe(2,chat.B,y)
            a,b=self.check(2,1,1)
            self.assertEqual(a["questions"][1],"用 [任务路径]/ 核对")
            self.assertFalse(b["questions"])
            self.assertTrue(all(r["taskPath"] and r["round"]==1 for r in a["rows"]+b["rows"]))
            self.assertEqual(a["chat"]["taskCalls"],2)
            self.assertEqual(chat.view(Store(self.home),chat.A)["count"],2)
            self.c.handle("forget-questions",{"confirmed":True})
            self.assertFalse(chat.view(self.s,chat.A)["questions"])
            self.assertNotIn(x,repr(a))

    async def test_same_physical_write_distinct_requests_one_backup(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            results=await asyncio.gather(*(self.request(auth,"create_file",path=p+"out.txt",text="one",request_key=k)
                                         for p,k in [(x,"task-a"),(y,"task-b")]))
            self.assertEqual(sum(bool(r.get("replayed")) for r in results),1)
            self.assertEqual(computer.status(self.app.files)["backups"],1)
            self.assertEqual((self.root/"out.txt").read_text(),"one")
            self.observe(1,chat.B,y)
            self.observe(2,chat.A,x)
            a,b=self.check(1,1)
            self.assertEqual({page["rows"][0]["kind"] for page in (a,b)},{"change","reuse"})

    async def test_real_request_handle_only_replay_poll_does_not_follow_original(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            self.observe(1,chat.A,x)
            self.observe(2,chat.B,y)
            with patch.object(env_run.Project,"run",return_value=eg.REPORT) as launched:
                left,right=[await self.request(auth,"run_pytest",directory=p) for p in (x,y)]
                self.assertTrue(right["replayed"])
                self.assertNotEqual(left["operation_id"],right["operation_id"])
                for r in (right,left,right):
                    await self.request(auth,"get_development_result",operation_id=r["operation_id"])
                self.assertEqual(launched.call_count,1)
            self.check(2,3)
            self.assertEqual(disk_history.Index(self.s).view({})["mirror"]["conflicts"],0)

    async def test_reused_user_marker_two_chats_closes_mapping_and_withholds_all(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            await self.request(auth,"list_directory",path=x)
            self.observe(1,chat.A,x)
            self.check(1,0)
            self.observe(2,chat.B,x)
            self.check(0,0,1)
            await self.request(auth,"list_directory",path=x,error=True)
            self.observe(3,chat.B,y)
            await self.request(auth,"list_directory",path=y)
            self.check(0,1,2)

    async def test_explicit_cross_chat_receipt_is_not_a_bridge(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            a=await self.request(auth,"list_directory",path=x)
            b=await self.request(auth,"list_directory",a["webagy_receipt"],path=y)
            self.assertFalse(b["linked_previous"])
            self.observe(1,chat.A,x)
            self.observe(2,chat.B,y)
            self.check(1,1)
            native.handle(self.s,chat.message(3,chat.B,[a["webagy_receipt"]],[[0]]))
            self.check(0,1,1)

    async def test_untrusted_paths_wrong_scope_combined_and_expired(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            for bad in ["../","/X","D:/out","a:stream","a\\..\\","nul.txt",".git/config"]:
                await self.request(auth,"file_info",path=x+bad,error=True)
            await self.request(auth,"list_directory",path="WAG-"+"0"*20+":/",error=True)
            await self.request(auth,"list_directory",path=x,work_ref="wrong",error=True)
            for target in [y+"out.txt","S:/other.txt"]:
                await self.request(auth,"copy_file",path=x+"calc.py",destination=target,
                                  version="0"*64,request_key="copy-other",error=True)
            with self.s.db(True) as c:c.execute("UPDATE task_paths SET expires=?",(now()-1,))
            await self.request(auth,"read_disk_file",path=x+"calc.py",error=True)
            self.assertFalse((self.root/"out.txt").exists())
            self.assertFalse((self.root.parent/"other.txt").exists())
            self.assertFalse(task_paths.PREFIX.fullmatch("E:/normal"))

    async def test_replaced_directory_and_withdrawn_permission(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            backup=self.root.with_name("other")
            self.root.rename(backup)
            self.root.mkdir()
            await self.request(auth,"list_directory",path=x,error=True)
            self.root.rmdir()
            backup.rename(self.root)
            self.c.handle("files-stop",{"confirm":True})
            await self.request(auth,"list_directory",path=y,error=True)
            with self.assertRaises(Fault):self.c.handle("files-task-path",{"folder":"S:/twin"})

    async def test_no_root_change_close_alias_does_not_change_real_drive(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            empty=self.root/"empty"
            empty.mkdir()
            z=self.c.handle("files-task-path",{"folder":"S:/twin/empty"})["path"]
            await self.request(auth,"remove_empty_folder",path=z,request_key="no-root",error=True)
            self.assertTrue(empty.is_dir())
            with self.assertRaises(Fault):self.c.handle("files-close-task-paths",{"confirm":False})
            self.assertEqual(self.c.handle("files-close-task-paths",{"confirm":True}),3)
            await self.request(auth,"list_directory",path=y,error=True)
            await self.request(auth,"list_directory",path="S:/twin")
            with self.assertRaises(Fault):self.c.handle("files-task-path",{"folder":"S:/"})

    async def test_archive_restore_and_erase_one_group(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            self.observe(1,chat.A,x,questions=["只核对合成数据"])
            self.observe(2,chat.B,y)
            for name in (x,y):await self.request(auth,"list_directory",path=name)
            self.check(1,1)
            target=erase(self.c,"c"+chat.A[:32])
            self.assertEqual(chat.view(self.s,chat.B)["count"],1)
            self.c.handle("history-restore",target)
            self.check(1,1)
            erase(self.c,"c"+chat.A[:32])
            self.c.handle("history-empty",dict(check=self.c.handle("history-overview",{})["check"],confirm=True))
            await self.request(auth,"list_directory",path=x,error=True)
            await self.request(auth,"list_directory",path=y)
            self.assertEqual(chat.view(self.s,chat.B)["count"],2)
            with self.s.db() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM task_paths WHERE question IS NOT NULL").fetchone()[0],0)

    async def test_explicit_directoryless_chain_before_and_after_label(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            self.observe(1,chat.A,x)
            self.observe(2,chat.B,y)
            a,b=await asyncio.gather(*(self.request(auth,"list_drives") for _ in range(2)))
            self.check(0,0,2)
            x1=await self.request(auth,"file_info",a["webagy_receipt"],path=x+"calc.py")
            await self.request(auth,"file_info",b["webagy_receipt"],path=y+"calc.py")
            self.check(2,2)
            await self.request(auth,"list_drives",x1["webagy_receipt"])
            await self.request(auth,"list_drives")
            self.check(3,2,1)

    async def test_fully_occupied_execution_pool_recognises_replay_before_accepting_new_jobs(self):
        from webagy import local_tests
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            with patch.object(env_run.Project,"run",return_value=eg.REPORT) as launched:
                await self.request(auth,"run_pytest",directory=x)
                with local_tests.SLOTS,local_tests.SLOTS:
                    dupe=await self.request(auth,"run_pytest",directory=y)
                    self.assertTrue(dupe["replayed"])
                    (self.root/"calc.py").write_text("value=3")
                    result=await self.request(auth,"run_pytest",directory=x,error=True)
                    self.assertEqual(result["error"],"BUSY")
                ok=await self.request(auth,"run_pytest",directory=x)
                self.assertFalse(ok.get("replayed"))
                self.assertEqual(launched.call_count,2)

    async def test_confirmed_handoff_keeps_the_separate_original_and_exact_continuation(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            await self.request(auth,"list_directory",path=x)
            raw=await self.request(auth,"read_disk_file",path=y+"calc.py")
            continued=await self.request(auth,"file_info",path=y+"calc.py")
            self.observe(1,chat.A,x)
            # Task B was continued inside A; only the second leg has a proof.
            native.handle(self.s,chat.message(2,chat.A,[marker(y),continued["webagy_receipt"]],[[0,1]],
                                             questions=["续做 B"]))
            a,_=self.check(3,0)
            partial=next(r for r in a["rows"] if r["op"]=="read_file")
            find=lambda r:dict(seq=r["seq"],at=r["at"])
            args=find(partial)
            pinned=next(r for r in a["rows"] if r["op"]=="file_info")
            with self.assertRaises(Fault):self.c.handle("history-task-targets",find(pinned))
            p=self.c.handle("history-task-targets",args)
            self.assertEqual((p["count"],p["verified"]),(1,1))
            dest="c"+chat.B[:32]
            confirm=dict(**args,target=dest,confirm=True,check=p["check"])
            with self.assertRaises(Fault):self.c.handle("history-task-file",confirm|{"confirm":False})
            self.c.handle("history-task-file",confirm)
            a,b=self.check(2,1)
            self.assertEqual(b["rows"][0]["seq"],partial["seq"])
            self.assertTrue(b["rows"][0]["manual"])
            self.assertFalse(b["questions"])
            self.assertIn("续做 B",a["questions"].values())
            self.assertEqual(b["chat"]["turns"],1)
            # A later visible task marker in the original conversation must not
            # erase the separate receipt evidence from the other conversation.
            self.observe(3,chat.B,y)
            self.check(2,1)
            self.c.handle("history-unfile",{"key":dest,"refs":[[args["seq"],args["at"]]],"confirm":True})
            self.check(2,0,1)
            native.handle(self.s,chat.message(4,chat.B,[raw["webagy_receipt"]],[[0]]))
            a,b=self.check(2,1)
            self.assertFalse(b["rows"][0]["manual"])

    async def test_handoff_checks_revisions_and_prioritizes_late_reply(self):
        async with self.servers():
            auth=await self.connect()
            x,y=self.start()
            first=await self.request(auth,"list_directory",path=x)
            self.observe(1,chat.A,x)
            a,b=self.check(1,0)
            args={k:a["rows"][0][k] for k in ["seq","at"]}
            preview=lambda:self.c.handle("history-task-targets",args)
            apply=lambda p:self.c.handle("history-task-file",dict(**args,confirm=True,check=p["check"],target=b["key"]))
            p=preview()
            await self.request(auth,"read_disk_file",path=x+"calc.py")
            with self.assertRaises(Fault):apply(p)
            self.check(2,0)
            self.observe(2,chat.B,x)
            self.check(0,0,2)
            apply(preview())
            self.check(0,2)
            native.handle(self.s,chat.message(3,chat.A,[first["webagy_receipt"]],[[0]]))
            a,b=self.check(1,1)
            self.assertFalse(a["rows"][0]["manual"])
            self.assertTrue(b["rows"][0]["manual"])

    async def test_restored_handoff_cannot_reclaim_a_newer_local_assignment(self):
        async with self.servers():
            auth=await self.connect()
            x,_=self.start()
            await self.request(auth,"read_disk_file",path=x+"calc.py")
            self.observe(1,chat.A,x)
            a,b=self.check(1,0)
            args={k:a["rows"][0][k] for k in ("seq","at")}
            def file_to(target):
                p=self.c.handle("history-task-targets",args)
                self.c.handle("history-task-file",dict(**args,confirm=True,check=p["check"],target=target))
            file_to(b["key"])
            self.check(0,1)
            self.observe(2,chat.A,x,items=chat.ROWS[:1])
            self.assertEqual(disk_history.Index(self.s).view({})["unlinked"],1)
            file_to(a["key"])
            self.observe(3,chat.A,x)
            a,b=self.check(1,0)
            self.assertTrue(a["rows"][0]["manual"])
            self.assertEqual(a["chat"].get("localGroups"),1)
            self.assertFalse(b["rows"])
            self.assertEqual(a["rows"][0]["roundSource"],"local")
            # Repeat the move with the archive's explicit Restore action.
            native.handle(self.s,chat.message(4,chat.B,[],[],items=chat.ROWS[1:]))
            file_to(b["key"])
            archived,=self.c.handle("history-overview",{})["rows"]
            self.c.handle("history-restore",dict(id=archived["id"],at=archived["at"],confirm=True))
            a,b=self.check(0,1)
            self.assertEqual(b["chat"]["localGroups"],1)
            self.assertEqual(b["rows"][0]["roundSource"],"local")

    async def test_74_concurrent_same_name_calls_without_reply_ids_bind_only_to_their_sent_path(self):
        """Neither fixture page ever sees a response; use HTTP receipts only as a test oracle."""
        from webagy.turn_trace import RAISED
        async with self.servers():
            auth=await self.connect()
            paths=self.start()
            self.observe(1,chat.A,paths[0])
            expected=[set(),set()]
            async def request(i,n):
                prefix=paths[i]
                if n==36:
                    reply=await self.request(auth,"create_file",path=prefix+"ready.txt",text="ready",
                                             request_key="shared-creation-"+str(i))
                else:
                    reply=await self.request(auth,("file_info","read_disk_file")[n%2],path=prefix+"calc.py")
                expected[i].add(reply["webagy_receipt"])
            for n in range(37):
                await asyncio.gather(*(request(i,n) for i in ((0,1) if n%2==0 else (1,0))))
            self.check(37,0,37)
            self.observe(2,chat.B,paths[1])
            self.observe(3,chat.A,paths[0])
            self.check(37,37)
            s=Store(self.home)
            with s.db() as c:
                slots=dict(c.execute("""SELECT b.receipt,coalesce(d.rowid,b.serial+?)
                    FROM bridge_calls b LEFT JOIN disk_ops d ON d.id=b.disk""",(RAISED,)))
            self.assertEqual(len(slots),74)
            for i,which in enumerate((chat.A,chat.B)):
                page=chat.view(s,which)
                self.assertEqual({r["seq"] for r in page["rows"]},{slots[t] for t in expected[i]})
                self.assertTrue(all(r["roundSource"]=="task" and r["taskPath"] and
                                    not r["manual"] and r["round"]==1 for r in page["rows"]))
                self.assertFalse(page["questions"])
            self.assertEqual(computer.status(self.app.files)["backups"],1)
            self.assertEqual((self.root/"ready.txt").read_text(),"ready")
