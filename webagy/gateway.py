"""ASGI resource server for an external OAuth 2.1 authorization server.
No listener, tunnel, interactive login, redirect handler or remote key download.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse, Response

from .guard import DATA, require
from .mcp_server import server
from .store import Store

META = "/.well-known/oauth-protected-resource/mcp"


@dataclass(frozen=True)
class Policy:
    origin: str
    issuer: str
    subject: str
    client_id: str
    public_key: bytes

    def __post_init__(self):
        require(re.fullmatch(r"https://[A-Za-z0-9.-]+",self.origin) and "." in self.origin,
                "HOST","只支持一个固定的 HTTPS 域名")
        iss = urlsplit(self.issuer)
        require(iss.scheme=="https" and iss.hostname and not iss.username and not iss.password and
                not iss.query and not iss.fragment and self.subject and self.client_id,"ISSUER","授权服务器配置不完整")
        pk = load_pem_public_key(self.public_key)
        require(isinstance(pk,RSAPublicKey) and pk.key_size>=2048,"KEY","需要已核实的 RSA 公钥")

    @property
    def audience(self):
        return self.origin + "/mcp"

    def verify(self, header):
        if not 32 < len(header) <= 8192 or not header.startswith("Bearer "):
            return False
        try:
            value = jwt.decode(header[7:],self.public_key,algorithms=["RS256"],audience=self.audience,
                        issuer=self.issuer,subject=self.subject,options={"require":["sub","exp","iat","aud","iss","scope","client_id"],
                        "strict_aud":True})
            return (value["client_id"] == self.client_id and "webagy" in value["scope"].split()
                    and type(value["exp"]) is int and type(value["iat"]) is int
                    and 0 < value["exp"]-value["iat"] <= 3600)
        except (jwt.InvalidTokenError,ValueError,TypeError,AttributeError,OverflowError):
            return False


class Gateway:
    def __init__(self,store,policy):
        self.policy = policy
        self.host = urlsplit(policy.origin).netloc
        self.prefix=getattr(store,"prefix","")
        if getattr(store,"unified",False):
            tools=server(store.owner,"http",site=policy.origin,files=store)
        else:
            tools=server(store,"http",site=policy.origin)
        self.meta="/.well-known/oauth-protected-resource"+self.prefix+"/mcp"
        self.app = tools.streamable_http_app(
            streamable_http_path="/mcp",json_response=True,stateless_http=True,
            max_request_body_size=320*1024,host=self.host,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
                allowed_hosts=[self.host], allowed_origins=[]))
        self.router = self.app.router

    async def __call__(self,scope,receive,send):
        if scope["type"]=="lifespan":
            return await self.app(scope,receive,send)
        if scope["type"]!="http":
            return await send({"type":"websocket.close","code":1008})
        headers = {}
        for k,v in scope["headers"]:
            if k.lower() in (b"authorization",b"host",b"origin",b"content-encoding",b"content-type"):
                headers.setdefault(k.lower(),[]).append(v.decode("latin1"))
        path = scope["path"]
        p = self.policy
        if (scope.get("scheme")!="https" or headers.get(b"host") != [self.host] or
                scope.get("query_string") or b"origin" in headers):
            res = Response(status_code=403)
        elif path in (META,"/.well-known/oauth-protected-resource") and scope["method"]=="GET":
            res = JSONResponse({"resource":p.audience, "authorization_servers":[p.issuer],"resource_name":"WebAGY",
                                "scopes_supported":["webagy"],"bearer_methods_supported":["header"]})
        elif path != "/mcp":
            res = Response(status_code=404)
        elif scope["method"]!="POST":
            res = Response(status_code=405,headers={"Allow":"POST"})
        elif (len(headers.get(b"authorization",[]))!=1 or not p.verify(headers[b"authorization"][0])):
            res = Response(status_code=401,headers={
                "WWW-Authenticate":f'Bearer resource_metadata="{p.origin}{self.meta}", scope="webagy"',
                "Cache-Control":"no-store"})
        elif b"content-encoding" in headers or len(headers.get(b"content-type",[]))!=1:
            res = Response(status_code=415)
        else:
            # The SDK and tools never need an OAuth token, a cookie or forwarded identity.
            cleaned = dict(scope)
            cleaned["headers"] = [(k,v) for k,v in scope["headers"] if k.lower() in
                                  (b"host",b"content-type",b"accept",b"content-length",b"mcp-protocol-version",
                                   b"mcp-method",b"mcp-name")]
            if not hasattr(p,"tool_used"):
                return await self.app(cleaned,receive,send)
            # This transport produces a single JSON reply. Inspect only its MCP
            # envelope, never store the body, tool inputs or Authorization header.
            body=bytearray()
            success=False
            async def observe(msg):
                nonlocal success
                if msg["type"]=="http.response.start":
                    success=msg["status"]==200
                elif success and msg["type"]=="http.response.body":
                    chunk=msg.get("body",b"")
                    if len(body)+len(chunk)>384*1024:
                        success=False
                    else:
                        body.extend(chunk)
                await send(msg)
            from .project import CLIENT
            token=CLIENT.set(p.binding(headers[b"authorization"][0]) if hasattr(p,"binding") else None)
            try:
                await self.app(cleaned,receive,observe)
            finally:
                CLIENT.reset(token)
            if success and body:
                try:
                    response=json.loads(body).get("result")
                    if isinstance(response,dict) and response.get("content") and not response.get("isError"):
                        p.tool_used(headers[b"authorization"][0])
                except (ValueError,AttributeError,RecursionError,sqlite3.Error):
                    # Failure to record activity keeps the earlier, shorter deadline.
                    pass
            return
        return await res(scope,receive,send)


def create_app():
    """Explicit future deployment entry point. Missing or malformed config fails closed."""
    cfg = DATA/"oauth.json"
    require(cfg.is_file(),"UNCONFIGURED","尚未配置外部 OAuth，HTTP 入口保持关闭")
    settings = json.loads(cfg.read_text(encoding="utf-8-sig"))
    key = (DATA/"issuer-public.pem").read_bytes()
    policy = Policy(public_key=key,**settings)
    return Gateway(Store(),policy)
