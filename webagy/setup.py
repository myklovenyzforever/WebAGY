"""Desktop-only first-run environment checks and a least-privilege Cloudflare wizard.

The API token is accepted only as a request argument. It is never returned,
logged, persisted in JSON/YAML, or included in an exception message. Remote
state is created only after the user confirms the reviewed hostname.
"""
from __future__ import annotations

import json
import hmac
import hashlib
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import __version__, companion, live, loop
from .consent import validate
from .guard import DATA, ROOT, Fault, local_path, read_regular, require

API="https://api.cloudflare.com/client/v4"
TOKEN_MAX=2048
HOST=re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def token_value(value):
    require(isinstance(value,str) and 20<=len(value)<=TOKEN_MAX
            and all(33<=ord(c)<=126 for c in value),"CF_TOKEN","Cloudflare API Token 格式无效")
    return value


def hostname(value):
    value=value.strip().lower().rstrip(".") if isinstance(value,str) else ""
    require(HOST.fullmatch(value) is not None,"CF_HOST","请输入完整域名，不含协议、路径或端口")
    validate("https://"+value,"google-dcr")
    return value


def _request(method,path,token,body=None,opener=None):
    """One bounded HTTPS request. Response content is never echoed to callers."""
    data=None if body is None else json.dumps(body,separators=(",",":")).encode()
    req=urllib.request.Request(API+path,data=data,method=method,headers={
        "Authorization":"Bearer "+token,"Content-Type":"application/json",
        "Accept":"application/json","User-Agent":"WebAGY/"+__version__})
    opener=opener or urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(req,timeout=20) as response:
            raw=response.read(1024*1024+1)
            require(len(raw)<=1024*1024,"CF_RESPONSE","Cloudflare 返回内容过大")
            status=response.status
    except urllib.error.HTTPError as error:
        status=error.code
        raw=error.read(256*1024+1)
    except (urllib.error.URLError,TimeoutError,OSError):
        raise Fault("CF_NETWORK","无法连接 Cloudflare。请检查网络后重试") from None
    require(status in (200,201,204),"CF_HTTP","Cloudflare 拒绝了请求，请检查 Token 权限和现有配置")
    try:
        result=json.loads(raw or b"{}")
    except (ValueError,UnicodeError):
        raise Fault("CF_RESPONSE","Cloudflare 返回了无法识别的响应") from None
    require(isinstance(result,dict) and result.get("success") is True,"CF_RESPONSE","Cloudflare 操作未成功")
    return result.get("result")


def _items(value):
    require(isinstance(value,list) and len(value)<=1000,"CF_RESPONSE","Cloudflare 返回的列表无效")
    return value


def inspect(token,host,opener=None):
    token=token_value(token)
    host=hostname(host)
    # Match the dedicated subdomain's zone only. No enumeration of the account.
    require(host.count(".")>=2,"CF_ZONE","请填写独立子域名，例如 webagy.example.com")
    zones=_items(_request("GET","/zones?name="+host.split(".",1)[1],token,opener=opener))
    cleaned=[]
    for zone in zones:
        if not isinstance(zone,dict):continue
        name=zone.get("name")
        ident=zone.get("id")
        account=zone.get("account")
        if isinstance(name,str) and isinstance(ident,str) and isinstance(account,dict) and isinstance(account.get("id"),str):
            cleaned.append({"name":name.lower(),"id":ident,"account_id":account["id"]})
    matches=[z for z in cleaned if host.split(".",1)[1]==z["name"]]
    require(matches,"CF_ZONE","Token 下没有覆盖此域名的 Zone。请添加 Zone / Zone / Read 权限")
    zone=max(matches,key=lambda z:len(z["name"]))
    existing=_items(_request("GET","/zones/"+urllib.parse.quote(zone["id"],safe="")+
        "/dns_records?name="+urllib.parse.quote(host,safe=""),token,opener=opener))
    require(not existing,"CF_DNS","此域名已有 DNS 记录。为保护现有网站，向导不会覆盖，请换一个子域名")
    return {"hostname":host,"zone":zone,"dns_clear":True}


