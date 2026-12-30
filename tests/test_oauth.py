"""Simulated confidential client only: all URLs sent to httpx2.ASGITransport in-process."""
import base64
import hashlib
import json
import secrets
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx2

from webagy import consent
from webagy.guard import Fault
from webagy.owner_oauth import OwnerGateway
from webagy.store import Store, now
from webagy.desktop import Controller
from webagy.native import handle
from .support import Fixture
from .test_mcp import INIT,VER,call


class MemoryVault:
    """Avoid desktop DPAPI in offline tests. Stored values never leave the isolated fixture."""
    def __init__(self):
        self.mem={}
    def protect(self,data):
        slot=secrets.token_bytes(16)
        self.mem[slot]=data
        return slot
    def unprotect(self,data):
        return self.mem[data]


class OAuth(Fixture,unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.origin="https://oauth.webagy.invalid"
        self.callback="https://oauth-redirect.googleusercontent.com/r/test-unauthorized-example"
        (self.home/"owner.json").write_text(json.dumps({"origin":self.origin,"redirect_uri":self.callback}))
        self.vault=MemoryVault()
        self.g=OwnerGateway(self.s,self.vault)
        self.h=await self.enterAsyncContext(httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self.g),
                          base_url=self.origin,follow_redirects=False))
        self.dcr={"redirect_uris":[self.callback],"client_name":"Offline test","token_endpoint_auth_method":"client_secret_post",
                  "scope":"webagy","response_types":["code"],"grant_types":["authorization_code","refresh_token"]}
        self.verifier=secrets.token_urlsafe(64)
        self.challenge=base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip("=")
        self.resource=self.origin+"/mcp"

    async def prepare(self):
        self.code=consent.arm(self.s)["code"]
        reg=await self.h.post("/register",json=self.dcr)
        self.assertEqual(reg.status_code,201,reg.text[:180] if reg.status_code!=201 else "")
        client=reg.json()
        self.creds={k:client[k] for k in ("client_id","client_secret")}
        self.query={"response_type":"code","client_id":client["client_id"],"redirect_uri":self.callback,
                "scope":"webagy","state":"state-to-roundtrip","code_challenge":self.challenge,
                "code_challenge_method":"S256","resource":self.resource}
        r=await self.h.get("/authorize",params=self.query)
        self.assertEqual(r.status_code,302)
        self.assertTrue(r.headers["location"].startswith(self.origin+"/consent?"))
        self.login=r.headers["location"]
        self.flow=parse_qs(urlsplit(self.login).query)["flow"][0]

    async def approve(self):
        await self.prepare()
        page=await self.h.get(self.login)
        self.assertEqual(page.status_code,200)
        self.assertEqual(page.headers["cache-control"],"no-store")
        self.assertNotIn("set-cookie",page.headers)
        self.assertNotIn(self.code,page.text)
        r=await self.h.post("/consent",data={"flow":self.flow,"approval":self.code},headers={"Origin":self.origin})
        self.assertEqual(r.status_code,303)
        url=r.headers["location"]
        self.assertTrue(url.startswith(self.callback+"?"))
        p=parse_qs(urlsplit(url).query)
        self.assertEqual(p["state"],["state-to-roundtrip"])
        return {**self.creds,"grant_type":"authorization_code","code":p["code"][0],
                "redirect_uri":self.callback,"code_verifier":self.verifier,"resource":self.resource}

    async def token(self):
        data=await self.approve()
        r=await self.h.post("/token",data=data)
        self.assertEqual(r.status_code,200,r.text[:200] if r.status_code!=200 else "")
        self.assertEqual(r.json()["scope"],"webagy")
        return r.json()

    async def mcp(self,token,body=INIT):
        return await self.h.post("/mcp",json=body,headers={"Authorization":"Bearer "+token,
                    "MCP-Protocol-Version":VER,"Accept":"application/json, text/event-stream"})

    async def test_discovery_closed_by_default(self):
        self.assertEqual((await self.h.post("/register",json=self.dcr)).status_code,400)
        d=(await self.h.get("/.well-known/oauth-authorization-server")).json()
        self.assertEqual(d["code_challenge_methods_supported"],["S256"])
        self.assertEqual(d["registration_endpoint"],self.origin+"/register")
        self.assertEqual((await self.h.get("/.well-known/oauth-protected-resource/mcp")).json()["resource"],self.resource)
        self.assertEqual((await self.h.get("/admin")).status_code,404)
        self.assertFalse(consent.description(self.s)["until"])

    async def test_authenticate_mcp_refresh_revoke(self):
        async with self.g.router.lifespan_context(self.g.gateway.app):
            tokens=await self.token()
            t=tokens["access_token"]
            self.assertEqual((await self.mcp(t)).json()["result"]["protocolVersion"],VER)
            self.assertTrue((await self.mcp(t,call("resume_work",work_ref=self.a))).json()["result"]["isError"])
            self.s.access(self.a,"http","read")
            ok=await self.mcp(t,call("resume_work",work_ref=self.a))
            self.assertEqual(json.loads(ok.json()["result"]["content"][0]["text"])["work_ref"],self.a)
            refresh={**self.creds,"grant_type":"refresh_token","refresh_token":tokens["refresh_token"],"resource":self.resource}
            renewed=await self.h.post("/token",data=refresh)
            self.assertEqual(renewed.status_code,200)
            self.assertEqual(renewed.json()["refresh_token"],tokens["refresh_token"])
            new=renewed.json()["access_token"]
            self.assertNotEqual(t,new)
            self.assertTrue(OwnerGateway(self.s,self.vault).provider.verify("Bearer "+new))
            r=await self.h.post("/revoke",data={**self.creds,"token":new})
            self.assertEqual(r.status_code,200)
            self.assertEqual((await self.mcp(new)).status_code,401)
            self.assertEqual((await self.mcp(t)).status_code,401)
            self.assertNotEqual((await self.h.post("/token",data=refresh)).status_code,200)

    async def test_one_time_proof_and_code(self):
        data=await self.approve()
        self.assertEqual((await self.h.get(self.login)).status_code,403)
        self.assertEqual((await self.h.post("/register",json=self.dcr)).status_code,400)
        for diff in [{"resource":"https://another.invalid/mcp"},{"code_verifier":"a"*70},{"redirect_uri":self.origin+"/"},
                     {"client_secret":"not-right"}]:
            r=await self.h.post("/token",data={**data,**diff})
            self.assertNotEqual(r.status_code,200)
        self.assertEqual((await self.h.post("/token",data=data)).status_code,200)
        self.assertNotEqual((await self.h.post("/token",data=data)).status_code,200)

    async def test_wrong_callback_origin_and_pkce(self):
        consent.arm(self.s)
        r=await self.h.post("/register",json={**self.dcr,"redirect_uris":[self.callback+"-other"]})
        self.assertEqual(r.status_code,400)
        await self.prepare()
        for delta in ({"code_challenge_method":"plain"},{"redirect_uri":"https://wrong.invalid/r/x"},{"resource":"https://other.invalid"}):
            r=await self.h.get("/authorize",params={**self.query,**delta})
            self.assertNotIn(self.origin+"/consent",r.headers.get("location",""))
        r=await self.h.post("/consent",data={"flow":self.flow,"approval":self.code},headers={"Origin":"https://wrong.invalid"})
        self.assertEqual(r.status_code,403)
        for _ in range(5):
            r=await self.h.post("/consent",data={"flow":self.flow,"approval":"wrong"},headers={"Origin":self.origin})
            self.assertEqual(r.status_code,403)
        r=await self.h.post("/consent",data={"flow":self.flow,"approval":self.code},headers={"Origin":self.origin})
        self.assertEqual(r.status_code,403)

    async def test_owner_can_revoke_everything(self):
        self.s.access(self.a,"http","auto")
        t=(await self.token())["access_token"]
        consent.revoke_all(self.s)
        self.assertFalse(self.g.provider.verify("Bearer "+t))
        self.assertEqual(next(w["access"] for w in self.s.state()["works"] if w["id"]==self.a),"local")
        self.assertEqual(consent.description(self.s)["grants"],0)

    async def test_secrets_not_saved_in_clear(self):
        t=await self.token()
        b=self.s.path.read_bytes()
        for value in [self.code,t["access_token"],t["refresh_token"],self.creds["client_secret"]]:
            self.assertNotIn(value.encode(),b)

    async def test_fail_closed_without_configuration(self):
        (self.home/"owner.json").unlink()
        self.assertFalse(consent.description(self.s)["configured"])
        with self.assertRaises(Fault):OwnerGateway(self.s,self.vault)

    async def test_idle_only_advances_for_successful_work_calls_and_respects_registration(self):
        async with self.g.router.lifespan_context(self.g.gateway.app):
            tokens=await self.token()
            access=tokens["access_token"]
            status=consent.description(self.s)
            self.assertAlmostEqual((status["client_until"]-now())/consent.DAY,90,places=3)
            self.assertAlmostEqual((status["expires"]-now())/consent.DAY,30,places=3)
            self.assertEqual(tokens["expires_in"],900)
            old=now()+consent.DAY
            with self.s.db(True) as db:
                db.execute("UPDATE oauth_grants SET expires=? WHERE kind='refresh'",(old,))
            form={**self.creds,"grant_type":"refresh_token","refresh_token":tokens["refresh_token"]}
            refresh=await self.h.post("/token",data=form)
            self.assertEqual(refresh.status_code,200)
            access=refresh.json()["access_token"]
            self.assertEqual((await self.mcp(access,INIT)).status_code,200)
            self.assertEqual((await self.mcp(access,{"jsonrpc":"2.0","id":2,"method":"tools/list"})).status_code,200)
            denied=await self.mcp(access,call("resume_work",work_ref=self.a))
            self.assertTrue(denied.json()["result"]["isError"])
            self.assertEqual(consent.description(self.s)["expires"],old)
            self.s.access(self.a,"http","read")
            ok=await self.mcp(access,call("resume_work",work_ref=self.a))
            self.assertFalse(ok.json()["result"]["isError"])
            self.assertAlmostEqual((consent.description(self.s)["expires"]-now())/consent.DAY,30,places=3)
            hard=(now()//1000)*1000+3*consent.DAY
            with self.s.db(True) as db:
                db.execute("UPDATE oauth_clients SET expires=?",(hard,))
            await self.mcp(access,call("resume_work",work_ref=self.a))
            self.assertEqual(consent.description(self.s)["expires"],hard)
            with self.s.db(True) as db:
                db.execute("UPDATE oauth_grants SET expires=? WHERE kind='refresh'",(now()-1,))
            self.assertEqual((await self.mcp(access)).status_code,401)
            self.assertNotEqual((await self.h.post("/token",data=form)).status_code,200)
            self.g.provider.tool_used("Bearer "+access)
            self.assertEqual(consent.description(self.s)["grants"],0)

    async def test_real_refresh_flow_over_simulated_ninety_days(self):
        # Change a test-process clock only. Keep normal SDK, SQLite and HTTP paths.
        async with self.g.router.lifespan_context(self.g.gateway.app):
            initial=now()//1000
            with patch("time.time",return_value=initial):
                tokens=await self.token()
                self.s.access(self.a,"http","read",15)
            form={**self.creds,"grant_type":"refresh_token","refresh_token":tokens["refresh_token"]}
            for day in (2,29,57,85,89):
                with patch("time.time",return_value=initial+day*86400):
                    r=await self.h.post("/token",data=form)
                    self.assertEqual(r.status_code,200)
                    t=r.json()["access_token"]
                    self.assertEqual(r.json()["refresh_token"],tokens["refresh_token"])
                    expired=await self.mcp(t,call("resume_work",work_ref=self.a))
                    self.assertTrue(expired.json()["result"]["isError"])
                    self.s.access(self.a,"http","read",15)
                    valid=await self.mcp(t,call("resume_work",work_ref=self.a))
                    self.assertFalse(valid.json()["result"]["isError"])
                    self.assertEqual(consent.description(self.s)["expires"],(initial+min(day+30,90)*86400)*1000)
            with patch("time.time",return_value=initial+90*86400-60):
                r=await self.h.post("/token",data=form)
                self.assertEqual(r.status_code,200)
                self.assertEqual(r.json()["expires_in"],60)
                last=r.json()["access_token"]
            with patch("time.time",return_value=initial+90*86400):
                self.assertNotEqual((await self.h.post("/token",data=form)).status_code,200)
                self.assertEqual((await self.mcp(last)).status_code,401)
                self.assertEqual(consent.description(self.s)["grants"],0)

    async def test_background_only_refresh_does_not_renew_inactive_month(self):
        initial=now()//1000
        with patch("time.time",return_value=initial):
            tokens=await self.token()
        form={**self.creds,"grant_type":"refresh_token","refresh_token":tokens["refresh_token"]}
        for day in (1,10,20,29):
            with patch("time.time",return_value=initial+day*86400):
                self.assertEqual((await self.h.post("/token",data=form)).status_code,200)
                self.assertEqual(consent.description(self.s)["expires"],(initial+30*86400)*1000)
        with patch("time.time",return_value=initial+30*86400):
            self.assertNotEqual((await self.h.post("/token",data=form)).status_code,200)
            self.assertEqual(consent.description(self.s)["grants"],0)

    async def test_existing_client_crosses_old_deadline_but_not_the_registered_limit(self):
        initial=now()//1000
        with patch("time.time",return_value=initial):
            tokens=await self.token()
            old=now()+consent.DAY
            with self.s.db(True) as db:
                db.execute("UPDATE oauth_grants SET expires=? WHERE kind='refresh'",(old,))
                db.execute("UPDATE oauth_clients SET expires=?",(now()+29*consent.DAY,))
            consent.extend_legacy(self.s,old)
        form={**self.creds,"grant_type":"refresh_token","refresh_token":tokens["refresh_token"]}
        with patch("time.time",return_value=initial+2*86400):
            renewed=await self.h.post("/token",data=form)
            self.assertEqual(renewed.status_code,200)
            self.assertTrue(self.g.provider.verify("Bearer "+renewed.json()["access_token"]))
        with patch("time.time",return_value=initial+29*86400):
            self.assertNotEqual((await self.h.post("/token",data=form)).status_code,200)
            self.assertEqual(consent.description(self.s)["grants"],0)

    async def test_legacy_upgrade_is_explicit_capped_and_preserves_work_expiry(self):
        tokens=await self.token()
        self.s.access(self.a,"http","read",15)
        before=self.s.state(self.a)["works"]
        old=now()+consent.DAY-10000
        ceiling=now()+29*consent.DAY
        with self.s.db(True) as db:
            db.execute("UPDATE oauth_grants SET expires=? WHERE kind='refresh'",(old,))
            db.execute("UPDATE oauth_clients SET expires=?",(ceiling,))
        with self.assertRaises(Fault):
            consent.extend_legacy(self.s,old+1)
        self.assertEqual(consent.extend_legacy(self.s,old),ceiling//1000*1000)
        self.assertEqual(consent.description(self.s)["expires"],ceiling//1000*1000)
        self.assertTrue(self.g.provider.verify("Bearer "+tokens["access_token"]))
        with self.assertRaises(Fault):
            consent.extend_legacy(self.s,old)
        self.assertEqual(before,self.s.state(self.a)["works"])
        consent.revoke_all(self.s)
        with self.assertRaises(Fault):
            consent.extend_legacy(self.s,old)
        self.assertFalse(self.g.provider.verify("Bearer "+tokens["access_token"]))

    async def test_two_chats_http_native_desktop_and_reopen(self):
        """Two saved-page hashes, one project, same owner, same OAuth token, opposing foreground."""
        token=(await self.token())["access_token"]
        self.s.access(self.a,"http","review")
        self.s.access(self.b,"http","read")
        desktop=Controller(Store(self.home))
        profile="9"*24
        def browser(n,route,ticket=None):
            msg={"type":"view","seq":n,"profile":profile,"at":now(),"route":route}
            if ticket:msg.update(type="pair",ticket=ticket)
            return handle(Store(self.home),msg)
        async def invoke(op,wid,**args):
            r=await self.mcp(token,call(op,work_ref=wid,**args))
            self.assertEqual(r.status_code,200)
            result=r.json()["result"]
            self.assertFalse(result.get("isError"),op)
            return json.loads(result["content"][0]["text"])
        async with self.g.router.lifespan_context(self.g.gateway.app):
            await self.mcp(token)
            for n,(wid,cp,route) in enumerate(((self.a,self.ca,"1"*64),(self.b,self.cb,"2"*64)),1):
                r=await invoke("pair_receipt",wid,checkpoint_ref=cp,request_key="samekey")
                receipt=r["receipt_link"].split("#")[1]
                self.assertEqual(browser(n,route,receipt)["status"],"paired")
            self.assertEqual(desktop.handle("state",{"work":self.a})["route_work"],self.b)
            # Page B is in front while page A finishes a delayed modification proposal.
            args=dict(checkpoint_ref=self.ca,request_key="fix-pa",reason="修正压力",
                      edits=[{"path":"units.py","old":"/ 10000","new":"/ 100000"}])
            p=await invoke("propose_patch",self.a,**args)
            self.assertEqual(p["state"],"pending")
            self.assertEqual((await invoke("propose_patch",self.a,**args))["plan_id"],p["plan_id"])
            self.assertFalse(desktop.handle("state",{"work":self.b})["plans"])
            self.assertEqual(desktop.handle("state",{"work":self.a})["plans"][0]["id"],p["plan_id"])
            applied=desktop.handle("decide",{"work":self.a,"plan":p["plan_id"],"accept":True})
            cp=applied["checkpoint_ref"]
            browser(3,"1"*64)
            b=await invoke("read_file",self.b,checkpoint_ref=self.cb,path="units.py")
            self.assertNotIn("100000",b["text"])
            self.assertEqual((await invoke("run_check",self.a,checkpoint_ref=cp,kind="pressure",path="units.py"))["passed"],8)
            await invoke("save_checkpoint",self.a,checkpoint_ref=cp,request_key="summary1",summary="A 校对完成")
        # Simulate previous-day activity, expiry and a new client process. Never change the system clock.
        with self.s.db(True) as c:
            c.execute("UPDATE calls SET start=start-3*86400000,finish=finish-3*86400000")
            c.execute("UPDATE works SET expires=0")
        self.g=OwnerGateway(Store(self.home),self.vault)
        self.h=await self.enterAsyncContext(httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self.g),
                          base_url=self.origin,follow_redirects=False))
        async with self.g.router.lifespan_context(self.g.gateway.app):
            expired=await self.mcp(token,call("resume_work",work_ref=self.a))
            self.assertTrue(expired.json()["result"]["isError"])
            self.s.access(self.a,"http","read")
            a=await invoke("resume_work",self.a)
            self.assertEqual((a["checkpoint_ref"],a["summary"]),(cp,"A 校对完成"))
            after=Controller(Store(self.home)).handle("state",{"work":self.a})
            self.assertEqual(after["route_work"],self.a)
            self.assertGreater(after["calls"][-1]["start"]-after["calls"][0]["start"],2*86400000)
            self.assertEqual(after["calls"][-1]["seq"],len(after["calls"]))
            self.assertEqual(self.ref(self.b),self.cb)

    @unittest.skipUnless(sys.platform=="win32","Windows DPAPI")
    async def test_production_vault_synthetic_registration(self):
        self.g=OwnerGateway(self.s)
        self.h=await self.enterAsyncContext(httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self.g),
                          base_url=self.origin,follow_redirects=False))
        t=await self.token()
        new=OwnerGateway(Store(self.home))
        self.assertTrue(new.provider.verify("Bearer "+t["access_token"]))
        self.assertIsNotNone(await new.provider.get_client(self.creds["client_id"]))
        with self.s.db() as c:
            blob=c.execute("SELECT protected FROM oauth_clients").fetchone()[0]
            self.assertNotIn(self.creds["client_secret"].encode(),blob)
