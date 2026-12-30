"""Exercise child streams and timeout cleanup with the actual npm startup path."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from .console_check import check_npm_windows
from webagy import local_tests as rt, env_node, env_sources, dev_runtime, progress
from webagy.guard import ROOT, Fault


PARENT=r"""'use strict';
const cp = require('node:child_process');
const assert = require('node:assert/strict');
const file = 'leaf.cjs';
(async()=>{
  const exe = process.execPath;
  const sync = cp.spawnSync(exe,[file],{input:'sample',encoding:'utf8'});
  assert.equal(sync.status,0);
  assert.equal(sync.stdout,'sample:out');
  assert.equal(sync.stderr,'err');
  assert.equal(cp.execFileSync(exe,[file],{stdio:['ignore','pipe','ignore']}).toString(),':out');
  const failed = cp.spawnSync(exe,[file,'fail'],{encoding:'utf8'});
  assert.equal(failed.status,7);
  assert.equal(failed.stderr,'err');
  assert.throws(()=>cp.execFileSync(exe,[file,'fail'],{stdio:['ignore','pipe','pipe']}),e=>e.status===7 && e.stderr.toString()==='err');
  assert.throws(()=>cp.spawnSync(exe,[file],{maxBuffer:2}),e=>e.code==='ENOBUFS');
  assert.throws(()=>cp.fork(file),e=>e.code==='ENOTSUP');
  console.log('sync-and-failure-ok');
  const replies = await Promise.all([1,2].map(i=>new Promise((resolve,reject)=>{
    const p=cp.spawn(exe,[file,'delay'],{stdio:['ignore','pipe','pipe']});
    let text='',err='',early=false;
    p.on('error',reject);
    p.stdout.on('data',d=>{text+=d; if (p.exitCode===null) early=true;});
    p.stderr.on('data',d=>err+=d);
    p.on('close',code=>resolve({text,err,early,code}));
  })));
  for(const r of replies) assert.deepEqual(r,{text:':out-end',err:'err',early:true,code:0});
  const result=await require('node:util').promisify(cp.execFile)(exe,[file]);
  assert.equal(result.stdout,':out');
  assert.equal(result.stderr,'err');
  console.log('async-pipe-ok');
})().catch(e=>{console.error(e);process.exitCode=1;});
"""

LEAF=r"""'use strict';
const input = process.argv[2] ? '' : require('node:fs').readFileSync(0,'utf8');
process.stdout.write(input+':out');
process.stderr.write('err');
if(process.argv[2]==='delay') setTimeout(()=>process.stdout.write('-end'),400);
if(process.argv[2]==='fail') process.exitCode=7;
"""

BLOCK=r"""'use strict';
const cp=require('node:child_process');
cp.spawn(process.execPath,['wait.cjs'],{stdio:'inherit'});
setTimeout(()=>{},30000);
"""


def check():
    with tempfile.TemporaryDirectory(dir=ROOT/"out",prefix="npm-child-") as tmp:
        base=Path(tmp)
        src=base/"fixture"
        src.mkdir()
        (src/"package.json").write_text(json.dumps({"name":"fixture","version":"1.0.0","scripts":{"test":"node parent.cjs"}}))
        def run(files,seconds):
            inputs=env_sources.Inputs(src,lambda:None)
            with dev_runtime.stage_for(SimpleNamespace(base=base)) as stage:
                dev_runtime.write_tree(stage,files,lambda:None)
                exe,cmd,_=env_node.prepare(inputs,stage,["test"])
                result=rt.execute(stage,exe,env_node.npm_args(cmd,"test"),seconds,profile="npm")
                inputs.verify()
                return result
        with check_npm_windows() as counts:
            code,out=run({"parent.cjs":PARENT,"leaf.cjs":LEAF},26)
            assert code==0 and 'sync-and-failure-ok' in out and 'async-pipe-ok' in out,out[-1200:]
            print("Nested npm: synchronous input, streamed parallel output, failed child status and bounds passed",flush=True)
            messages=[]
            marker=progress._sink.set(messages.append)
            try:
                run({"parent.cjs":BLOCK,"wait.cjs":"console.log('child-started'); setTimeout(()=>{},30000);"},6)
            except Fault as exc:
                assert exc.code=="TIMEOUT" and any('child-started' in line for line in messages),str(exc)
            else:raise AssertionError("Expected an isolated npm timeout")
            finally:progress._sink.reset(marker)
        assert not list(base.glob("dev-*"))
        print("Timed out npm tree drained and its temporary stage removed.",counts,flush=True)
        return dict(nested_streams=True,child_errors=True,timeout_clean=True,windows=counts)


if __name__=="__main__":
    print(json.dumps(check()))
