"""Build the release runtime from hash-pinned offline archives.

This is a release build tool, never run by the installed application.  It
neither downloads packages nor registers anything on the host.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/"out"/"setup-cache"
OUT=ROOT/"runtime"


def digest(path:Path)->str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_members(z:zipfile.ZipFile):
    for item in z.infolist():
        p=PurePosixPath(item.filename)
        if item.is_dir():
            continue
        if p.is_absolute() or ".." in p.parts or ":" in item.filename or "\\" in item.filename:
            raise RuntimeError("unsafe archive member")
        if (item.external_attr>>16)&0o170000==0o120000:
            raise RuntimeError("archive symlink")
        yield item


def extract(archive:Path,dest:Path,prefix=""):
    dest.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for item in safe_members(z):
            if not item.filename.startswith(prefix):
                continue
            rel=item.filename[len(prefix):]
            p=PurePosixPath(rel)
            target=dest/p
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open("wb") as out:
                out.write(z.read(item))


def clean():
    if OUT.exists():
        if OUT.is_symlink() or not OUT.resolve().is_relative_to(ROOT.resolve()):
            raise RuntimeError("unsafe runtime path")
        shutil.rmtree(OUT)
    OUT.mkdir()


def main():
    lock=json.loads((ROOT/"tools"/"setup-lock.json").read_text(encoding="utf8"))
    for name,expected in lock.items():
        path=CACHE/name
        if not path.is_file() or path.is_symlink() or digest(path)!=expected:
            raise RuntimeError("offline artifact hash mismatch: "+name)
    clean()
    python=OUT/"python"
    extract(CACHE/"python.3.13.17.nupkg",python,"tools/")
    if sys.platform!="win32":
        raise RuntimeError("the release runtime targets Windows x64")
    env=dict(os.environ)
    env.pop("PYTHONPATH",None)
    env.pop("PYTHONHOME",None)
    env["PYTHONNOUSERSITE"]="1"
    env["PYTHONDONTWRITEBYTECODE"]="1"
    # The environment resolver needs packaging at runtime. Install exactly the
    # version from requirements.txt, not every cached version.
    runtime_excluded=("pytest-","pluggy-","iniconfig-","colorama-","pygments-",
                      "exceptiongroup-","tomli-")
    artifacts=sorted(CACHE/name for name in lock if name.endswith('.whl'))
    wheels=sorted(w for w in artifacts if
        not w.name.startswith(runtime_excluded) and
        w.name!="typing_extensions-4.15.0-py3-none-any.whl" and
        (not w.name.startswith("packaging-") or
         w.name=="packaging-26.3-py3-none-any.whl"))
    subprocess.run([str(python/"python.exe"),"-I","-m","pip","install","--no-index","--no-compile",
        "--find-links",str(CACHE),"--no-warn-script-location","--disable-pip-version-check",
        *[str(w) for w in wheels]],check=True,env=env,cwd=ROOT)
    # pip puts .data/scripts in the interpreter's Scripts directory. Keep the
    # runtime self-contained and make the backend importable without user site.
    (python/"Lib"/"site-packages"/"webagy-runtime.pth").write_text("",encoding="ascii")
    web=OUT/"webview"
    web.mkdir()
    with zipfile.ZipFile(CACHE/"microsoft.web.webview2.1.0.4443.33.nupkg") as z:
        for name in ("lib/net462/Microsoft.Web.WebView2.Core.dll",
                     "lib/net462/Microsoft.Web.WebView2.WinForms.dll"):
            (web/Path(name).name).write_bytes(z.read(name))
        (web/"WebView2Loader.dll").write_bytes(z.read("runtimes/win-x64/native/WebView2Loader.dll"))
        for name in ("LICENSE.txt","NOTICE.txt"):
            (web/name).write_bytes(z.read(name))
    shutil.copyfile(CACHE/"python.wasm",OUT/"wasi.tmp")
    (OUT/"wasi").mkdir()
    (OUT/"wasi.tmp").replace(OUT/"wasi"/"python.wasm")
    for name in ("python315.zip","wasmtime.dll","LICENSE-cpython","LICENSE-wasmtime"):
        shutil.copyfile(CACHE/name,OUT/"wasi"/name)
    (OUT/"test-runner").mkdir()
    for wheel in artifacts:
        if wheel.name.startswith(("pytest-","pluggy-","iniconfig-","colorama-","packaging-",
                                  "pygments-","exceptiongroup-","tomli-","typing_extensions-")):
            shutil.copyfile(wheel,OUT/"test-runner"/wheel.name)
    (OUT/"bin").mkdir()
    shutil.copyfile(CACHE/"cloudflared-2026.12.2.exe",OUT/"bin"/"cloudflared-2026.12.2.exe")
    shutil.copyfile(CACHE/"MicrosoftEdgeWebview2Setup.exe",OUT/"bin"/"MicrosoftEdgeWebview2Setup.exe")
    (OUT/"THIRD-PARTY.json").write_text(json.dumps({
        "python":"3.13.17","webview2_sdk":"1.0.4443.33","wasi_runtime":"wasmtime-c-api 52.0.1",
        "packages":{w.name:lock[w.name] for w in wheels},
        "python_license":"runtime/python/LICENSE.txt",
        "webview_license":"runtime/webview/LICENSE.txt",
        "webview_notice":"runtime/webview/NOTICE.txt",
        "cloudflared_sha256":digest(OUT/"bin"/"cloudflared-2026.12.2.exe"),
        "webview2_setup_sha256":digest(OUT/"bin"/"MicrosoftEdgeWebview2Setup.exe")},indent=2)+"\n",encoding="utf8")
    subprocess.run([str(python/"python.exe"),"-I","-B","-c",
        "import mcp,packaging,pydantic,uvicorn,win32crypt,cryptography,pypdf; print('runtime imports ok')"],check=True,env=env,cwd=ROOT)
    print("runtime built",len(list(OUT.rglob("*"))),"entries")


if __name__=="__main__":
    main()