def create(token,plan,base=DATA):
    token=token_value(token)
    require(isinstance(plan,dict),"CF_PLAN","请先检测域名")
    host=hostname(plan.get("hostname"))
    zone=plan.get("zone")
    require(isinstance(zone,dict) and plan.get("dns_clear") is True,"CF_PLAN","请先重新检测域名")
    zone_id=zone.get("id")
    require(isinstance(zone_id,str) and re.fullmatch(r"[0-9a-f]{32}",zone_id),"CF_PLAN","Zone 信息已变化，请重新检测")
    account=zone.get("account_id")
    require(isinstance(account,str) and re.fullmatch(r"[0-9a-f]{32}",account),"CF_PLAN","账户信息已变化，请重新检测")
    require(host.split(".",1)[1]==zone.get("name"),"CF_PLAN","域名与 Zone 不一致")
    require(local_path(base)==base and (base==DATA or ROOT/"out" in base.resolve().parents),
            "CF_LOCAL","只能在当前安装或隔离测试目录配置")
    require(not any((base/name).exists() for name in ("owner.json","tunnel.dpapi","cloudflared.yml")),
            "CF_EXISTS","已有连接配置。为保护现有授权，请在文档指引下先备份并移除旧配置")
    # Re-check immediately before creating anything. A stale browser preview is
    # not authority to replace somebody else's DNS record.
    require(not _items(_request("GET","/zones/"+zone_id+"/dns_records?name="+host,token)),
            "CF_DNS","此域名刚出现 DNS 记录，已停止配置")
    made=[]
    local_files=[]
    tunnel=None
    try:
        created=_request("POST","/accounts/"+account+"/cfd_tunnel",token,
                         {"name":"webagy-"+str(int(time.time())),"config_src":"cloudflare"})
        require(isinstance(created,dict) and isinstance(created.get("id"),str)
                and re.fullmatch(r"[0-9a-f-]{36}",created["id"]),"CF_RESPONSE","Cloudflare 未返回有效隧道")
        tunnel=created["id"]
        connector=created.get("token")
        require(isinstance(connector,str) and connector!=token and re.fullmatch(r"[A-Za-z0-9_+/=-]{32,3000}",connector),
                "CF_CONNECTOR","Cloudflare 未返回隧道连接凭据")
        ingress={"ingress":[{"hostname":host,"service":"http://127.0.0.1:17843"},
                            {"service":"http_status:404"}]}
        _request("PUT","/accounts/"+account+"/cfd_tunnel/"+tunnel+"/configurations",token,{"config":ingress})
        record=_request("POST","/zones/"+zone_id+"/dns_records",token,{
            "type":"CNAME","name":host,"content":tunnel+".cfargotunnel.com","proxied":True,"ttl":1})
        require(isinstance(record,dict) and isinstance(record.get("id"),str) and
                re.fullmatch("[0-9a-f]{32}",record["id"]),"CF_DNS","无法确认新 DNS 记录")
        made.append(("dns",zone_id,record["id"]))
        require(record.get("name")==host,"CF_DNS","DNS 记录名称不符")
        import win32crypt
        encrypted=win32crypt.CryptProtectData(connector.encode("ascii"),"WebAGY Tunnel",None,None,None,1)
        require(len(encrypted)<=4096,"CF_TOKEN","Token 加密结果过大")
        base.mkdir(exist_ok=True)
        require(local_path(base)==base,"CF_LOCAL","本机配置目录路径异常")
        settings={"origin":"https://"+host,"redirect_uri":"google-dcr","setup_version":1,
                  "account_id":account,"tunnel_id":tunnel}
        for name,body in (("owner.json",json.dumps(settings,indent=2).encode()+b"\n"),
                          ("cloudflared.yml",b"no-autoupdate: true\n"),
            ("tunnel.dpapi",encrypted)):
            temp=base/("."+name+"."+str(os.getpid())+".tmp")
            with temp.open("xb") as f:
                local_files.append(temp)
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            # Windows rename fails if another configuration won the race.
            temp.rename(base/name)
            local_files[-1]=base/name
        return {"configured":True,"origin":"https://"+host,"tunnel_created":True,
                "dns_created":True,"local_saved":True}
    except Exception as error:
        for path in reversed(local_files):
            try:path.unlink(missing_ok=True)
            except OSError:pass
        for _,key,ident in reversed(made):
            try:_request("DELETE","/zones/"+key+"/dns_records/"+ident,token)
            except Exception:pass
        if tunnel:
            try:_request("DELETE","/accounts/"+account+"/cfd_tunnel/"+tunnel,token)
            except Exception:pass
        raise Fault("CF_ROLLBACK","未完成配置，已尝试撤销本次变更。请检查 Cloudflare 的隧道与 DNS 后重试") from error


