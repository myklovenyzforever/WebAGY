"""Live commissioning, only on a fresh single-owner deployment. Never follow a redirect."""
import base64
import hashlib
import json
import secrets
import sys
from datetime import datetime,timezone
from urllib.request import build_opener,Request,HTTPRedirectHandler
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit,urlencode

from webagy import consent,live
from webagy.guard import ROOT, Snapshot, require
from webagy.store import Store, one, now, flag, set_flag


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def run():
    store=Store()
    origin,callback=consent.settings(store)
    require(callback=="google-dcr" and live.status()["connected"],"OFFLINE","先检查专用隧道")
    consent.setup(store)
    with store.db() as db:
        require(not one(db,"SELECT 1 FROM oauth_clients LIMIT 1") and
                not one(db,"SELECT 1 FROM works WHERE access='http' AND expires>?",now()) and
                int(flag(db,"oauth_until","0"))<now(),"IN_USE","仅允许在无现有连接、工作授权或登录窗口的新部署上验证")
    opener=build_opener(NoRedirect())
    report=[]
    audience=origin+"/mcp"
    def check(name,path,expect=200,*,obj=None,form=None,headers=None):
        require(path.startswith("/") and not path.startswith("//"),"URI","Only this origin")
        h={"User-Agent":"WebAGY/0.2 (owner commissioning)","Accept":"application/json, text/event-stream"}
        body=None
        if obj is not None:
            body=json.dumps(obj).encode()
            h["Content-Type"]="application/json"
        if form is not None:
            body=urlencode(form).encode()
            h["Content-Type"]="application/x-www-form-urlencoded"
        req=Request(origin+path,data=body,headers={**h,**(headers or {})})
        try:
            r=opener.open(req,timeout=16)
        except HTTPError as err:
            r=err
        with r:
            print(name,r.status,flush=True)
            require(r.status==expect,"PUBLIC",name+" HTTP "+str(r.status))
            if path!="/admin":
                require("no-store" in r.headers.get("cache-control",""),"CACHE",name)
            report.append([name,r.status])
            raw=r.read(256*1024)
            if r.status in (302,303):
                return r.headers["location"]
            if r.status==401:
                require(origin+"/.well-known/oauth-protected-resource/mcp" in r.headers["WWW-Authenticate"],"META",name)
            if r.status in (200,201) and "application/json" in r.headers.get("content-type","") and raw:
                return json.loads(raw)
    p=check("discovery","/.well-known/oauth-protected-resource/mcp")
    require(p["resource"]==audience and p["authorization_servers"]==[origin+"/"],"META","resource")
    auth=check("authorization","/.well-known/oauth-authorization-server")
    require(auth["registration_endpoint"]==origin+"/register" and auth["code_challenge_methods_supported"]==["S256"],
            "META","authorization")
    check("no-admin","/admin",404)
    check("no-get","/mcp",405)
    check("missing-bearer","/mcp",401,obj={})
    check("browser-origin","/mcp",403,obj={},headers={"Origin":"https://probe.invalid"})
    check("blocked-redirect","/register",400,obj={"redirect_uris":["https://probe.invalid/redirect"]})
    cb="https://oauth-redirect.googleusercontent.com/r/webagy-synthetic-"+secrets.token_hex(8)
    relays=[f"https://oauth-redirect{suffix}.googleusercontent.com/{path}/"+cb.rsplit("/",1)[1]
            for suffix in ("","-sandbox","-test") for path in ("r","a")]
    reg={"redirect_uris":relays,"client_name":"WebAGY isolated self-check",
         "grant_types":["authorization_code","refresh_token"],"response_types":["code"],
         "token_endpoint_auth_method":"client_secret_post"}
    check("closed-registration","/register",400,obj=reg)
    state=secrets.token_urlsafe(32)
    marker="local-"+secrets.token_hex(10)
    pid=store.publish_snapshot(Snapshot("网络自检 "+marker,{"proof.txt":marker}, {}, len(marker)))
    client_id=None
    try:
        wid=store.new_work(pid,"公网自检")
        store.access(wid,"http","read",15)
        proof=consent.arm(store)["code"]
        data=check("dcr","/register",201,obj=reg)
        client_id=data["client_id"]
        client={"client_id":client_id,"client_secret":data["client_secret"]}
        verifier=secrets.token_urlsafe(48)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        uri=check("pkce-s256","/authorize?"+urlencode(dict(response_type="code",client_id=client_id,
             redirect_uri=cb,scope="webagy",state=state,code_challenge=challenge,code_challenge_method="S256",
             resource=audience)),302)
        require(uri.startswith(origin+"/consent?flow="),"ORIGIN","consent")
        check("local-form",uri[len(origin):])
        flow=parse_qs(urlsplit(uri).query)["flow"][0]
        redir=check("owner-consent","/consent",303,form=dict(flow=flow,approval=proof),headers={"Origin":origin})
        require(redir.startswith(cb+"?"),"CALLBACK","redirect")
        params=parse_qs(urlsplit(redir).query)
        require(params["state"]==[state],"STATE","state")
        data=check("exchange","/token",form=dict(**client,code=params["code"][0],redirect_uri=cb,
             grant_type="authorization_code",code_verifier=verifier,resource=audience))
        version="2025-11-25"
        headers={"Authorization":"Bearer "+data["access_token"],"MCP-Protocol-Version":version}
        def rpc(name,method,params=None):
            msg={"jsonrpc":"2.0","id":len(report),"method":method,"params":params or {}}
            return check(name,"/mcp",obj=msg,headers=headers)["result"]
        info=rpc("initialize","initialize",dict(protocolVersion=version,
            clientInfo={"name":"WebAGY-probe","version":"1"},capabilities={}))
        require(info["protocolVersion"]==version,"MCP","version")
        check("initialized","/mcp",202,obj={"jsonrpc":"2.0","method":"notifications/initialized"},headers=headers)
        tools=rpc("tools/list","tools/list")["tools"]
        require(len(tools)==18,"TOOLS","count")
        def call(name,**args):
            r=rpc(name,"tools/call",{"name":name,"arguments":dict(work_ref=wid,**args)})
            return json.loads(r["content"][0]["text"])
        cp=call("resume_work")["checkpoint_ref"]
        require(call("read_file",checkpoint_ref=cp,path="proof.txt")["text"]==marker,"READ","marker")
        require(call("save_report",checkpoint_ref=cp,request_key="probe-refuse",title="probe",
                     body="should not write")["error"]=="READ_ONLY","WRITE","read-only")
        fresh=check("refresh","/token",form=dict(**client,grant_type="refresh_token",
             refresh_token=data["refresh_token"],resource=audience))
        headers["Authorization"]="Bearer "+fresh["access_token"]
        require(call("resume_work")["checkpoint_ref"]==cp,"CHECKPOINT","resume")
        check("revoke","/revoke",form=dict(**client,token=fresh["refresh_token"]))
        check("revoked","/mcp",401,obj={},headers=headers)
    finally:
        with store.db(True) as db:
            if client_id:
                db.execute("DELETE FROM oauth_clients WHERE id=?",(client_id,))
            if "proof" in locals() and flag(db,"oauth_approval")==hashlib.sha256(proof.encode()).hexdigest():
                set_flag(db,"oauth_approval","")
                set_flag(db,"oauth_until",0)
            if not one(db,"SELECT 1 FROM oauth_clients LIMIT 1"):
                set_flag(db,"oauth_register_until",0)
        store.delete_project(pid,"网络自检 "+marker)
    (ROOT/"out"/"public-check.json").write_text(json.dumps({
        "when_utc":datetime.now(timezone.utc).isoformat(),"scope":"Live HTTPS + DCR + OAuth + MCP; synthetic, no Google requests",
        "tools":len(tools),"checks":report,"redirect_followed":False,"test_project_removed":True},indent=2),encoding="utf-8")
    print("PASS",len(report))


if __name__=="__main__":
    if sys.argv[1:]!=["--commission-new-service"]:
        raise SystemExit("Explicit --commission-new-service required")
    try:
        run()
    except Exception as exc:
        print("STOP",type(exc).__name__,getattr(exc,"code",""))
        raise SystemExit(1)
