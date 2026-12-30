"""Cold-start recovery in a disposable offline WebView2 profile, never the user's data."""
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from webagy.guard import ROOT
from tools.release import DIRS

# Use the production restore path in the smoke host while keeping its hidden
# window, disposable profile, disabled clipboard and local-only test bridge.
EXERCISE = r"""
export async function exercise({rpc,go,action,ctx}){
  const wait=async f=>{
    for(let n=0;n<100;n++){
      const v=f();if(v)return v;
      await new Promise(r=>setTimeout(r,80));
    }
    throw Error("等待编辑器超时");
  };
  const current=()=>document.querySelector(".CodeMirror")?.CodeMirror;
  const other=()=>document.querySelector("#other-pane")?.contentDocument;
  const second=()=>other()?.querySelector(".CodeMirror")?.CodeMirror;
  const check=(v,k)=>{if(!v)throw Error(k);};
  const left="# left buffer",right="# right buffer";
  if(!ctx().data.projects.length){
    await go(await rpc("example"));
    const id=ctx().data.works.find(w=>w.title==="吸附曲线分析").id;
    await action("desk-edit","units.py");
    (await wait(current)).replaceRange(left+"\n",{line:0,ch:0});
    await action("duo-down",id);
    const button=await wait(()=>other()?.querySelector(".peer-actions [data-do=toggle-right]"));
    if(!other().querySelector(".explorer"))button.click();
    (await wait(()=>other()?.querySelector('[data-do=open-file][data-value="units.py"]'))).click();
    (await wait(()=>other()?.querySelector('[data-do=desk-edit]'))).click();
    (await wait(second)).replaceRange(right+"\n",{line:0,ch:0});
    current().setCursor({line:1,ch:1});second().setCursor({line:2,ch:1});
    await action("window","close");
    return;
  }
  check(document.querySelector("#panes").dataset.duo==="down","split");
  const a=await wait(current),b=await wait(second);
  check(a.getLine(0)===left&&b.getLine(0)===right,"wrong buffer");
  check(a.getCursor().line===1&&b.getCursor().line===2,"cursor");
  check(document.querySelector(".dirty")&&other()?.querySelector(".dirty"),"dirty");
  const rightId=ctx().data.works.find(w=>w.title==="吸附曲线分析").id;
  check(ctx().wid!==rightId&&ctx().wid,"distinct owners");
  for(const work of [ctx().wid,rightId]){
    const text=await rpc("file",{work,path:"units.py"});
    check(!text.includes("buffer"),"unexpected save");
  }
  await rpc("finished",{ok:true,checks:["direction","independent working copies","both cursors","dirty flags","no automatic publication"]});
}
"""


def main():
    out=ROOT/"out"
    with tempfile.TemporaryDirectory(dir=out,prefix="restart-",ignore_cleanup_errors=True) as tmp:
        base=Path(tmp)
        shutil.copyfile(ROOT/"WebAGY.exe",base/"WebAGY.exe")
        for directory in ("ui","webagy","examples/MOF 吸附","examples/吸附筛选"):
            (base/directory).mkdir(parents=True,exist_ok=True)
            for p in (ROOT/directory).iterdir():
                if p.suffix in DIRS[directory] and p.name!="service-icon.mjs":
                    shutil.copyfile(p,base/directory/p.name)
        def edit(name,old,new):
            p=base/name
            text=p.read_text(encoding="utf8")
            assert text.count(old)==1,old
            p.write_text(text.replace(old,new),encoding="utf8")
        edit("webagy/desktop.py","store = Store(tmp.name)",'store = Store(ROOT/"out"/"isolated")')
        edit("ui/app.mjs",'smoke = location.search==="?smoke=1"','smoke = false')
        edit("ui/app.mjs",'if(smoke) {\n    const {exercise}', 'if(!peer) {\n    const {exercise}')
        edit("ui/app.mjs",'if(smoke)rpc("finished"','if(!peer)rpc("finished"')
        (base/"ui/smoke.mjs").write_text(EXERCISE,encoding="utf8")
        result=base/"out/desktop-test/result.json"
        for turn in (1,2):
            p=subprocess.run([str(base/"WebAGY.exe"),"--smoke"],cwd=base,timeout=50)
            if p.returncode:
                raise RuntimeError(result.read_text(encoding="utf-8-sig")[:700] if result.exists() else "WebView2 startup failed")
            if turn==1:
                assert not result.exists()
                time.sleep(.7)
        record=json.loads(result.read_text(encoding="utf-8-sig"))
        assert record["ok"] and len(record["checks"])==5 and not (base/"local").exists()
        record.update(process_starts=2,scope="Disposable hidden WebView2 profile and database, synthetic local work only")
        (out/"restart-check.json").write_text(json.dumps(record,indent=2)+"\n",encoding="utf8")
        print(record)


if __name__=="__main__":
    main()
