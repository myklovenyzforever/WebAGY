"""Optional self-hosted, private single-owner OAuth server using official MCP SDK handlers.
Routes exist only in this explicit factory. No server is started by the desktop.
"""
from __future__ import annotations

import base64
import hmac
import html
import json
import re
import secrets
from urllib.parse import parse_qs, urlencode, unquote

from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError,
    OAuthClientInformationFull, OAuthToken, RefreshToken, RegistrationError, TokenError)
from mcp.server.auth.routes import create_auth_routes
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from pydantic import AnyHttpUrl
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from . import consent
from .gateway import Gateway, META
from .guard import digest
from .store import Store, flag, now, one, set_flag

SECURE = {"Cache-Control":"no-store", "Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff",
          "Content-Security-Policy":"default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
          "X-Frame-Options":"DENY"}
SCOPE = "webagy"
SECOND = 1000
DAY = consent.DAY


def unique_fields(pairs):
    d=dict(pairs)
    if len(pairs)!=len(d):
        raise ValueError("duplicate key")
    return d


class WindowsVault:
    """Only protects this app's own SDK-issued confidential client registration."""
    def protect(self,data):
        import win32crypt
        return win32crypt.CryptProtectData(data,"WebAGY OAuth",None,None,None,1)

    def unprotect(self,data):
        import win32crypt
        return win32crypt.CryptUnprotectData(data,None,None,None,1)[1]


