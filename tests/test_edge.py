"""Local regression coverage for the exact HTTP edge used in live mode."""
import base64
import hashlib
import html
import json
import re
import secrets
import unittest
from urllib.parse import parse_qs, urlsplit

import httpx2

from webagy import consent,live
from webagy.edge import Edge, Limits
from webagy.engine import Engine
from webagy.guard import Fault
from webagy.owner_oauth import OwnerGateway
from .support import Fixture
from .test_oauth import MemoryVault
from .test_mcp import INIT, LIST, call


class LiveEdge(Fixture,unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.base="https://webagy.example.invalid"
        self.callback="https://oauth-redirect.googleusercontent.com/a/gemini-session-1"
        (self.home/"owner.json").write_text(json.dumps({"origin":self.base,"redirect_uri":"google-dcr"}))
        self.g=OwnerGateway(self.s,MemoryVault())
        self.events=[]
        self.app=Edge(self.g,lambda *ev:self.events.append(ev))
        self.cf={"CF-Connecting-IP":"192.0.2.8","CF-Visitor":'{"scheme":"https"}',
                 "X-Forwarded-Proto":"https","Accept":"application/json, text/event-stream"}
        self.client=await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app,client=("127.0.0.1",12345)),
            base_url=self.base,headers=self.cf,follow_redirects=False))
        self.reg={"redirect_uris":[self.callback],"token_endpoint_auth_method":"client_secret_basic"}
        self.pkce=secrets.token_urlsafe(48)
        self.challenge=base64.urlsafe_b64encode(hashlib.sha256(self.pkce.encode()).digest()).decode().rstrip("=")
        self.state=secrets.token_urlsafe(30)

    async def register(self):
        proof=consent.arm(self.s)["code"]
        reg=await self.client.post("/register",json=self.reg)
        self.assertEqual(reg.status_code,201)
        c=reg.json()
        self.auth="Basic "+base64.b64encode((c["client_id"]+":"+c["client_secret"]).encode()).decode()
        self.q={"client_id":c["client_id"],"code_challenge":self.challenge,"code_challenge_method":"S256",
                "response_type":"code","state":self.state,"redirect_uri":self.callback}
        return proof

    async def approve(self):
        proof=await self.register()
        r=await self.client.get("/authorize",params=self.q)
        self.assertEqual(r.status_code,302)
        self.assertTrue(r.headers["location"].startswith(self.base+"/consent?"))
        flow=parse_qs(urlsplit(r.headers["location"]).query)["flow"][0]
        r=await self.client.post("/consent",data={"flow":flow,"approval":proof.lower()},
                                 headers={"Origin":self.base})
        self.assertEqual(r.status_code,303)
        self.assertTrue(r.headers["location"].startswith(self.callback+"?"))
        params=parse_qs(urlsplit(r.headers["location"]).query)
        self.assertEqual(params["state"],[self.state])
        return {"code":params["code"][0],"grant_type":"authorization_code",
                "code_verifier":self.pkce,"redirect_uri":self.callback}

    async def test_roundtrip_basic_no_resource_revoke_and_no_sensitive_logging(self):
        async with self.g.router.lifespan_context(self.g.gateway.app):
            form=await self.approve()
            h={"Authorization":self.auth}
            r=await self.client.post("/token",data=form,headers=h)
            self.assertEqual(r.status_code,200)
            t=r.json()
            self.assertIn("no-store",r.headers["cache-control"])
            self.assertNotIn("set-cookie",r.headers)
            headers={"Authorization":"Bearer "+t["access_token"]}
            self.s.access(self.a,"http","read")
            for body in (INIT,LIST,call("resume_work",work_ref=self.a)):
                res=await self.client.post("/mcp",json=body,headers=headers)
                self.assertEqual(res.status_code,200)
                self.assertFalse(res.json()["result"].get("isError"))
            res=await self.client.post("/revoke",data={"token":t["refresh_token"]},headers=h)
            self.assertEqual(res.status_code,200)
            self.assertEqual((await self.client.post("/mcp",json=LIST,headers=headers)).status_code,401)
            dump=json.dumps(self.events)
            for x in (self.q["client_id"],self.state,self.callback,self.auth,form["code"],self.pkce,
                      t["access_token"],t["refresh_token"],self.a,self.cf["CF-Connecting-IP"]):
                self.assertNotIn(x,dump)

    async def test_redirect_guard_checks_original_text_and_exact_pin(self):
        consent.arm(self.s)
        for uri in ("https://oauth-redirect.googleusercontent.com:443/a/test",
                    "https://oauth-redirect.googleusercontent.com/a/test/../x",
                    "https://oauth-redirect.googleusercontent.com.evil.invalid/r/example",
                    "https://oauth-redirect-sandbox.googleusercontent.com/r/test",self.callback+"?key=value",
                    self.callback+"%2fescape",self.callback+"#x",self.callback+"/anything"):
            res=await self.client.post("/register",json={"redirect_uris":[uri]})
            self.assertEqual(res.status_code,400)
        await self.register()
        for change in ({"redirect_uri":self.callback+"2"},{"resource":"https://wrong.invalid/mcp"},
                       {"code_challenge_method":"plain"},{"scope":"other"}):
            res=await self.client.get("/authorize",params={**self.q,**change})
            self.assertFalse(res.headers.get("location","").startswith(self.base+"/consent"))

    async def test_basic_reject_multiple_auth_and_wrong_client(self):
        form=await self.approve()
        h={"Authorization":self.auth}
        for changes in ({"client_id":"other"},{"client_secret":"other"},{"redirect_uri":self.callback+"2"},
                        {"resource":"https://wrong.invalid/mcp"}):
            res=await self.client.post("/token",headers=h,data={**form,**changes})
            self.assertIn(res.status_code,[400,401,403])
        self.assertEqual((await self.client.post("/token",headers=h,data=form)).status_code,200)

    async def test_google_multiple_official_relays_pin_to_single_production_uri(self):
        alternatives=[f"https://oauth-redirect{suffix}.googleusercontent.com/{route}/gemini-session-1"
                      for suffix in ("","-test","-sandbox") for route in ("a","r")]
        self.reg["redirect_uris"]=alternatives
        consent.arm(self.s)
        denied=await self.client.post("/register",json={**self.reg,"redirect_uris":alternatives+["https://bad.invalid/r/id"]})
        self.assertEqual(denied.status_code,400)
        form=await self.approve()
        h={"Authorization":self.auth}
        for other in alternatives[1:]:
            res=await self.client.post("/token",headers=h,data={**form,"redirect_uri":other})
            self.assertIn(res.status_code,[400,403])
        self.assertEqual((await self.client.post("/token",headers=h,data=form)).status_code,200)
        consent.arm(self.s)
        res=await self.client.get("/authorize",params={**self.q,"redirect_uri":alternatives[-1]})
        self.assertEqual(res.status_code,403)

    async def test_only_loopback_tls_proxy_and_fixed_route(self):
        for bad in ({"CF-Visitor":'{"scheme":"http"}'},{"X-Forwarded-Proto":"http"},
                    {"CF-Connecting-IP":"invalid"},{"Host":"example.invalid"},{"Origin":self.base}):
            r=await self.client.get("/.well-known/oauth-authorization-server",headers=bad)
            self.assertEqual(r.status_code,403)
        for path in ("/admin","/token/test","/%6dcp","/desktop","/assets/WebAGY-Connected.png","/local/owner.json"):
            self.assertEqual((await self.client.get(path)).status_code,404)
        self.assertEqual((await self.client.post("/register",content=b"0"*16385)).status_code,413)
        r=await self.client.post("/mcp",json=INIT)
        self.assertEqual(r.status_code,401)
        self.assertIn("resource_metadata",r.headers["www-authenticate"])
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self.app,client=("192.0.2.1",54321)),
                                   base_url=self.base,headers=self.cf) as outside:
            self.assertEqual((await outside.get("/.well-known/oauth-authorization-server")).status_code,403)

    async def test_app_brand_only_static_fixed_assets(self):
        r=await self.client.get("/")
        self.assertEqual(r.status_code,200)
        self.assertIn('rel="icon"',r.text)
        self.assertIn("no-transform",r.headers["cache-control"])
        self.assertIn("default-src 'none'",r.headers["content-security-policy"])
        self.assertNotIn("<script",r.text)
        self.assertNotIn("<form",r.text)
        self.assertNotIn("localhost",r.text)
        for path,magic in (("/webagy.png",b"\x89PNG"),("/favicon.ico",b"\x00\x00\x01\x00")):
            data=await self.client.get(path)
            self.assertEqual(data.status_code,200)
            self.assertTrue(data.content.startswith(magic))
            self.assertLess(len(data.content),1024*1024)
            self.assertEqual((await self.client.head(path)).headers["content-length"],str(len(data.content)))
            self.assertEqual((await self.client.post(path)).status_code,405)
            self.assertEqual((await self.client.get(path+"?file=local")).status_code,400)
        self.assertEqual((await self.client.post("/mcp",json=INIT)).status_code,401)

    async def test_local_trial_never_grants_an_existing_work(self):
        a=live.trial(self.s)
        b=live.trial(self.s)
        self.assertNotEqual(a,b)
        self.assertEqual(live.trial_status(self.s)["id"],b)
        state=self.s.state(b)
        self.assertEqual(state["files"],["sample.csv"])
        work={w["id"]:w for w in state["works"]}
        self.assertEqual(work[b]["mode"],"read")
        self.assertEqual(work[self.a]["access"],"local")
        self.assertFalse(live.status(self.home)["available"])
        with self.assertRaises(Fault):
            live.begin(self.home)

    async def test_trial_proof_requires_a_successful_remote_sample_read(self):
        wid=live.trial(self.s)
        local,remote=Engine(self.s),Engine(self.s,"http")
        ck=local.call("resume_work",wid)["checkpoint_ref"]
        args={"checkpoint_ref":ck,"path":"sample.csv"}
        local.call("read_file",wid,**args)
        before=live.trial_status(self.s)
        self.assertFalse(before["opened"] or before["read"] or before["sample"])
        remote.call("resume_work",wid)
        with self.assertRaises(Fault):
            remote.call("read_file",wid,checkpoint_ref=ck,path="missing.csv")
        partial=live.trial_status(self.s)
        self.assertTrue(partial["opened"])
        self.assertFalse(partial["read"] or partial["sample"])
        sample=remote.call("read_file",wid,**args)["text"]
        after=live.trial_status(self.s)
        self.assertTrue(after["read"])
        self.assertRegex(after["sample"],r"^AGY-[0-9A-F]{10}$")
        self.assertIn(after["sample"],sample)
        self.assertNotIn("100000,0.805,1.721",json.dumps(after))
        self.s.access(wid,"local")
        self.assertEqual(live.trial_status(self.s)["expires"],0)
        self.assertEqual(live.trial_status(self.s)["sample"],after["sample"])
        fresh=live.trial(self.s)
        self.assertIsNone(live.trial_status(self.s)["sample"])
        self.s.access(fresh,"http","review",60)
        self.assertEqual(live.trial_status(self.s)["expires"],0)

    async def test_registration_limits_are_separate_from_mcp(self):
        limiter=Limits()
        for _ in range(30):
            self.assertTrue(limiter.allowed("192.0.2.100","/register"))
        self.assertFalse(limiter.allowed("192.0.2.100","/register"))
        self.assertTrue(limiter.allowed("192.0.2.100","/mcp"))

    async def test_registration_before_code_does_not_grant_access(self):
        self.assertEqual((await self.client.post("/register",json=self.reg)).status_code,400)
        consent.prepare_registration(self.s)
        reg=await self.client.post("/register",json=self.reg)
        self.assertEqual(reg.status_code,201)
        client=reg.json()
        params={"client_id":client["client_id"],"code_challenge":self.challenge,"code_challenge_method":"S256",
                "response_type":"code","state":self.state,"redirect_uri":self.callback}
        r=await self.client.get("/authorize",params=params)
        self.assertEqual(r.status_code,302)
        url=r.headers["location"]
        self.assertEqual((await self.client.get(url)).status_code,200)
        flow=parse_qs(urlsplit(url).query)["flow"][0]
        h={"Origin":self.base}
        bad=await self.client.post("/consent",data={"flow":flow,"approval":"not-a-valid-code"},headers=h)
        self.assertEqual(bad.status_code,403)
        self.assertEqual(consent.description(self.s)["grants"],0)
        code=consent.arm(self.s)["code"]
        good=await self.client.post("/consent",data={"flow":flow,"approval":code},headers=h)
        self.assertEqual(good.status_code,303)
        self.assertEqual((await self.client.post("/consent",data={"flow":flow,"approval":code},headers=h)).status_code,403)
        self.assertEqual((await self.client.post("/register",json=self.reg)).status_code,201)
        consent.revoke_all(self.s)
        self.assertEqual((await self.client.post("/register",json=self.reg)).status_code,400)

    async def test_html_owner_handoff_google_relays_form_origin_and_exchange(self):
        self.reg["token_endpoint_auth_method"]="client_secret_post"
        self.reg["redirect_uris"]=[f"https://oauth-redirect{suffix}.googleusercontent.com/{path}/gemini-session-1"
                                   for suffix in ("","-sandbox","-test") for path in ("r","a")]
        self.state="state+/a%?&x=<bad>\""
        proof=await self.register()
        self.q.update(resource=self.base+"/mcp",scope="webagy")
        r=await self.client.get("/authorize",params=self.q)
        form=await self.client.get(r.headers["location"])
        self.assertEqual(form.headers["referrer-policy"],"same-origin")
        self.assertIn("form-action 'self'",form.headers["content-security-policy"])
        fields={"flow":parse_qs(urlsplit(r.headers["location"]).query)["flow"][0],"approval":proof}
        headers={"Origin":self.base,"Accept":"text/html,application/xhtml+xml"}
        page=await self.client.post("/consent",data=fields,headers=headers)
        self.assertEqual(page.status_code,200)
        self.assertEqual(page.headers["referrer-policy"],"no-referrer")
        self.assertNotIn("<bad>",page.text)
        self.assertNotIn(proof,page.text)
        self.assertNotIn("<script",page.text)
        dest=html.unescape(re.search('href="([^"]+)"',page.text)[1])
        self.assertTrue(dest.startswith(self.callback+"?"))
        self.assertIn('content="0;url='+html.escape(dest,quote=True)+'"',page.text)
        args=parse_qs(urlsplit(dest).query)
        self.assertEqual(args["state"],[self.state])
        cid,password=base64.b64decode(self.auth.split()[1]).decode().split(":",1)
        exchange={"code":args["code"][0],"client_id":cid,"client_secret":password,
                  "code_verifier":self.pkce,"redirect_uri":self.callback,"grant_type":"authorization_code"}
        self.assertEqual((await self.client.post("/token",data=exchange)).status_code,200)
        self.assertEqual((await self.client.post("/consent",data=fields,headers=headers)).status_code,403)
