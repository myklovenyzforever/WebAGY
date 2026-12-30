"""Only immutable public branding is served here. No directory or file parameters."""
import hashlib
from functools import lru_cache

from starlette.responses import Response
from .guard import ROOT, read_regular, linked, require

ICON="/webagy.png"
PUBLIC={"/",ICON,"/favicon.ico"}
_ASSETS={
    ICON:("companion","logo128.png","image/png","135d67a81baf3af9b7d1bee0e1c0e8e038cb2a7e6c8d8c658288931dd7e3862a"),
    "/favicon.ico":("assets","WebAGY.ico","image/x-icon","2c19798220b9a2cf801f401189897782f95481319f31b588b89dc8fde81a8da7"),
}
DOCUMENT="""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" type="image/png" sizes="128x128" href="/webagy.png">
<link rel="apple-touch-icon" href="/webagy.png">
<title>WebAGY</title>
<style>body{margin:0;font:16px/1.65 system-ui,sans-serif;color:#20232b;background:#f7f8fa}
main{margin:15vh auto;max-width:460px;padding:28px}h1{font-weight:560;letter-spacing:-1px}small{color:#565c68}
@media(prefers-color-scheme:dark){body{background:#15171a;color:#f4f5f7}small{color:#a9b2c2}}</style>
</head><body><main><h1>WebAGY</h1>
<p><img src="/webagy.png" width="20" height="20" alt=""> Personal connection for Gemini Web</p>
<p>Personal code and research workspace, independent of Google. Local files require explicit permission on the owner’s desktop.</p>
<small>Access is managed on the owner's computer. Never enter a Google password here.</small>
</main></body></html>"""


@lru_cache(maxsize=2)
def public_icon(path):
    directory,file,mime,checksum=_ASSETS[path]
    base=ROOT/directory
    require(not linked(base.lstat()) and base.resolve()==base,"ASSET","应用图标路径无效")
    data=read_regular(base/file,1024*1024)
    require(hashlib.sha256(data).hexdigest()==checksum,"ASSET","应用图标校验失败")
    return data,mime


def public_response(path,method):
    if method not in ("GET","HEAD"):
        return Response(status_code=405,headers={"Allow":"GET, HEAD"})
    if path=="/":
        data,mime=DOCUMENT.encode(),"text/html"
    else:
        data,mime=public_icon(path)
    return Response(data if method=="GET" else b"",media_type=mime,headers={
        "Content-Length":str(len(data)),
        "Content-Security-Policy":"default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        "Link":'</webagy.png>; rel="icon"; type="image/png"; sizes="128x128"'})