class Owner:
    def __init__(self,store,vault=None):
        origin,callback=consent.settings(store)
        self.store,self.origin,self.callback=store,origin,callback
        self.prefix=getattr(store,"prefix","")
        self.unified=getattr(store,"unified",False)
        self.issuer=origin+(self.prefix or "/")
        self.audience=origin+self.prefix+"/mcp"
        self.target=consent.audience(store,origin,callback)
        self.vault=vault or WindowsVault()
        consent.setup(store)

    def opened(self,c):
        return (flag(c,"oauth_target")==self.target and int(flag(c,"oauth_until","0"))>now()
                and int(flag(c,"oauth_attempts","0"))<5 and bool(flag(c,"oauth_approval")))

    def linking(self,c):
        return self.opened(c) or (self.callback=="google-dcr" and flag(c,"oauth_target")==self.target
                                  and int(flag(c,"oauth_register_until","0"))>now())

    def prune(self,c):
        for table in ("oauth_clients","oauth_flows","oauth_grants"):
            c.execute("DELETE FROM "+table+" WHERE expires<=?",(now(),))

    def accepts(self,uri):
        return consent.google_redirect(uri) and (self.callback=="google-dcr" or self.callback==uri)

    def allows_registration(self,uris):
        if type(uris) is not list or not 1<=len(uris)<=16:
            return False
        if self.callback!="google-dcr":
            return uris==[self.callback]
        # Google registers a set of account-linking relays. Accept only its
        # documented hosts. Authorization itself requires a production member.
        return (all(consent.google_redirect(v,registration=True) for v in uris)
                and any(self.accepts(v) for v in uris))

    async def register_client(self,client_info):
        uris=[str(v) for v in client_info.redirect_uris]
        if not self.allows_registration(uris):
            raise RegistrationError("invalid_redirect_uri","Use the documented Google relays including a production redirect.")
        if (not client_info.client_secret or type(client_info.client_secret_expires_at) is not int or
            client_info.client_secret_expires_at*SECOND<=now() or client_info.token_endpoint_auth_method not in
            ("client_secret_post","client_secret_basic") or client_info.scope!=SCOPE or
            set(client_info.grant_types)!={"authorization_code","refresh_token"}):
            raise RegistrationError("invalid_client_metadata","Use the confidential client profile.")
        with self.store.db(True) as c:
            self.prune(c)
            if self.linking(c) and one(c,"SELECT COUNT(*) FROM oauth_clients")[0]<12:
                protected=self.vault.protect(client_info.model_dump_json().encode("utf-8"))
                until=min(now()+consent.ABSOLUTE_DAYS*DAY,client_info.client_secret_expires_at*SECOND)
                c.execute("INSERT INTO oauth_clients VALUES(?,?,?,?)",
                          (client_info.client_id,protected,self.target,until))
                return
        # MCP SDK errors are frozen dataclasses. Raise outside the generator-based DB context.
        raise RegistrationError("invalid_client_metadata","Local authorization window closed.")

    async def get_client(self,client_id):
        with self.store.db() as c:
            row=one(c,"SELECT protected FROM oauth_clients WHERE id=? AND audience=? AND expires>?",
                    client_id,self.target,now())
            if row:
                return OAuthClientInformationFull.model_validate_json(self.vault.unprotect(row[0]))
        return None

    async def authorize(self,client,params):
        uri=str(params.redirect_uri)
        if (not self.accepts(uri) or uri not in [str(v) for v in client.redirect_uris] or
                not params.redirect_uri_provided_explicitly or
                params.scopes not in ([SCOPE],None,[]) or not params.state or len(params.state)>4096 or
                not re.fullmatch("[A-Za-z0-9_-]{43}",params.code_challenge or "")):
            raise AuthorizeError("invalid_request","Explicit redirect, state, scope and S256 PKCE required.")
        # A Google account-linking client can omit RFC 8707. There is only one resource.
        if params.resource!=self.audience and not (self.callback=="google-dcr" and params.resource is None):
            raise AuthorizeError("invalid_target","Use this MCP endpoint as resource.")
        params=params.model_copy(update={"resource":self.audience,"scopes":[SCOPE]})
        flow=secrets.token_urlsafe(32)
        with self.store.db(True) as c:
            self.prune(c)
            if self.linking(c) and one(c,"SELECT COUNT(*) FROM oauth_flows")[0]<20:
                c.execute("INSERT INTO oauth_flows VALUES(?,?,?,?,?,'login')",
                          (digest(flow),self.target,client.client_id,params.model_dump_json(),now()+300*SECOND))
                return self.origin+self.prefix+"/consent?"+urlencode({"flow":flow})
        raise AuthorizeError("access_denied","Local approval required.")

    async def approval(self,request:Request):
        failure=HTMLResponse("""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>WebAGY 授权</title>
        <body style="max-width:520px;margin:12vh auto;padding:20px;font:16px/1.8 sans-serif">
        <h2>本次授权未完成或已结束</h2><p>请先回 Gemini 查看是否已连接。连接码仅能使用一次。
        若已过期，请在 WebAGY 生成新码，再从 Gemini 重新发起授权。无需输入 Google 密码。</p></body></html>""",
        status_code=403,headers=SECURE)
        if request.method=="GET":
            flow=request.query_params.get("flow","")
            if not re.fullmatch("[A-Za-z0-9_-]{43}",flow):
                return failure
            with self.store.db() as c:
                if not self.linking(c) or not one(c,"""SELECT 1 FROM oauth_flows WHERE hash=? AND
                    audience=? AND stage='login' AND expires>?""",digest(flow),self.target,now()):
                    return failure
            file_warning=("<p><b>WebAGY · 项目与本机磁盘</b></p>"
                   "<p>此连接统一提供项目和文件工具。连接成功后将替换本机旧版连接，原 HTTP 工作和磁盘权限不会自动转移。"
                   "本机工作记录与文件保留。</p>"
                   "<p>打开 WebAGY → 这台电脑，使用「生成连接码」。未生成时可保持此页打开。已有连接码请勿更换。</p>"
                   "<p>磁盘访问默认关闭。请在 WebAGY → 这台电脑单独选择不开放、只读或读写。"
                   "开放后，文件名与内容可能发往 Google。只在此处使用桌面连接码，无需 Google 密码。</p>"
                   if self.unified else
                   "<p>仅连接本机单独开放的工作。新注册最长 90 天，连续 30 天没有成功调用工具就会到期。工作权限另行限时，桌面可随时撤销。无需 Google 密码。</p>"
                   "<p>打开 WebAGY → 插件 → 连接 Gemini Web。若没有看到连接码，请点「生成连接码」。已有码时不要换码。</p>")
            return HTMLResponse("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
            <meta name="viewport" content="width=device-width,initial-scale=1"><title>WebAGY 本机授权</title>
            <link rel="icon" type="image/png" sizes="128x128" href="/webagy.png">
            <style>body{background:#f5f5f6;font:16px/1.7 "Microsoft YaHei UI",sans-serif;color:#222}
            main{background:white;max-width:460px;margin:12vh auto;padding:30px;border-radius:18px}
            h1{font-size:21px}input,button{width:100%;padding:12px;box-sizing:border-box;border:1px solid #ddd;
            border-radius:10px;margin:8px 0;font:inherit}button{background:#202124;color:white;cursor:pointer}</style>
            <main><h1>连接到 WebAGY</h1><p><img width="18" height="18" src="/webagy.png" alt=""> Gemini Web · 个人自建连接，非 Google 登录页</p>
            <p>核对网址为 <b>"""+html.escape(self.origin)+"""</b>。若非你本人发起，请关闭此页。</p>
            """+file_warning+("<p>v4 可另行授权读取环境依赖并在离线副本运行 pytest、npm 测试和构建。npm 可启动受限子进程。不会安装依赖。</p>" if getattr(self.store,"environments",False) else "")+("<p>还提供本机 Git 审查、Python / Node.js 隔离运行、测试与通过后写入。开发权限需在桌面明确开启。GitHub CLI 联网只读查询单独授权。没有通用终端。</p>" if getattr(self.store,"development",False) else "")+"""
            <form method="post" action=\""""+self.prefix+"""/consent" autocomplete="off">
            <input type="hidden" name="flow" value='"""+html.escape(flow,quote=True)+"""'>
            <label>来自 WebAGY 桌面的 12 位一次性连接码<input required name="approval" type="password" minlength="12" maxlength="12" autocomplete="off" spellcheck="false" autocapitalize="characters"></label>
            <button type="submit">授权并返回 Google</button></form></main></html>""",headers=SECURE)
        if request.headers.get("origin")!=self.origin:
            return failure
        fields=await request.form()
        flow=fields.get("flow","")
        proof=fields.get("approval","")
        if not isinstance(flow,str) or not isinstance(proof,str):
            return failure
        code=secrets.token_urlsafe(32)
        with self.store.db(True) as c:
            row=one(c,"SELECT * FROM oauth_flows WHERE hash=? AND stage='login' AND expires>? AND audience=?",
                    digest(flow),now(),self.target)
            if not row or not self.opened(c):
                return failure
            if not proof.isascii() or not hmac.compare_digest(digest(proof.upper()),flag(c,"oauth_approval")):
                set_flag(c,"oauth_attempts",int(flag(c,"oauth_attempts","0"))+1)
                return failure
            params=AuthorizationParams.model_validate_json(row["params"])
            uri=str(params.redirect_uri)
            if not self.accepts(uri):
                return failure
            c.execute("DELETE FROM oauth_flows WHERE stage='login'")
            set_flag(c,"oauth_until",0)
            set_flag(c,"oauth_approval","")
            c.execute("INSERT INTO oauth_flows VALUES(?,?,?,?,?,'code')",
                      (digest(code),self.target,row["client"],row["params"],now()+60*SECOND))
        location=uri+"?"+urlencode({"code":code,"state":params.state})
        if "text/html" in request.headers.get("accept","").lower():
            # A form submission stays on this origin. Begin a new top-level
            # navigation only to the exact validated callback after consent.
            # Chromium can apply form-action to later hops of a 303 chain.
            dest=html.escape(location,quote=True)
            return HTMLResponse('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
                '<meta name="referrer" content="no-referrer"><title>返回 Gemini</title>'
                f'<meta http-equiv="refresh" content="0;url={dest}"></head>'
                '<body style="max-width:520px;margin:12vh auto;padding:20px;font:16px/1.8 sans-serif">'
                '<h2>WebAGY 本机确认完成</h2><p>请在 Gemini 中继续连接。若没有自动跳转，'
                f'<a href="{dest}" rel="noreferrer">点此返回 Gemini</a>。不要重复提交连接码。</p></body></html>',
                headers=SECURE)
        return RedirectResponse(location,status_code=303,headers=SECURE)

    async def load_authorization_code(self,client,authorization_code):
        with self.store.db() as c:
            row=one(c,"""SELECT * FROM oauth_flows WHERE hash=? AND audience=? AND client=?
                    AND stage='code' AND expires>?""",digest(authorization_code),self.target,client.client_id,now())
            if not row:
                return None
            p=AuthorizationParams.model_validate_json(row["params"])
            if str(p.redirect_uri) not in [str(v) for v in client.redirect_uris] or not self.accepts(str(p.redirect_uri)):
                return None
            return AuthorizationCode(code=authorization_code,scopes=[SCOPE],expires_at=row["expires"]/SECOND,
                 client_id=client.client_id,code_challenge=p.code_challenge,redirect_uri=p.redirect_uri,
                 redirect_uri_provided_explicitly=True,resource=self.audience,subject="desktop-owner")

    def issue(self,c,client,refresh=None):
        self.prune(c)
        t=now()
        access=secrets.token_urlsafe(40)
        client_until=one(c,"SELECT expires FROM oauth_clients WHERE id=? AND audience=?",
                         client.client_id,self.target)[0]//SECOND*SECOND
        if refresh is None:
            refresh=secrets.token_urlsafe(48)
            if self.unified:
                # An explicit consent + successful PKCE exchange is the only
                # cutover point. Failed registration and refresh leave grants alone.
                from .computer import disable
                disable(c)
                c.execute("DELETE FROM oauth_grants")
                c.execute("DELETE FROM oauth_flows")
                consent.unshare_http(c)
            c.execute("INSERT INTO oauth_grants VALUES(?,?,?,?,?,?)",
                (digest(refresh),self.target,client.client_id,digest(refresh),"refresh",
                 min(client_until,t+consent.IDLE_DAYS*DAY)))
        family=digest(refresh)
        until=min(client_until,one(c,"SELECT expires FROM oauth_grants WHERE hash=? AND kind='refresh'",family)[0])
        seconds=min(900,max(0,(until-t)//SECOND))
        # At most one previous bearer token can overlap during a legitimate refresh.
        c.execute("""DELETE FROM oauth_grants WHERE family=? AND kind='access' AND
                     (expires<? OR rowid NOT IN (SELECT rowid FROM oauth_grants WHERE family=?
                     AND kind='access' ORDER BY rowid DESC LIMIT 1))""",(family,t+870*SECOND,family))
        c.execute("INSERT INTO oauth_grants VALUES(?,?,?,?,?,?)",
              (digest(access),self.target,client.client_id,family,"access",t+seconds*SECOND))
        return OAuthToken(access_token=access,token_type="Bearer",expires_in=seconds,scope=SCOPE,refresh_token=refresh)

    def tool_used(self,header):
        # Successful business calls only. Refresh, discovery and failed attempts
        # must never keep an unattended connection alive or revive a revoked one.
        with self.store.db(True) as c:
            row=self.grant(c,header[7:],"access")
            if row:
                t=now()
                c.execute("""UPDATE oauth_grants SET expires=MIN(?,(SELECT (expires/1000)*1000
                          FROM oauth_clients WHERE id=? AND audience=?))
                          WHERE hash=? AND kind='refresh' AND client=? AND audience=? AND expires>?""",
                          (t+consent.IDLE_DAYS*DAY,row["client"],self.target,row["family"],row["client"],self.target,t))

    async def exchange_authorization_code(self,client,authorization_code):
        with self.store.db(True) as c:
            res=c.execute("""DELETE FROM oauth_flows WHERE hash=? AND audience=? AND client=? AND stage='code'
                        AND expires>?""",(digest(authorization_code.code),self.target,client.client_id,now()))
            if res.rowcount:
                set_flag(c,"oauth_register_until",0)
                set_flag(c,"oauth_until",0)
                set_flag(c,"oauth_approval","")
                c.execute("DELETE FROM oauth_flows WHERE stage='login'")
                return self.issue(c,client)
        raise TokenError("invalid_grant")

    def grant(self,c,token,kind):
        if not isinstance(token,str) or not 32<=len(token)<=150:
            return None
        return one(c,"""SELECT g.* FROM oauth_grants g JOIN oauth_clients cl ON cl.id=g.client
                    WHERE g.hash=? AND g.kind=? AND g.audience=? AND g.expires>? AND cl.expires>?
                    AND EXISTS (SELECT 1 FROM oauth_grants f WHERE f.hash=g.family AND f.expires>?)""",
                   digest(token),kind,self.target,now(),now(),now())

    async def load_refresh_token(self,client,refresh_token):
        with self.store.db() as c:
            r=self.grant(c,refresh_token,"refresh")
            if not r or r["client"]!=client.client_id:
                return None
            return RefreshToken(token=refresh_token,client_id=r["client"],scopes=[SCOPE],expires_at=r["expires"]//SECOND,
                                resource=self.audience,subject="desktop-owner")

    async def exchange_refresh_token(self,client,refresh_token,scopes):
        with self.store.db(True) as c:
            row=self.grant(c,refresh_token.token,"refresh")
            if row and row["client"]==client.client_id and scopes==[SCOPE]:
                return self.issue(c,client,refresh_token.token)
        raise TokenError("invalid_grant")

    async def load_access_token(self,token):
        with self.store.db() as c:
            row=self.grant(c,token,"access")
            if row:
                return AccessToken(token=token,client_id=row["client"],scopes=[SCOPE],
                                   expires_at=row["expires"]//SECOND,resource=self.audience,subject="desktop-owner")
        return None

    async def revoke_token(self,token):
        with self.store.db(True) as c:
            row=one(c,"SELECT family FROM oauth_grants WHERE hash=? AND client=? AND audience=?",
                    digest(token.token),token.client_id,self.target)
            if row:
                c.execute("DELETE FROM oauth_grants WHERE family=?",(row[0],))
                if self.unified and one(c,"SELECT 1 FROM disk_gate WHERE family=?",row[0]):
                    from .computer import disable
                    disable(c)

    def verify(self,header):
        if not header.lower().startswith("bearer "):
            return False
        with self.store.db() as c:
            return bool(self.grant(c,header[7:],"access"))

    def binding(self,header):
        with self.store.db() as c:
            grant=self.grant(c,header[7:],"access")
            return grant["family"] if grant else None


class OwnerGateway:
    def __init__(self,store,vault=None):
        self.provider=Owner(store,vault)
        self.gateway=Gateway(store,self.provider)
        self.router=self.gateway.router
        routes=create_auth_routes(self.provider,AnyHttpUrl(self.provider.issuer),
                 client_registration_options=ClientRegistrationOptions(enabled=True,client_secret_expiry_seconds=consent.ABSOLUTE_DAYS*86400,
                                              valid_scopes=[SCOPE],default_scopes=[SCOPE]),
                 revocation_options=RevocationOptions(enabled=True))
        self.auth=Starlette(routes=routes+[Route("/consent",self.provider.approval,methods=["GET","POST"])])

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["path"] in ("/mcp",META,"/.well-known/oauth-protected-resource"):
            return await self.gateway(scope,receive,send)
        deny=Response(status_code=403,headers=SECURE)
        headers={}
        for k,v in scope["headers"]:
            if k.lower() in (b"host",b"origin",b"content-type",b"content-encoding",b"authorization"):
                headers.setdefault(k.decode("latin1").lower(),[]).append(v.decode("latin1"))
        path=scope["path"]
        if (headers.get("host")!=[self.gateway.host] or scope["scheme"]!="https" or
                "origin" in headers and (path!="/consent" or headers["origin"]!=[self.provider.origin]) or
                "content-encoding" in headers or len(headers.get("authorization",[]))>1 or
                len(scope.get("query_string",b""))>8192):
            return await deny(scope,receive,send)
        if path not in ("/authorize","/token","/register","/consent","/revoke","/.well-known/oauth-authorization-server"):
            return await Response(status_code=404)(scope,receive,send)
        if scope["method"] not in ({"/authorize":{"GET"},"/consent":{"GET","POST"},
                "/.well-known/oauth-authorization-server":{"GET"}}.get(path,{"POST"})):
            return await deny(scope,receive,send)
        body=bytearray()
        if scope["method"]=="POST":
            expected="application/json" if path=="/register" else "application/x-www-form-urlencoded"
            if (len(headers.get("content-type",[]))!=1 or
                    headers["content-type"][0].split(";")[0].strip().lower()!=expected or scope.get("query_string")):
                return await deny(scope,receive,send)
            while True:
                msg=await receive()
                if msg["type"]!="http.request":return
                body.extend(msg.get("body",b""))
                if len(body)>16384:
                    return await Response(status_code=413)(scope,receive,send)
                if not msg.get("more_body"):break
        try:
            if path=="/register":
                requested=json.loads(bytes(body).decode("utf-8"),object_pairs_hook=unique_fields)
                uris=requested.get("redirect_uris") if type(requested) is dict else None
                if not self.provider.allows_registration(uris):
                    from starlette.responses import JSONResponse
                    return await JSONResponse({"error":"invalid_redirect_uri"},400,headers=SECURE)(scope,receive,send)
            params=parse_qs((bytes(body) if body and path!="/register" else scope.get("query_string",b"")).decode("ascii"),
                            keep_blank_values=True,max_num_fields=40)
            if any(len(v)!=1 for v in params.values()):
                return await deny(scope,receive,send)
            if path=="/authorize" and params.get("code_challenge_method")!=["S256"]:
                return await deny(scope,receive,send)
            if path in ("/authorize","/token") and "redirect_uri" in params and not self.provider.accepts(params["redirect_uri"][0]):
                return await deny(scope,receive,send)
            if path in ("/token","/revoke") and "authorization" in headers:
                # RFC 6749 Basic clients need not repeat client_id in the form.
                # The SDK still authenticates the secret and both client IDs.
                header=headers["authorization"][0]
                if "client_secret" in params or not header.startswith("Basic "):
                    return await deny(scope,receive,send)
                user,sep,_=base64.b64decode(header[6:],validate=True).decode("utf-8").partition(":")
                user=unquote(user)
                if not sep or not re.fullmatch("[A-Za-z0-9-]{1,128}",user) or params.get("client_id",[user])!=[user]:
                    return await deny(scope,receive,send)
                if "client_id" not in params:
                    body.extend(b"&client_id="+user.encode("ascii"))
                if path=="/revoke":
                    # SDK 2.3 mandates the nullable form field even for Basic.
                    # The actual credentials are still checked from the header.
                    body.extend(b"&client_secret=")
            if path=="/token" and ("resource" in params and params["resource"]!=[self.provider.audience] or
                    params.get("grant_type")==["authorization_code"] and
                    not re.fullmatch("[A-Za-z0-9._~-]{43,128}",params.get("code_verifier",[""])[0])):
                return await deny(scope,receive,send)
        except (UnicodeError,ValueError,RecursionError):
            return await deny(scope,receive,send)

        async def replay():
            return {"type":"http.request","body":bytes(body),"more_body":False}
        async def secure(message):
            if message["type"]=="http.response.start":
                pairs=[(k,v) for k,v in message.get("headers",[]) if not k.lower().startswith(b"access-control-")]
                names={k.lower() for k,_ in pairs}
                pairs.extend((k.lower().encode(),v.encode()) for k,v in SECURE.items() if k.lower().encode() not in names)
                message["headers"]=pairs
            await send(message)
        clean=dict(scope)
        clean["headers"]=[(k,v) for k,v in scope["headers"] if k.lower() in
                          (b"host",b"origin",b"content-type",b"authorization",b"accept")]
        clean["headers"].append((b"content-length",str(len(body)).encode("ascii")))
        return await self.auth(clean,replay,secure)


def create_app():
    return OwnerGateway(Store())
