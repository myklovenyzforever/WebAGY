"""Exercise the actual card reader and popup in a network-denied, disposable WebView2."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from webagy.guard import ROOT
from webagy import native, quotas
from webagy.store import Store


def main():
    candidate=Path(__file__).resolve().parents[1]
    out=candidate/"out"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out,prefix="usage-dom-",ignore_cleanup_errors=True) as tmp:
        base=Path(tmp)
        shutil.copyfile(ROOT/"WebAGY.exe",base/"WebAGY.exe")
        (base/"webagy").mkdir()
        for src in (ROOT/"webagy").glob("*.py"):
            shutil.copyfile(src,base/"webagy"/src.name)
        ext=candidate/"companion"
        ui=base/"ui"
        ui.mkdir()
        for name in ("quota-core.js","quota-dom.js","chat-dom.js","route.mjs","popup.css","logo32.png"):
            shutil.copyfile(ext/name,ui/name)
        for name in ("usage-worker.mjs","usage-refresh.mjs","chat-worker.mjs","background.mjs"):
            (ui/name).write_text("const chrome=globalThis.workerChrome;\n"+(ext/name).read_text(encoding="utf8"),encoding="utf8")
        shutil.copyfile(candidate/"tools"/"pin-fixture.mjs",ui/"pin-fixture.mjs")
        # The only URL substituted is that of this disposable offline page. The
        # production guard and every simulated navigation still have to pass slot().
        reader=(ext/"usage-reader.js").read_text(encoding="utf8")
        assert reader.count("location.href")>=2
        (ui/"usage-reader.mjs").write_text("const chrome=globalThis.fixtureChrome;\n"+reader.replace(
            "location.href","globalThis.fixtureURL"),encoding="utf8")
        shutil.copyfile(candidate/"tools"/"chat-fixture.mjs",ui/"chat-fixture.mjs")
        (ui/"chat-reader.mjs").write_text("const chrome=globalThis.fixtureChrome;\n"+
            (ext/"chat-reader.js").read_text(encoding="utf8").replace("location.href","globalThis.fixtureURL"),encoding="utf8")
        popup=(ext/"popup.html").read_text(encoding="utf8").split("<body>")[1].split("<script")[0]
        (ui/"popup.mjs").write_text("const chrome=globalThis.popupChrome;\n"+
                                     (ext/"popup.mjs").read_text(encoding="utf8"),encoding="utf8")
        (ui/"index.html").write_text("""<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';script-src 'self';style-src 'self';img-src 'self';connect-src 'none';frame-src 'none';form-action 'none';base-uri 'none'">
<link rel="stylesheet" href="popup.css"><link rel="stylesheet" href="frame.css"><script type="module" src="test.mjs"></script><body></body>""",encoding="utf8")
        (ui/"test.mjs").write_text("const popupHTML="+json.dumps(popup)+";\n"+
                    (candidate/"tools/quota-fixtures.mjs").read_text(encoding="utf8"),encoding="utf8")
        (ui/"frame.css").write_text("html{background:#f1f2f4}body{background:white;color-scheme:light;margin:16px auto;border-radius:16px;box-shadow:0 3px 14px #0002}",encoding="utf8")
        result=base/"out/desktop-test/result.json"
        p=subprocess.run([str(base/"WebAGY.exe"),"--smoke"],cwd=base,timeout=80)
        if p.returncode or not result.exists():
            extra=base/"out/desktop-test/error.txt"
            raise RuntimeError(str({k:v for k,v in json.loads(result.read_text(encoding="utf-8-sig")).items() if k in ('error','stack')})[:1200] if result.exists() else
                               extra.read_text(encoding="utf-8-sig")[:500] if extra.exists() else "DOM host failed")
        record=json.loads(result.read_text(encoding="utf-8-sig"))
        assert record["ok"] and len(record["checks"])>=18 and not (base/"local").exists()
        frames=record.pop("syntheticFrames")
        assert len(frames)==8 and [w["event"] for w in frames]==["sample"]*8
        store=Store(base/"isolated-usage")
        for n,frame in enumerate(frames):
            assert native.handle(store,frame)=={"status":"synced"}
            state=quotas.read(store.base)
            assert state["windows"]==frame["windows"] and state["at"]==frame["at"]
        assert [w["used"] for w in state["windows"]]==[4200,2400]
        record["checks"].append("Synthetic foreground and background frames accepted by real native handler")
        shot=base/"out"/"46-pinned-popup.png"
        assert shot.is_file()
        shutil.copyfile(shot,out/shot.name)
        record.update(scope="Hidden isolated offline WebView2. Synthetic usage pages and simulated Chrome extension API.")
        (out/"usage-dom-check.json").write_text(json.dumps(record,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
        print("Usage card DOM checks:",len(record["checks"]))


if __name__=="__main__":
    main()
