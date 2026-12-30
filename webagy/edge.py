"""Narrow ASGI boundary for a loopback-only cloudflared origin. No administrative routes."""
from __future__ import annotations

import asyncio
import json
import time
from collections import OrderedDict, deque
from ipaddress import ip_address

from starlette.responses import Response
from .gateway import META
from .identity import PUBLIC, public_response

PATHS = {"/mcp",META,"/.well-known/oauth-protected-resource",
         "/.well-known/oauth-authorization-server","/authorize","/consent","/register","/token","/revoke"}|PUBLIC
HEADERS = {b"host",b"origin",b"content-length",b"content-type",b"authorization",
           b"accept",b"mcp-protocol-version",b"mcp-method",b"mcp-name"}
CONTROL = {b"cf-visitor", b"x-forwarded-proto", b"cf-connecting-ip", b"content-encoding"}
HARDEN = {b"cache-control":b"private, no-store, no-transform, max-age=0",b"pragma":b"no-cache",
          b"referrer-policy":b"no-referrer",b"x-content-type-options":b"nosniff",
          b"strict-transport-security":b"max-age=86400",b"x-robots-tag":b"noindex, nofollow",
          b"x-frame-options":b"DENY"}


class Limits:
    def __init__(self):
        self.buckets=OrderedDict()

    def allowed(self,ip,path):
        key="link" if path in ("/register","/authorize","/consent") else "rpc"
        t=time.monotonic()
        for k,maximum in [(("*",key),120 if key=="link" else 1200),
                          ((ip,key),30 if key=="link" else 480)]:
            q=self.buckets.setdefault(k,deque())
            self.buckets.move_to_end(k)
            while q and q[0]<=t-60:
                q.popleft()
            if len(q)>=maximum:
                return False
            q.append(t)
        while len(self.buckets)>2048:
            self.buckets.popitem(last=False)
        return True


class Edge:
    def __init__(self,app,record=lambda *args:None):
        self.app,self.record=app,record
        self.host=app.gateway.host.encode("ascii")
        self.limits=Limits()

    async def __call__(self,scope,receive,send):
        if scope["type"]=="lifespan":
            return await self.app(scope,receive,send)
        if scope["type"]!="http":
            return await send({"type":"websocket.close","code":1008})
        path=scope["path"]
        phase=path if path in PATHS else "other"
        method=scope["method"]
        features=[]
        sent=False
        async def safe(msg):
            nonlocal sent
            if msg["type"]=="http.response.start":
                sent=True
                headers=[(k,v) for k,v in msg.get("headers",[]) if k.lower() not in HARDEN
                         and not k.lower().startswith((b"set-cookie",b"access-control-"))]
                policy=HARDEN
                if path=="/consent" and method=="GET":
                    # Browsers may emit Origin: null on a form POST from a
                    # no-referrer page. Preserve same-origin proof only here.
                    policy={**HARDEN,b"referrer-policy":b"same-origin"}
                msg["headers"]=headers+list(policy.items())
                self.record(phase,msg["status"],features)
            await send(msg)
        async def fail(status):
            return await Response(status_code=status,headers={"Retry-After":"60"} if status==429 else {})(scope,receive,safe)
        if path not in PATHS or scope.get("raw_path",path.encode())!=path.encode():
            return await fail(404)
        if method not in ("GET","POST") and not (method=="HEAD" and path in PUBLIC):
            return await fail(405)
        raw={}
        for k,v in scope["headers"]:
            k=k.lower()
            if k in HEADERS|CONTROL:
                if k in raw:
                    return await fail(400)
                raw[k]=v
        if not scope.get("client") or scope["client"][0]!="127.0.0.1" or raw.get(b"host")!=self.host:
            return await fail(403)
        if raw.get(b"x-forwarded-proto")!=b"https":
            return await fail(403)
        try:
            ip=str(ip_address(raw[b"cf-connecting-ip"].decode("ascii")))
            if json.loads(raw[b"cf-visitor"]).get("scheme")!="https":
                return await fail(403)
        except (KeyError,ValueError,AttributeError,RecursionError):
            return await fail(403)
        if not self.limits.allowed(ip,path):
            return await fail(429)
        if b"content-encoding" in raw:
            return await fail(415)
        if path in PUBLIC:
            if scope.get("query_string") or raw.get(b"content-length",b"0")!=b"0":
                return await fail(400)
            return await public_response(path,method)(scope,receive,safe)
        maxbytes=(320*1024 if path=="/mcp" else 16384) if method=="POST" else 0
        length=raw.get(b"content-length",b"0")
        if not length.isdigit() or len(length)>8 or int(length)>maxbytes:
            return await fail(413)
        if path=="/mcp" and method=="POST" and b"authorization" not in raw:
            # Respond to the OAuth challenge without parsing or logging the untrusted body.
            body=b""
        else:
            body=bytearray()
            try:
                async with asyncio.timeout(15):
                    while True:
                        msg=await receive()
                        if msg["type"]!="http.request":
                            return
                        body.extend(msg.get("body",b""))
                        if len(body)>maxbytes:
                            return await fail(413)
                        if not msg.get("more_body"):
                            break
            except TimeoutError:
                return await fail(408)
        # Record only allowlisted categories. Never log URLs, identifiers, actual
        # headers, request/response content, OAuth state, codes or tool arguments.
        if path in ("/mcp","/register") and body:
            try:
                obj=json.loads(body)
                if isinstance(obj,dict) and path=="/mcp":
                    op=obj.get("method")
                    if op in ("initialize","notifications/initialized","tools/list","tools/call","ping"):
                        features.append(op)
                elif isinstance(obj,dict):
                    auth=obj.get("token_endpoint_auth_method")
                    if auth in ("client_secret_basic","client_secret_post","none"):
                        features.append(auth)
                    uris=obj.get("redirect_uris")
                    if type(uris) is list:
                        from .consent import google_redirect
                        features.append("relays:"+str(len(uris)))
                        features.append("prod:"+str(sum(google_redirect(v) for v in uris)))
                        features.append("other:"+str(sum(not google_redirect(v,registration=True) for v in uris)))
                    if set(obj.get("grant_types") or [])=={"authorization_code","refresh_token"}:
                        features.append("code+refresh")
                    for field in ("scope","grant_types","response_types"):
                        if field in obj:
                            features.append(field)
            except (ValueError,RecursionError,TypeError):
                pass
        if path=="/authorize":
            keys={s.split(b"=",1)[0] for s in scope.get("query_string",b"").split(b"&")}
            features.extend(k for k in ("resource","scope","state","code_challenge","code_challenge_method")
                            if k.encode() in keys)
        if path=="/token":
            if b"authorization" in raw:
                features.append("auth-header")
            keys={s.split(b"=",1)[0] for s in bytes(body).split(b"&")}
            features.extend(k for k in ("client_id","client_secret","code_verifier","refresh_token","resource")
                            if k.encode() in keys)
        clean=dict(scope,scheme="https",headers=[(k,v) for k,v in raw.items() if k in HEADERS])
        replayed=False
        async def replay():
            nonlocal replayed
            if replayed:
                return await receive()
            replayed=True
            return {"type":"http.request","body":bytes(body),"more_body":False}
        try:
            return await self.app(clean,replay,safe)
        except Exception:
            if not sent:
                return await fail(500)
            raise
