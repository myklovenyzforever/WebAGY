"""Exercise install, upgrade, preservation and rejection in temporary folders."""
from __future__ import annotations

import json
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from tools.build_installer import build
from webagy import __version__
from webagy.guard import ROOT


def run(exe:Path,args:list[str],cwd:Path,ok:bool=True,timeout=180)->subprocess.CompletedProcess:
    result=subprocess.run([str(exe),*args],cwd=cwd,capture_output=True,text=True,
        encoding="utf-8",errors="replace",timeout=timeout,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if (result.returncode==0)!=ok:
        raise AssertionError((exe.name,args,result.returncode,result.stdout[-1000:],result.stderr[-1000:]))
    return result


def report(path:Path)->dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    setup=ROOT/"out"/f"WebAGY-Setup-{__version__}.exe"
    if not setup.is_file():raise RuntimeError("Build the installer first")
    tmp=tempfile.TemporaryDirectory(prefix="installer-",dir=ROOT/"out")
    base=Path(tmp.name)
    dest=base/"program"
    common=["--silent","--no-shortcuts","--no-native","--no-webview","--no-launch","--no-record"]
    checks=[]
    result=base/"result.json"
    log=base/"install.log"
    try:
        started=time.time()
        run(setup,[*common,"--dir",str(dest),"--result",str(result),"--log",str(log)],base)
        first=report(result)
        assert first["ok"] and first["version"]==__version__
        assert (dest/"WebAGY.exe").is_file() and (dest/"runtime/python/python.exe").is_file()
        assert (dest/"local.webagy.companion.json").is_file()
        checks.append("fresh install")
        env=subprocess.run([str(dest/"runtime/python/python.exe"),"-I","-X","utf8","-B","-c",
            "import json,sys,os;sys.path.insert(0,os.getcwd());from webagy.setup import environment;d=environment();"
            "assert d['python']['available'] and d['webview2']['bundled_sdk'] and d['wasi']['available'] "
            "and d['cloudflared']['available'];print(json.dumps({k:v['available'] for k,v in d.items() if isinstance(v,dict)}))"],
            cwd=dest,capture_output=True,text=True,encoding="utf-8",timeout=40,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        assert env.returncode==0,env.stderr[-1000:]
        detected=json.loads(env.stdout)
        assert detected["python"] and detected["wasi"] and detected["cloudflared"]
        checks.append("bundled runtime imports and environment detection")
        from webagy import native
        for origin, expected in [(native.ORIGIN,0),("chrome-extension://"+"a"*32+"/",2)]:
            probe=subprocess.run([str(dest/"WebAGY.Native.exe"),origin,"--smoke"],cwd=dest,
                capture_output=True,input=native.encode_frame({"type":"ping"}),timeout=25,
                creationflags=subprocess.CREATE_NO_WINDOW)
            assert probe.returncode==expected
            if not expected:assert native.read_frame(io.BytesIO(probe.stdout))=={"status":"ready"}
        checks.append("installed native host ping and origin restriction")
        smoke=subprocess.run([str(dest/"WebAGY.exe"),"--smoke"],cwd=dest,capture_output=True,
            text=True,encoding="utf-8",errors="replace",timeout=145,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if smoke.returncode:
            path=dest/"out/desktop-test"
            for name in ("result.json","error.txt","python.log"):
                if (path/name).exists():print((path/name).read_text(encoding="utf-8-sig",errors="replace")[-800:])
            raise AssertionError("Installed desktop smoke failed")
        desktop=report(dest/"out/desktop-test/result.json")
        assert desktop["ok"] and len(desktop["passed"])>=409
        checks.append("installed WebView2 application smoke")
        local=dest/"local"
        local.mkdir(exist_ok=True)
        assert (dest/"out").resolve().parent==dest.resolve()
        # WebView2 exits asynchronously after the host's window closes.
        for attempt in range(40):
            try:
                shutil.rmtree(dest/"out")
                break
            except OSError:
                if attempt==39:raise
                time.sleep(.3)
        sentinel=local/"owner.sentinel"
        sentinel.write_text("keep-me",encoding="ascii")
        marker=dest/"WebAGY.exe"
        before=marker.read_bytes()
        run(setup,[*common,"--dir",str(dest),"--result",str(result),"--log",str(log)],base)
        assert sentinel.read_text(encoding="ascii")=="keep-me" and marker.read_bytes()==before
        assert report(result)["ok"] and not list(base.glob(".webagy-backup-*"))
        checks.append("upgrade preserves local data")
        # A damaged payload must fail while staging, leaving the old tree intact.
        corrupt=base/"broken.exe"
        files=report(dest/"install-manifest.json")["files"]
        build([(f["name"],dest/f["name"]) for f in files],corrupt,base/"compile",corrupt=True)
        failed=run(corrupt,[*common,"--dir",str(dest),"--result",str(result),"--log",str(log)],base,ok=False)
        assert not report(result)["ok"] and sentinel.read_text(encoding="ascii")=="keep-me"
        assert "integrity check failed" in report(result)["error"]
        assert marker.read_bytes()==before and not list(base.glob(".webagy-stage-*"))
        checks.append("corrupt payload rejected before replacement")
        unrelated=base/"unrelated"
        unrelated.mkdir();(unrelated/"mine.txt").write_text("mine",encoding="ascii")
        rejected=run(setup,[*common,"--dir",str(unrelated),"--result",str(result),"--log",str(log)],base,ok=False)
        assert not report(result)["ok"] and (unrelated/"mine.txt").read_text()=="mine"
        assert sorted(p.name for p in unrelated.iterdir())==["mine.txt"]
        checks.append("unrelated nonempty folder refused")
        (unrelated/"local").mkdir()
        run(setup,[*common,"--dir",str(unrelated),"--result",str(result),"--log",str(log)],base,ok=False)
        assert (unrelated/"mine.txt").read_bytes()==b"mine"
        checks.append("local folder alone never identifies an installation")
        extra=dest/"research.txt"
        extra.write_bytes(b"preserve this")
        run(setup,[*common,"--dir",str(dest),"--result",str(result),"--log",str(log)],base,ok=False)
        assert extra.read_bytes()==b"preserve this" and sentinel.is_file()
        extra.unlink()
        checks.append("untracked files block replacement")
        local_snapshot=sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if "local" in p.relative_to(dest).parts)
        blocked=run(setup,[*common,"--uninstall","--dir",str(dest),"--result",str(result),"--log",str(log)],base,ok=False)
        assert not report(result)["ok"] and sentinel.exists()
        assert local_snapshot==sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if "local" in p.relative_to(dest).parts)
        checks.append("uninstall refuses to delete local data")
        # Move user data to an explicitly chosen safe folder, then uninstall.
        saved=base/"saved-local"
        shutil.move(str(local),str(saved))
        run(setup,[*common,"--uninstall","--dir",str(dest),"--result",str(result),"--log",str(log)],base)
        assert not dest.exists() and (saved/"owner.sentinel").read_text()=="keep-me"
        checks.append("uninstall after moving local data")
        text=log.read_text(encoding="utf-8",errors="replace")+result.read_text(encoding="utf-8")
        assert "cf-test-token" not in text and "Bearer " not in text
        evidence={"ok":True,"sha256":hashlib.sha256(setup.read_bytes()).hexdigest(),"version":__version__,"checks":checks,"seconds":round(time.time()-started,2),
            "desktop_assertions":len(desktop["passed"]),"environment":detected,
            "native_host_registration":"not written during isolated validation",
            "real_google":False,"real_cloudflare":False,"signed":False}
        (ROOT/"out/installer-check.json").write_text(json.dumps(evidence,indent=2)+"\n",encoding="utf8")
        print(json.dumps(evidence,ensure_ascii=False))
    finally:
        tmp.cleanup()


if __name__=="__main__":
    main()