def status(base=DATA):
    configured=all((base/name).is_file() for name in ("owner.json","cloudflared.yml","tunnel.dpapi"))
    result={"configured":configured,"service":live.status(base)}
    if configured:
        try:
            owner=json.loads(read_regular(base/"owner.json",4096))
            result["origin"]=owner.get("origin","")
        except (OSError,Fault,ValueError):result["configured"]=False
    return result


def _version(executable,args):
    path=shutil.which(executable)
    if not path:return {"available":False,"version":None}
    try:
        flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
        result=subprocess.run([path,*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,timeout=5,creationflags=flags)
        text=result.stdout.decode("utf-8","replace").strip()
        match=re.search(r"\d+\.\d+(?:\.\d+)?",text)
        return {"available":True,"version":match.group(0) if match else None}
    except (OSError,subprocess.SubprocessError):return {"available":False,"version":None}


def chrome_path():
    chrome=""
    candidates=[Path(os.environ.get("PROGRAMFILES",""))/"Google"/"Chrome"/"Application"/"chrome.exe",
                Path(os.environ.get("PROGRAMFILES(X86)",""))/"Google"/"Chrome"/"Application"/"chrome.exe",
                Path(os.environ.get("LOCALAPPDATA",""))/"Google"/"Chrome"/"Application"/"chrome.exe"]
    for path in candidates:
        if path.is_file():chrome=str(path);break
    return chrome


def environment():
    python=ROOT/"runtime"/"python"/"python.exe"
    chrome=chrome_path()
    webview=False
    if os.name=="nt":
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
            try:
                key=r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
                view=winreg.KEY_WOW64_32KEY if hive==winreg.HKEY_LOCAL_MACHINE else 0
                with winreg.OpenKey(hive,key,0,winreg.KEY_READ|view) as k:
                    webview=winreg.QueryValueEx(k,"pv")[0] not in (None,"0.0.0.0","")
                if webview:break
            except OSError:pass
    return {"python":{"available":python.is_file(),"version":"3.13","bundled":True},
            "webview2":{"available":webview,"bundled_sdk":all((ROOT/"runtime/webview"/f).is_file() for f in ("WebView2Loader.dll","Microsoft.Web.WebView2.Core.dll","Microsoft.Web.WebView2.WinForms.dll"))},
            "wasi":{"available":loop.ready()},
            "cloudflared":{"available":live.BINARY.is_file(),"bundled":True},
            "chrome":{"available":bool(chrome and Path(chrome).is_file())},
            "node":_version("node",["--version"]),"git":_version("git",["--version"]),
            "gh":_version("gh",["--version"]),
            "native_host":companion.status(DATA)}


def prepare_installer_native(manifest):
    """Validate the one fixed Native Messaging declaration for this install."""
    require(local_path(manifest)==manifest and manifest.is_file() and
            manifest.stat().st_nlink==1,"HOST","宿主清单路径异常")
    settings=json.loads(read_regular(manifest,4096))
    require(settings.get("name")==companion.NAME and settings.get("type")=="stdio" and
            settings.get("allowed_origins")==[companion.ORIGIN],"HOST","宿主清单或许可来源不匹配")
    return str(manifest)


def inspect_environment(base=DATA):
    return {**environment(),**status(base)}


def verified_plan(plan, token):
    """Bind a read-only preview to its token without storing the credential."""
    token=token_value(token)
    require(isinstance(plan,dict),"CF_PLAN","请先检测域名")
    payload=json.dumps(plan,sort_keys=True,separators=(",",":")).encode("utf-8")
    return {"plan":plan,"proof":hmac.new(token.encode("ascii"),payload,hashlib.sha256).hexdigest()}


def preview_verified(bundle, token):
    token=token_value(token)
    require(isinstance(bundle,dict),"CF_PLAN","请先检测域名")
    expected=bundle.get("proof")
    require(isinstance(expected,str) and hmac.compare_digest(expected,
        verified_plan(bundle.get("plan"),token)["proof"]),"CF_PLAN","检测结果已变化，请重新检测域名")
    return bundle["plan"]
