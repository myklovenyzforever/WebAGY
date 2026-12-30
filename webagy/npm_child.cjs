'use strict';

// Loaded only by npm and its Node descendants in the disposable AppContainer.
// Windows libuv can retry a forbidden named pipe indefinitely. Non-interactive
// commands can instead inherit descriptors in the private scratch directory.
// No shell, additional privileges, network transport or host-side relay.
const child = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { PassThrough, Writable } = require('node:stream');
const CAP = 8 * 1024 * 1024;
const scratch = path.join(__dirname, 'scratch');

function fault(message, code = 'ENOTSUP') {
  return Object.assign(new Error('WebAGY: ' + message), { code });
}

function capture(options, async) {
  const spec = options.stdio;
  const file = [];
  const outputs = [];
  let folder, stdin;
  function dispose() {
    for (const fd of file) {
      try { fs.closeSync(fd); } catch {}
    }
    if (!folder) return;
    for (const name of ['0','1','2']) {
      try { fs.unlinkSync(path.join(folder, name)); } catch {}
    }
    try { fs.rmdirSync(folder); } catch {}
    folder = undefined;
  }
  const opts = { ...options, windowsHide: true };
  if (spec === 'inherit' || spec === 'ignore') return { opts, outputs, dispose };
  const stdio = Array.isArray(spec) ? spec.slice() : [spec, spec, spec];
  if (stdio.includes('ipc')) throw fault('child IPC is unavailable in the offline runner. Use a single process or worker threads.');
  const maximum = Math.min(CAP, options.maxBuffer ?? (async ? CAP : 1024 * 1024));
  try {
    for (let i=0; i<Math.max(3, stdio.length); i++) {
      const x = stdio[i];
      if (x != null && x !== 'pipe' && x !== 'overlapped' && !(typeof x === 'number' && x < 0)) continue;
      if (i > 2) throw fault('extra piped descriptors are not supported.');
      if (i === 0 && options.input == null) {
        stdio[i] = 'ignore';
        stdin = async;
        continue;
      }
      folder ??= fs.mkdtempSync(path.join(scratch,'stdio-'));
      const name = path.join(folder, String(i));
      if (i === 0) {
        fs.writeFileSync(name, options.input, {flag:'wx', encoding:options.encoding || 'utf8'});
        file.push(stdio[i] = fs.openSync(name, 'r'));
        delete opts.input;
      } else {
        file.push(stdio[i] = fs.openSync(name, 'wx'));
        const fd = fs.openSync(name, 'r');
        file.push(fd);
        let offset = 0;
        outputs.push({ index:i, key:i===1 ? 'stdout' : 'stderr', pull() {
          const size = fs.fstatSync(fd).size;
          if (size > maximum) throw fault('child output exceeds the capture limit.', 'ENOBUFS');
          if (size < offset) throw fault('child output was truncated.', 'EIO');
          const data = Buffer.alloc(size - offset);
          for (let used=0; used<data.length;) {
            const n = fs.readSync(fd, data, used, data.length-used, offset);
            if (!n) throw fault('incomplete child output.', 'EIO');
            offset += n;
            used += n;
          }
          return data;
        }});
      }
    }
    opts.stdio=stdio;
    return { opts, outputs, dispose, stdin };
  } catch (e) {
    dispose();
    throw e;
  }
}

for (const name of ['spawnSync', 'execFileSync', 'execSync']) {
  const call=child[name];
  child[name]=function(file, args, options) {
    const hasArgs = name !== 'execSync' && Array.isArray(args);
    const opts = (hasArgs ? options : args ?? options) ?? {};
    const io = capture(opts, false);
    try {
      let result, failed;
      try { result=hasArgs ? call(file, args, io.opts) : call(file, io.opts); }
      catch(e) { failed=e; }
      const record=failed || (name==='spawnSync' ? result : {});
      for (const stream of io.outputs) {
        const data=stream.pull();
        const value=opts.encoding && opts.encoding!=='buffer' ? data.toString(opts.encoding) : data;
        record[stream.key]=value;
        if (record.output) record.output[stream.index]=value;
        if (name!=='spawnSync' && stream.index===2 && !opts.stdio && data.length) process.stderr.write(data);
      }
      if (failed) throw failed;
      return name==='spawnSync' ? result : record.stdout ?? result;
    } finally { io.dispose(); }
  };
}

const original = child.ChildProcess.prototype.spawn;
child.ChildProcess.prototype.spawn = function(options) {
  const io=capture(options,true);
  let value;
  try { value=original.call(this,io.opts); }
  catch (err) { io.dispose(); throw err; }
  if (io.stdin) {
    this.stdin=this.stdio[0]=new Writable({write(chunk,enc,done) {
      done(fault('interactive child input is unsupported. Use synchronous input or a fixture file.'));
    }});
  }
  if (!io.outputs.length) { io.dispose(); return value; }
  for (const s of io.outputs) {
    s.target=this[s.key]=this.stdio[s.index]=new PassThrough();
  }
  let finished=false;
  const drain=()=>{
    for (const s of io.outputs) {
      const buf=s.pull();
      if (buf.length) s.target.write(buf);
    }
  };
  const finish=(err)=>{
    if (finished) return;
    finished=true;
    clearInterval(timer);
    try { if (!err) drain(); }
    catch (failure) { err=failure; }
    finally {
      for (const s of io.outputs) s.target.end();
      io.dispose();
    }
    if (err) { this.kill(); this.emit('error',err); }
  };
  const timer=setInterval(()=>{
    try { drain(); } catch (err) { finish(err); }
  },35);
  timer.unref();
  this.prependOnceListener('exit',()=>finish());
  this.prependOnceListener('close',()=>finish());
  return value;
};
require('node:module').syncBuiltinESMExports();
