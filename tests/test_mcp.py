import asyncio
import json
import subprocess
import sys
import time
import unittest

import httpx2
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization

from webagy.gateway import Gateway,Policy,META
from webagy.guard import ROOT
from webagy.mcp_server import server
from .support import Fixture

VER = "2025-11-25"
INIT = {"jsonrpc":"2.0","id":1,"method":"initialize",
        "params":{"protocolVersion":VER,"capabilities":{},"clientInfo":{"name":"offline-test","version":"1"}}}
READY = {"jsonrpc":"2.0","method":"notifications/initialized"}
LIST = {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}


def call(tool,**args):
    return {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":tool,"arguments":args}}


def in_app(test):
    async def wrap(self):
        async with self.g.router.lifespan_context(self.g.app):
            await test(self)
    return wrap


class TestHTTP(Fixture,unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s.access(self.a,"http","read")
        self.private = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        pub = self.private.public_key().public_bytes(serialization.Encoding.PEM,
                                                serialization.PublicFormat.SubjectPublicKeyInfo)
        self.p = Policy("https://test.webagy.invalid","https://issuer.webagy.invalid","owner","gemini",pub)
        self.g = Gateway(self.s,self.p)
        self.h = await self.enterAsyncContext(httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self.g),
                           base_url=self.p.origin,headers={"Accept":"application/json, text/event-stream"}))
        self.auth = {"Authorization":self.token(), "MCP-Protocol-Version":VER}

    def token(self,**changes):
        t = int(time.time())
        return "Bearer "+jwt.encode({"iss":self.p.issuer, "aud":self.p.audience, "sub":"owner","client_id":"gemini",
                                    "scope":"webagy","exp":t+600,"iat":t,**changes},self.private,algorithm="RS256")

    async def request(self, obj):
        r = await self.h.post("/mcp",json=obj,headers=self.auth)
        self.assertIn(r.status_code,(200,202),r.text)
        return r.json()["result"] if r.status_code==200 else None

    @in_app
    async def test_handshake(self):
        res = await self.request(INIT)
        self.assertEqual(res["protocolVersion"],VER)
        self.assertEqual(res["serverInfo"]["icons"],[{"src":self.p.origin+"/webagy.png","mimeType":"image/png","sizes":["128x128"]}])
        self.assertEqual(res["serverInfo"]["websiteUrl"],self.p.origin+"/")
        await self.request(READY)
        tools = {t["name"]:t for t in (await self.request(LIST))["tools"]}
        self.assertEqual(len(tools),18)
        for tool in ("apply_project_patch","run_project_tests"):
            self.assertTrue(tools[tool]["annotations"]["destructiveHint"])
            self.assertTrue(tools[tool]["annotations"]["openWorldHint"])
        self.assertNotIn("shell_exec",tools)
        self.assertTrue(tools["read_file"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["propose_patch"]["annotations"]["destructiveHint"])
        self.assertFalse(tools["propose_patch"]["annotations"]["readOnlyHint"])
        r = await self.request(call("resume_work",work_ref=self.a))
        self.assertEqual(len(r["content"]),1)
        self.assertEqual(r["content"][0]["type"],"text")
        self.assertNotIn("structuredContent",r)
        self.assertEqual(json.loads(r["content"][0]["text"])["checkpoint_ref"],self.ca)
        r = await self.request(call("read_file",work_ref=self.a,checkpoint_ref=self.ca,path="units.py"))
        self.assertIn("pa_to_bar",r["content"][0]["text"])
        r = await self.request(call("batch_read",work_ref=self.a,checkpoint_ref=self.ca,
                                    slices=[{"path":"units.py"},{"path":"README.md"}]))
        self.assertEqual(len(json.loads(r["content"][0]["text"])["slices"]),2)
        r = await self.request(call("resume_work",work_ref=self.b))
        self.assertTrue(r["isError"])
        self.assertEqual(len(self.s.state(self.b)["calls"]),0)

    @in_app
    async def test_change_and_revoke(self):
        self.s.access(self.a,"http","auto")
        body = call("propose_patch",work_ref=self.a,checkpoint_ref=self.ca,request_key="edit-001",
                    reason="修正单位",edits=[{"path":"units.py","old":"/ 10000","new":"/ 100000"}])
        r = await self.request(body)
        self.assertEqual(json.loads(r["content"][0]["text"])["state"],"applied")
        self.s.access(self.a,"local")
        self.assertTrue((await self.request(body))["isError"])

    @in_app
    async def test_authentication(self):
        missing = await self.h.post("/mcp",json=INIT)
        self.assertEqual(missing.status_code,401)
        self.assertIn(META,missing.headers["WWW-Authenticate"])
        self.assertEqual((await self.h.get(META)).json()["resource"],self.p.audience)
        for changes in [dict(sub="B"),dict(client_id="other"),dict(iss="x"),dict(aud="bad"),
                        dict(scope="other"),dict(exp=1),dict(iat=0),dict(aud=[self.p.audience])]:
            r = await self.h.post("/mcp",json=INIT,headers={"Authorization":self.token(**changes)})
            self.assertEqual(r.status_code,401,changes)
        for name in ("/admin","/native","/ui","/mcp/approve","/"):
            self.assertEqual((await self.h.get(name,headers=self.auth)).status_code,404)
        self.assertEqual((await self.h.post("/mcp?secret=x",json=INIT,headers=self.auth)).status_code,403)
        self.assertEqual((await self.h.get("/mcp",headers=self.auth)).status_code,405)
        for bad in [{"Host":"other.invalid"},{"Origin":"https://web.invalid"}]:
            self.assertEqual((await self.h.post("/mcp",json=INIT,headers={**self.auth,**bad})).status_code,403)


class TestStdio(Fixture,unittest.TestCase):
    def test_raw_stdio_subprocess(self):
        self.s.access(self.a,"stdio","read")
        body = [INIT,READY,LIST,call("resume_work",work_ref=self.a)]
        async def exercise():
            r = await asyncio.create_subprocess_exec(sys.executable,"-B","-X","utf8","-m","webagy.mcp_server",
                "--test-data",str(self.home),cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            res = {}
            try:
                for message in body:
                    r.stdin.write(json.dumps(message).encode()+b"\n")
                    await r.stdin.drain()
                    if "id" in message:
                        line = await asyncio.wait_for(r.stdout.readline(),35)
                        x = json.loads(line)
                        res[x["id"]] = x
                r.stdin.close()
                await asyncio.wait_for(r.wait(),10)
                self.assertEqual(r.returncode,0)
                return res
            finally:
                if r.returncode is None:
                    r.kill()
                    await r.wait()
        res = asyncio.run(exercise())
        self.assertEqual(res[1]["result"]["protocolVersion"],VER)
        self.assertEqual(len(res[2]["result"]["tools"]),18)
        self.assertIn(self.a,res[3]["result"]["content"][0]["text"])
