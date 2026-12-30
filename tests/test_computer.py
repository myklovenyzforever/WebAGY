"""Disposable volume fixtures and an in-memory ASGI OAuth client. Never enumerate real drives."""
import base64
import asyncio
import ctypes
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import secrets
import unittest
import zipfile
from urllib.parse import parse_qs,urlsplit
from unittest.mock import patch
import httpx2

from webagy import computer as fs, consent, drive_ops as ops, drive_paths as dp
from webagy.desktop import Controller
from webagy.file_edge import Services
from webagy.guard import Fault
from webagy.store import now
from .support import Fixture
from .test_mcp import INIT, LIST, call
from .test_oauth import MemoryVault

ORIGIN="https://test.webagy.invalid"
REDIRECT="https://oauth-redirect.googleusercontent.com/r/gemini-unit-test"


class Files(Fixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        (self.home/"owner.json").write_text(json.dumps({"origin":ORIGIN,"redirect_uri":"google-dcr"}))
        self.desk=fs.Desk(self.s)
        self.f=self.desk.files
        self.root=self.f.fixture/"R"
        self.other=self.f.fixture/"S"
        self.family="simulated-family"
        self.gate()
        self.i=0

    def gate(self,modes=None,all_chats=False):
        with self.f.db(True) as c:
            if not c.execute("SELECT 1 FROM oauth_grants").fetchone():
                c.execute("INSERT INTO oauth_clients VALUES ('a',X'00',?,?)",(self.f.target,now()+10000000))
                c.execute("INSERT INTO oauth_grants VALUES('fake',?,'a',?,'refresh',?)",(self.f.target,self.family,now()+9000000))
        plan=self.desk.call("files-preview",{})
        self.assertEqual(plan["drives"],["R","S"])
        self.desk.call("files-arm",dict(token=plan["token"],confirm=True,minutes=60,
            modes=modes or {"R":"write","S":"write"},allChats=all_chats))
        self.w=fs.status(self.f)["work"]

    def run_op(self,op,**a):
        self.i+=1
        if op in ops.WRITE_OPS:a.setdefault("request_key","fixture-"+str(self.i))
        a.setdefault("work_ref",self.w)
        return fs.invoke(self.f,op,a,self.family)

    def test_read_root_search_and_page_versions(self):
        (self.root/"研究").mkdir()
        path="R:/研究/CH4.txt"
        file=self.root/"研究"/"CH4.txt"
        text="压力换算\n"*4500
        file.write_text(text,encoding="utf8",newline="")
        self.assertEqual(len(self.run_op("list_drives")["drives"]),2)
        self.assertEqual(self.run_op("list_directory",path="R:\\")["entries"][0]["path"],"R:/研究")
        self.assertEqual(self.run_op("find_files",path="R:/",query="ch4")["entries"][0]["path"],path)
        first=self.run_op("read_file",path=path)
        second=self.run_op("read_file",path=path,offset=first["next_offset"],version=first["version"])
        self.assertEqual(first["text"]+second["text"],text)
        file.write_text("different")
        with self.assertRaises(Fault):self.run_op("read_file",path=path,version=first["version"],offset=1)

    def test_cross_drive_move_trash_and_offline_undo(self):
        self.run_op("create_folder",path="S:/结果")
        p,t="R:/吸附.csv","S:/结果/验证.csv"
        r=self.run_op("create_file",path=p,text="v\r\n1\r\n")
        r=self.run_op("edit_text",path=p,old="1",new="2",version=r["version"])
        move=self.run_op("move_file",path=p,destination=t,version=r["version"])
        trash=self.run_op("trash_file",path=t,version=r["version"])
        self.assertFalse((self.root/"吸附.csv").exists())
        self.assertFalse((self.other/"结果/验证.csv").exists())
        self.desk.call("files-revoke",{"confirm":True})
        for x in (trash,move,r):fs.undo(self.f,x["operation_id"])
        self.assertEqual((self.root/"吸附.csv").read_bytes(),b"v\r\n1\r\n")
        self.assertFalse((self.other/"结果/验证.csv").exists())
        self.assertFalse(fs.status(self.f)["active"])

    def test_copy_and_rename_without_overwrite(self):
        a=self.run_op("create_file",path="R:/intro.md",text="x")
        opts=dict(path="R:/intro.md",destination="S:/final.md",version=a["version"])
        copy=self.run_op("copy_file",**opts)
        self.assertEqual((self.other/"final.md").read_text(),"x")
        with self.assertRaises(Fault):self.run_op("move_file",**opts)
        with self.assertRaises(Fault):self.run_op("copy_file",**{**opts,"destination":"S:/final.py"})
        fs.undo(self.f,copy["operation_id"])
        self.assertTrue((self.root/"intro.md").is_file())

    def test_volume_discovery_and_letter_reuse_without_reading_real_disks(self):
        class Kernel:
            serial="1"
            def GetLogicalDrives(self):return sum(1<<(ord(n)-65) for n in "RSTU")
            def GetDriveTypeW(self,name):return {"R":3,"S":2,"T":4,"U":3}[name[0]]
            def QueryDosDeviceW(self,name,out,n):
                out.value={"R":r"\Device\HarddiskVolume3","S":r"\Device\HarddiskVolume7",
                    "T":r"\Device\Mup\Share","U":r"\??\R:\folder"}[name[0]]
                return 1
            def GetVolumeNameForVolumeMountPointW(self,root,out,n):
                out.value="\\\\?\\Volume{00000000-0000-0000-0000-00000000000"+self.serial+"}\\"
                return 1
        kernel=Kernel()
        with patch.object(ctypes.windll,"kernel32",kernel),patch.object(dp,"_identity",return_value="0-0"):
            roots=dp.volumes()
            self.assertEqual(sorted(roots),["R","S"])
            self.assertEqual(roots["S"]["kind"],"removable")
            kernel.serial="2"
            self.assertNotEqual(roots,dp.volumes())

    def test_cross_drive_failure_rolls_back_the_first_change(self):
        p="R:/data.csv"
        f=self.run_op("create_file",path=p,text="123")
        original=ops._swap
        def swap(paths,change):
            if change.path==p and change.after is None:raise OSError("fixture")
            return original(paths,change)
        with patch.object(ops,"_swap",side_effect=swap),self.assertRaises(OSError):
            self.run_op("move_file",path=p,destination="S:/moved.csv",version=f["version"])
        self.assertEqual((self.root/"data.csv").read_text(),"123")
        self.assertEqual(list(self.other.iterdir()),[])

    def test_restore_if_sqlite_commit_fails(self):
        p="R:/report.txt"
        f=self.run_op("create_file",path=p,text="before")
        db=self.f.db
        class CommitFails:
            def __init__(self,c):self.c=c
            def __getattr__(self,n):return getattr(self.c,n)
            def commit(self):raise OSError("fixture: commit failed")
        @contextlib.contextmanager
        def broken(*a,**kw):
            with db(*a,**kw) as c:yield CommitFails(c)
        with patch.object(self.f,"db",broken),self.assertRaisesRegex(OSError,"commit failed"):
            self.run_op("write_file",path=p,text="after",version=f["version"])
        self.assertEqual((self.root/"report.txt").read_bytes(),b"before")
        self.assertEqual(len(list(self.root.iterdir())),1)

    def test_displaced_file_locked_is_restored(self):
        p="R:/notes.md"
        f=self.run_op("create_file",path=p,text="before")
        unlink=Path.unlink
        def locked(path,*a,**kw):
            if path.name.startswith(".old"):raise PermissionError("fixture")
            return unlink(path,*a,**kw)
        with patch.object(Path,"unlink",locked),self.assertRaises(Fault):
            self.run_op("trash_file",path=p,version=f["version"])
        self.assertEqual((self.root/"notes.md").read_text(),"before")
        self.assertEqual(len(list(self.root.iterdir())),1)

    def test_readonly_file_and_stream_are_not_overwritten(self):
        p="R:/notes.md"
        f=self.run_op("create_file",path=p,text="before")
        file=self.root/"notes.md"
        file.chmod(stat.S_IREAD)
        try:
            self.assertEqual(self.run_op("read_file",path=p)["text"],"before")
            for op in ("trash_file","move_file","write_file"):
                with self.assertRaises(Fault):
                    self.run_op(op,path=p,version=f["version"],text="after",destination="S:/notes.md")
        finally:file.chmod(stat.S_IWRITE)
        Path(str(file)+":fixture").write_bytes(b"fixture")
        with self.assertRaises(Fault):self.run_op("write_file",path=p,version=f["version"],text="after")
        self.assertEqual(file.read_bytes(),b"before")
        self.assertEqual(Path(str(file)+":fixture").read_bytes(),b"fixture")

    def test_resume_with_recovery_pagination_and_local_only_cleanup(self):
        f=self.run_op("create_file",path="R:/notes.txt",text="before")
        for _ in range(35):self.run_op("list_drives")
        again=fs.Desk(self.s)
        first=again.call("files-status",{})
        self.assertEqual(first["work"],self.w)
        self.assertEqual(len(first["records"]),30)
        later=again.call("files-status",{"before":first["older"]})
        self.assertEqual(later["records"][-1]["id"],f["operation_id"])
        self.assertEqual(again.call("files-status",{"recoverable":True})["records"],later["records"][-1:])
        with self.assertRaises(Fault):again.call("files-forget",{"entry":f["operation_id"],"confirm":False})
        again.call("files-forget",{"entry":f["operation_id"],"confirm":True})
        self.assertFalse(again.call("files-status",{"recoverable":True})["records"])
        self.assertEqual((self.root/"notes.txt").read_text(),"before")
        with self.assertRaises(Fault):again.call("files-status",{"before":-1})

    def test_no_recursive_delete_and_no_undo_over_later_changes(self):
        self.run_op("create_folder",path="R:/s")
        p=self.root/"s"/"data.txt"
        p.write_text("base")
        with self.assertRaises(Fault):self.run_op("remove_empty_folder",path="R:/s")
        v=self.run_op("file_info",path="R:/s/data.txt")["version"]
        c=self.run_op("write_file",path="R:/s/data.txt",version=v,text="first")
        p.write_text("external")
        with self.assertRaises(Fault):fs.undo(self.f,c["operation_id"])
        with self.assertRaises(Fault):self.run_op("write_file",path="R:/s/data.txt",version=v,text="stale")
        self.assertEqual(p.read_text(),"external")

    def test_manual_authority_stale_work_and_family_mismatch(self):
        prev=self.w
        self.desk.call("files-stop",{"confirm":True})
        with self.assertRaises(Fault):self.run_op("list_drives")
        self.gate()
        with self.assertRaises(Fault):self.run_op("list_drives",work_ref=prev)
        with self.assertRaises(Fault):fs.invoke(self.f,"list_drives",{"work_ref":self.w},"wrong")
        with self.f.db(True) as c:c.execute("UPDATE disk_gate SET until_ms=0")
        with self.assertRaises(Fault):self.run_op("create_file",path="R:/no.md",text="x")
        self.assertFalse((self.root/"no.md").exists())

    def test_connection_wide_requires_specific_opt_in_and_never_recovers_stale_work(self):
        old=self.w
        with self.assertRaises(Fault):fs.invoke(self.f,"list_drives",{},self.family)
        plan=self.desk.call("files-preview",{})
        self.desk.call("files-arm",dict(token=plan["token"],confirm=True,minutes=0,allChats=True,modes={"R":"write","S":"write"}))
        self.assertTrue(fs.status(self.f)["allChats"])
        with self.assertRaises(Fault):fs.invoke(self.f,"list_drives",{},"wrong")
        with self.assertRaises(Fault):self.run_op("list_drives",work_ref=old)
        r=fs.invoke(self.f,"create_file",dict(request_key="new-task",text="hello",path="S:/note.txt"),self.family)
        self.assertEqual(r["state"],"applied")
        again=fs.Desk(self.s)
        self.assertEqual(len(fs.invoke(again.files,"list_drives",{},self.family)["drives"]),2)
        self.desk.call("files-stop",{"confirm":True})
        with self.assertRaises(Fault):fs.invoke(self.f,"list_drives",{},self.family)
        self.gate()
        self.assertFalse(fs.status(self.f)["allChats"])
        with self.assertRaises(Fault):fs.invoke(self.f,"list_drives",{},self.family)

    def test_new_volume_with_same_letter_requires_new_grant(self):
        self.other.rename(self.f.fixture/"previous")
        self.other.mkdir()
        self.assertEqual(len(self.run_op("list_drives")["drives"]),1)
        with self.assertRaises(Fault):self.run_op("list_directory",path="S:/")

    def test_mixed_mode_cross_drive_copy_and_move(self):
        self.gate({"R":"read","S":"write"})
        (self.root/"data.txt").write_text("text")
        ver=self.run_op("file_info",path="R:/data.txt")["version"]
        for op,args in (("create_folder",{"path":"R:/folder"}),
                        ("write_file",{"path":"R:/data.txt","version":ver,"text":"edited"}),
                        ("edit_text",{"path":"R:/data.txt","version":ver,"old":"text","new":"altered"}),
                        ("move_file",{"path":"R:/data.txt","version":ver,"destination":"S:/moved.txt"}),
                        ("trash_file",{"path":"R:/data.txt","version":ver}),
                        ("remove_empty_folder",{"path":"R:/empty"}),
                        ("create_file",{"path":"r:/new.txt","text":"a"})):
            with self.subTest(op=op),self.assertRaises(Fault) as e:self.run_op(op,**args)
            self.assertEqual(e.exception.code,"READ_ONLY")
        copy=self.run_op("copy_file",path="R:/data.txt",version=ver,destination="S:/copy.txt")
        with self.assertRaises(Fault):self.run_op("copy_file",path="S:/copy.txt",version=ver,destination="R:/copy.txt")
        with self.assertRaises(Fault):self.run_op("move_file",path="S:/copy.txt",version=ver,destination="R:/moved.txt")
        self.assertEqual((self.root/"data.txt").read_text(),"text")
        self.assertEqual((self.other/"copy.txt").read_text(),"text")
        fs.undo(self.f,copy["operation_id"])
        self.assertEqual(list(self.other.iterdir()),[])

    def test_off_drive_not_listed_or_read_after_switch(self):
        (self.other/"hidden.txt").write_text("test")
        stale=self.w
        self.gate({"R":"read","S":"off"},True)
        self.assertEqual([d["root"] for d in self.run_op("list_drives")["drives"]],["R:/"])
        for op,path in (("list_directory","S:/"),("file_info","s:/hidden.txt"),("read_file","S:/hidden.txt")):
            with self.assertRaises(Fault):self.run_op(op,path=path)
        with self.assertRaises(Fault):self.run_op("list_drives",work_ref=stale)
        self.assertEqual(fs.status(self.f)["modes"],{"R":"read"})
        self.assertFalse(fs.summary(self.f)["writable"])
        self.assertTrue(self.desk.call("files-status",{})["linked"])

    def test_reject_implicit_access_stale_preview_or_invalid_mode(self):
        for modes in (None,{},{"R":"write"},{"R":"write","S":"admin"},{"R":"off","S":"off"},
                      {"R":"read","S":"write","X":"read"}):
            p=self.desk.call("files-preview",{})
            with self.assertRaises(Fault):
                self.desk.call("files-arm",dict(token=p["token"],confirm=True,minutes=60,allChats=True,modes=modes))
        p=self.desk.call("files-preview",{})
        fs.pause(self.f)
        with self.assertRaises(Fault):
            self.desk.call("files-arm",dict(token=p["token"],confirm=True,minutes=60,allChats=True,modes=p["modes"]))
        self.assertIsNone(fs.summary(self.f))

    def test_disk_write_cannot_bypass_project_tests(self):
        project=self.root/"protected"
        project.mkdir()
        with self.f.db(True) as c:
            c.execute("UPDATE works SET access='http',mode='project',expires=? WHERE id=?",(now()+900000,self.a))
            c.execute("""INSERT INTO project_grants(work,root,epoch,closed)
                          SELECT id,?,epoch,0 FROM works WHERE id=?""",(str(project),self.a))
        with self.assertRaises(Fault) as e:self.run_op("create_file",path="R:/protected/test.py",text="x")
        self.assertEqual(e.exception.code,"PROJECT")
        self.assertFalse((project/"test.py").exists())
        self.assertEqual(self.run_op("create_file",path="R:/other.txt",text="x")["state"],"applied")

    def test_protected_paths_reserved_names_streams_and_secrets(self):
        names=["R:/../leak.txt","R://bad.md","R:shortcut.txt","R:/foo:ads.txt","//host/share/x.txt",
          "R:/Windows/win.txt","R:/Program Files/p.txt","R:/System Volume Information/f.txt",
          "R:/users/name/AppData/test.txt","R:/PROGRA~1/t.txt","R:/private.key","R:/.git/a.txt",
          "R:/auth.json","R:/Cookies.db","R:/id_rsa","R:/webagy/local/owner.json","R:/Login Data",
          "R:/startup/load.py","R:/CON.md","R:/a.cmd","R:/temp.reg","R:/test.exe","R:/desktop.ini",
          "R:/密码.txt","R:/secret.json","R:/unsafe .txt:ads","R:/script.lnk","R:/.env","R:/credentials.csv",
          "R:/package.json","R:/AGENTS.md","R:/settings.json","R:/AppData/a.py","R:/user data/data.txt","R:/chrome/data.txt"]
        for name in names:
            with self.subTest(path=name),self.assertRaises(Fault):
                self.run_op("create_file",path=name,text="denied")
        for secret in ('password = sample-placeholder','Authorization: Bearer synthetic-example',
                       '-----BEGIN '+'PRIVATE KEY-----', '密码：模拟密码','github_pat_'+'s'*30):
            with self.assertRaises(Fault):self.run_op("create_file",path="R:/notes.txt",text=secret)
        (self.root/"notes.txt").write_text("access_token=synthetic-fixture")
        with self.assertRaises(Fault):self.run_op("read_file",path="R:/notes.txt")
        self.assertFalse(any(self.other.iterdir()))

    def test_hardlinks_and_junctions_not_followed(self):
        import _winapi
        a=self.root/"a.txt";a.write_text("link")
        os.link(a,self.root/"link.txt")
        _winapi.CreateJunction(str(self.other),str(self.root/"alias"))
        self.assertEqual(self.run_op("list_directory",path="R:/")["entries"],[])
        with self.assertRaises(Fault):self.run_op("read_file",path="R:/link.txt")
        with self.assertRaises(Fault):self.run_op("create_file",path="R:/alias/output.txt",text="x")
        self.assertFalse((self.other/"output.txt").exists())

    def test_key_replay_does_not_undo_external_edit(self):
        key=dict(request_key="create-1",path="R:/x.txt",text="x")
        first=self.run_op("create_file",**key)
        (self.root/"x.txt").write_text("changed")
        r=self.run_op("create_file",**key)
        self.assertTrue(r["replayed"])
        self.assertEqual(first["operation_id"],r["operation_id"])
        with self.assertRaises(Fault):self.run_op("create_file",**{**key,"text":"different"})
        self.assertEqual((self.root/"x.txt").read_text(),"changed")

    def test_dpapi_backups_and_bom_roundtrip(self):
        p=self.root/"data.txt"
        b=b"\xef\xbb\xbf"+b"unique-mof-backup-marker\r\n"
        p.write_bytes(b)
        v=self.run_op("file_info",path="R:/data.txt")["version"]
        r=self.run_op("write_file",path="R:/data.txt",text="updated",version=v)
        self.assertTrue(p.read_bytes().startswith(b"\xef\xbb\xbf"))
        with self.f.db() as c:
            sealed=c.execute("SELECT recovery FROM disk_ops WHERE id=?",(r["operation_id"],)).fetchone()[0]
            self.assertNotIn(b"unique-mof",sealed)
            self.assertNotIn(b"R:/data",sealed)
        fs.undo(self.f,r["operation_id"])
        self.assertEqual(p.read_bytes(),b)

    def test_office_extract_text_only(self):
        for n,parts in {
           "sample.docx":{"word/document.xml":"<doc><p><t>MOF</t></p></doc>"},
           "sample.pptx":{"ppt/slides/slide1.xml":"<doc><p><t>MOF</t></p></doc>"},
           "sample.xlsx":{"xl/workbook.xml":'<book><sheet name="Sheet1" xmlns:r="r" r:id="ref"/></book>',
             "xl/_rels/workbook.xml.rels":'<rels><rel Id="ref" Target="worksheets/sheet1.xml"/></rels>',
             "xl/worksheets/sheet1.xml":'<sheet><row><c r="A1" t="inlineStr"><t>MOF</t></c></row></sheet>'}
        }.items():
            with zipfile.ZipFile(self.root/n,"w") as z:
                for k,v in parts.items():z.writestr(k,v)
            r=self.run_op("read_file",path="R:/"+n)
            self.assertIn("MOF",r["text"])
            with self.assertRaises(Fault):self.run_op("write_file",path="R:/"+n,text="x",version=r["version"])

    def test_operations_not_callable_via_old_mcp_or_desktop(self):
        from webagy.engine import Engine
        from webagy.native import handle
        with self.assertRaises(Fault):Engine(self.s,"http").call("list_drives",self.w)
        with self.assertRaises(Fault):self.desk.call("files-read",{"path":"R:/notes.txt"})
        with self.assertRaises(Fault):handle(self.s,{"type":"files-arm"})
        with self.assertRaises(Fault):self.desk.call("files-arm",dict(token="x",minutes=60,confirm=True))


class HttpFiles(Fixture,unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        (self.home/"owner.json").write_text(json.dumps({"origin":ORIGIN,"redirect_uri":"google-dcr"}))
        self.c=Controller(self.s)
        self.app=Services(self.s,vault=MemoryVault())
        async def client(origin):
            return await self.enterAsyncContext(httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=self.app,client=("127.0.0.1",6789)),base_url=origin,
                headers={"CF-Connecting-IP":"192.0.2.8","CF-Visitor":'{"scheme":"https"}',
                    "X-Forwarded-Proto":"https","Accept":"application/json, text/event-stream"}))
        self.client=await client(ORIGIN)
        self.main=self.app.primary.app.gateway
        self.versioned=self.app.secondary.app.gateway

    async def connect(self,unified=True,preflight=False,no_resource=False,*,v2=False,v3=False):
        prefix=(fs.V2 if v2 else fs.V3 if v3 else fs.PREFIX) if unified else ""
        client=self.client
        origin=ORIGIN
        if preflight:
            self.c.handle("files-prepare",{"confirm":True})
            before=self.c.handle("files-status",{})
            self.assertEqual(before["stage"],"register")
            self.assertFalse(before["active"] or before["codeUntil"] or before["linked"])
        elif v3:approval=consent.arm(self.app.v3)["code"]
        elif v2:approval=consent.arm(self.app.v2)["code"]
        elif unified:approval=self.c.handle("oauth-arm",{})["code"]
        else:approval=consent.arm(self.s)["code"]
        reg=await client.post(prefix+"/register",json={"redirect_uris":[REDIRECT],"token_endpoint_auth_method":"client_secret_basic"})
        self.assertEqual(reg.status_code,201)
        c=reg.json()
        headers={"Authorization":"Basic "+base64.b64encode((c["client_id"]+":"+c["client_secret"]).encode()).decode()}
        verifier=secrets.token_urlsafe(48)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        resource=origin+prefix+"/mcp"
        params={"response_type":"code","client_id":c["client_id"],"redirect_uri":REDIRECT,
            "state":"oauth-test","code_challenge":challenge,"code_challenge_method":"S256"}
        if not no_resource:params["resource"]=resource
        start=await client.get(prefix+"/authorize",params=params)
        self.assertEqual(start.status_code,302)
        url=urlsplit(start.headers["location"])
        self.assertEqual(url.netloc,urlsplit(origin).netloc)
        self.assertEqual(url.path,prefix+"/consent")
        page=await client.get(start.headers["location"])
        self.assertEqual(page.status_code,200)
        self.assertIn('action="'+prefix+'/consent"',page.text)
        self.assertEqual("磁盘访问默认关闭" in page.text,unified)
        if preflight:
            self.assertIn("保持此页打开",page.text)
            self.assertEqual(self.c.handle("files-status",{})["stage"],"login")
            approval=self.c.handle("oauth-arm",{})["code"]
            page=await client.get(start.headers["location"])
            self.assertEqual(page.status_code,200)
        done=await client.post(url.path,headers={"Origin":origin},
            data={"flow":parse_qs(url.query)["flow"][0],"approval":approval})
        self.assertEqual(done.status_code,303)
        code=parse_qs(urlsplit(done.headers["location"]).query)["code"][0]
        payload={"code":code,"grant_type":"authorization_code","code_verifier":verifier,"redirect_uri":REDIRECT}
        if not no_resource:payload["resource"]=resource
        r=await client.post(prefix+"/token",headers=headers,data=payload)
        if r.status_code==200:self.refresh=(headers,r.json()["refresh_token"])
        self.assertEqual(r.status_code,200)
        return {"Authorization":"Bearer "+r.json()["access_token"]}

    def grant(self,modes=None,all_chats=True):
        scope=self.c.handle("files-preview",{})
        self.assertTrue(scope["linked"])
        r=self.c.handle("files-arm",{"confirm":True,"minutes":0,"allChats":all_chats,
            "token":scope["token"],"modes":modes or {"R":"read","S":"write"}})
        self.assertEqual(r,{"linked":True})
        state=self.c.handle("files-status",{})
        self.assertTrue(state["active"] and state["linked"] and not state["codeUntil"])
        return state

    @contextlib.asynccontextmanager
    async def servers(self):
        a,b=self.main,self.versioned
        async with a.router.lifespan_context(a.app), b.router.lifespan_context(b.app):
            yield

    async def invoke(self,auth,body,*,path=fs.RESOURCE,status=200):
        r=await self.client.post(path,headers=auth,json=body)
        self.assertEqual(r.status_code,status)
        if status==200:return r.json()["result"]

    async def test_unified_discovery_static_endpoint_and_stale_urls(self):
        main=self.c.handle("oauth-status",{})
        disk=self.c.handle("files-status",{})
        self.assertEqual(disk["url"],main["url"])
        self.assertEqual(main["url"],ORIGIN+"/v4/mcp")
        self.assertFalse(disk["active"] or self.app.enabled())
        for path in (fs.META,fs.PREFIX+"/.well-known/oauth-protected-resource",
                     fs.RESOURCE+"/.well-known/oauth-protected-resource"):
            res=await self.client.get(path)
            self.assertEqual(res.status_code,200)
            self.assertEqual(res.json()["resource_name"],"WebAGY")
            self.assertEqual(res.json()["resource"],main["url"])
            self.assertEqual(res.json()["authorization_servers"],[ORIGIN+fs.PREFIX])
        for path in (fs.ISSUER_META,fs.PREFIX+"/.well-known/oauth-authorization-server"):
            meta=(await self.client.get(path)).json()
            self.assertEqual(meta["issuer"],ORIGIN+fs.PREFIX)
            for key,route in (("token_endpoint","token"),("registration_endpoint","register"),("authorization_endpoint","authorize")):
                self.assertEqual(meta[key],ORIGIN+fs.PREFIX+"/"+route)
            self.assertIn("S256",meta["code_challenge_methods_supported"])
        for body in (INIT,call("list_drives")):
            res=await self.client.post(fs.RESOURCE,json=body)
            self.assertEqual(res.status_code,401)
            self.assertIn(ORIGIN+fs.META,res.headers["www-authenticate"])
        self.assertEqual((await self.client.post(fs.PREFIX+"/register",json={})).status_code,404)
        for path in ("/files/v1/mcp","/files/v1/consent","/.well-known/oauth-protected-resource/files/v1/mcp","/v2/%6dcp","/v2/manage"):
            self.assertEqual((await self.client.get(path)).status_code,404)
        self.assertFalse(self.app.enabled())
        self.assertFalse(self.c.handle("files-status",{})["records"])

    async def test_unified_rejects_bad_authority(self):
        for host in ("other.webagy.invalid","test.webagy.invalid:443"):
            self.assertEqual((await self.client.get(fs.META,headers={"Host":host})).status_code,403)
        dup=[("Host",urlsplit(ORIGIN).netloc),("Host","files.webagy.invalid")]
        self.assertEqual((await self.client.get(fs.META,headers=dup)).status_code,400)
        self.assertEqual((await self.client.get(fs.META,headers={"X-Forwarded-Proto":"http"})).status_code,403)
        config=self.home/"owner.json"
        os.link(config,self.home/"also.json")
        self.assertFalse(consent.description(self.app.files)["configured"])

    async def test_unified_legacy_survives_cancel_and_is_replaced_only_on_success(self):
        async with self.servers():
            legacy=await self.connect(False)
            self.assertFalse(self.app.enabled())
            l=await self.invoke(legacy,LIST,path="/mcp")
            self.assertEqual(len(l["tools"]),18)
            self.assertNotIn("list_drives",[t["name"] for t in l["tools"]])
            self.assertFalse(self.c.handle("files-status",{})["linked"])
            self.assertTrue(self.c.handle("oauth-status",{})["legacy"])
            await self.invoke(legacy,INIT,status=401)
            self.c.handle("oauth-arm",{})
            self.c.handle("files-cancel",{"confirm":True})
            await self.invoke(legacy,INIT,path="/mcp")
            self.assertFalse(self.c.handle("files-status",{})["codeUntil"])
            auth=await self.connect()
            await self.invoke(legacy,INIT,status=401)
            await self.invoke(legacy,INIT,path="/mcp",status=401)
            await self.invoke(auth,INIT,path="/mcp",status=401)
            await self.invoke(auth,INIT)
            self.assertFalse(self.c.handle("oauth-status",{})["legacy"])

    async def test_unified_open_form_first_then_code_without_force_enabling_disks(self):
        with self.assertRaises(Fault):self.c.handle("files-prepare",{})
        with self.assertRaises(Fault):self.c.handle("files-cancel",{})
        plan=self.c.handle("files-preview",{})
        self.assertFalse(plan["linked"])
        self.assertEqual(plan["modes"],{"R":"off","S":"off"})
        await self.connect(preflight=True,no_resource=True)
        state=self.c.handle("files-status",{})
        self.assertTrue(state["linked"])
        self.assertFalse(state["active"] or state["allChats"] or state["codeUntil"])
        with self.assertRaises(Fault):self.c.handle("files-arm",dict(token=plan["token"],minutes=60,
            confirm=True,allChats=True,modes={"R":"write","S":"write"}))

    async def test_unified_same_token_project_and_disk_with_stable_schema(self):
        async with self.servers():
            auth=await self.connect()
            initialized=await self.invoke(auth,INIT)
            self.assertEqual(initialized["serverInfo"]["name"],"WebAGY")
            self.assertIn("list_drives",initialized["instructions"])
            tools=(await self.invoke(auth,LIST))["tools"]
            names={t["name"]:t for t in tools}
            self.assertEqual(len(names),48)
            self.assertIn("work_ref",names["read_file"]["inputSchema"]["required"])
            self.assertNotIn("work_ref",names["read_disk_file"]["inputSchema"]["required"])
            for n in (ops.READ_OPS-{"read_file"})|{"read_disk_file"}|ops.WRITE_OPS:
                self.assertEqual(names[n]["annotations"]["readOnlyHint"],n not in ops.WRITE_OPS)
                self.assertEqual(names[n]["annotations"]["destructiveHint"],n in ops.WRITE_OPS)
            self.assertTrue((await self.invoke(auth,call("list_drives")))["isError"])
            self.s.access(self.a,"http","read")
            self.assertFalse((await self.invoke(auth,call("resume_work",work_ref=self.a)))["isError"])
            state=self.grant()
            self.assertTrue(state["allChats"])
            self.assertEqual((await self.invoke(auth,LIST))["tools"],tools)
            res=await self.invoke(auth,call("list_drives"))
            modes={d["root"]:d["mode"] for d in json.loads(res["content"][0]["text"])["drives"]}
            self.assertEqual(modes,{"R:/":"read","S:/":"write"})
            denied=await self.invoke(auth,call("create_file",path="R:/a.md",text="x",request_key="blocked-1"))
            self.assertTrue(denied["isError"])
            self.assertFalse((self.app.files.fixture/"R"/"a.md").exists())
            created=await self.invoke(auth,call("create_file",path="S:/test.txt",text="test",request_key="allowed-1"))
            self.assertFalse(created["isError"])
            read=await self.invoke(auth,call("read_disk_file",path="S:/test.txt"))
            self.assertEqual(json.loads(read["content"][0]["text"])["text"],"test")
            self.assertTrue((await self.invoke(auth,call("list_drives",work_ref=self.a)))["isError"])
            self.c.handle("files-stop",{"confirm":True})
            self.assertTrue((await self.invoke(auth,call("list_drives")))["isError"])
            self.assertEqual((await self.invoke(auth,LIST))["tools"],tools)
            self.assertFalse((await self.invoke(auth,call("resume_work",work_ref=self.a)))["isError"])
            self.assertTrue(self.c.handle("files-status",{})["linked"])
            self.c.handle("oauth-clear",{})
            await self.invoke(auth,INIT,status=401)

    async def test_unified_refresh_keeps_grant_reconnect_resets_it(self):
        async with self.servers():
            auth=await self.connect()
            state=self.grant(all_chats=False)
            self.assertTrue((await self.invoke(auth,call("list_drives")))["isError"])
            headers,refresh=self.refresh
            payload={"grant_type":"refresh_token","refresh_token":refresh,"resource":ORIGIN+fs.RESOURCE}
            r=await self.client.post(fs.PREFIX+"/token",headers=headers,data=payload)
            self.assertEqual(r.status_code,200)
            fresh={"Authorization":"Bearer "+r.json()["access_token"]}
            use=call("list_drives",work_ref=state["work"])
            self.assertFalse((await self.invoke(fresh,use))["isError"])
            another=await self.connect()
            await self.invoke(fresh,INIT,status=401)
            self.assertTrue((await self.invoke(another,use))["isError"])
            self.assertFalse(self.c.handle("files-status",{})["active"])
            self.assertTrue(self.c.handle("files-status",{})["linked"])

    async def test_unified_real_lifespan(self):
        incoming,outgoing=asyncio.Queue(),asyncio.Queue()
        task=asyncio.create_task(self.app({"type":"lifespan","state":{}},incoming.get,outgoing.put))
        await incoming.put({"type":"lifespan.startup"})
        self.assertEqual((await asyncio.wait_for(outgoing.get(),8))["type"],"lifespan.startup.complete")
        try:
            auth=await self.connect()
            self.grant()
            self.assertFalse((await self.invoke(auth,call("list_drives")))["isError"])
        finally:
            await incoming.put({"type":"lifespan.shutdown"})
            await asyncio.wait_for(task,8)
        self.assertEqual(outgoing.get_nowait()["type"],"lifespan.shutdown.complete")
