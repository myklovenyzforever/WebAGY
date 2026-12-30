"""One isolated child per unittest run. Only the pinned interpreter is compiled.

Wasmtime C API v52.0.1. The child is single-use, so all native resources are
released by process exit, including on a timeout. The host never imports tests.
"""
import ctypes as ct
import hashlib
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/"runtime"/"wasi" if (ROOT/"runtime"/"wasi"/"wasmtime.dll").is_file() else ROOT/"local"/"runtime"
HASHES={
    "wasmtime.dll":"074fefb4fd34ebbe0e1d60a5ef5b7103dd872baa646f9424d7ee9a2930103452",
    "python.wasm":"2b7e7e868a882c0ab926ff1c08ac0928c1185764267a56076588e6bdbac7c091",
    "python315.zip":"d9465c3cf87e492480810a0465c27c0eb200f4099ecc275c3e9b5d7a17c48000",
}

# This source executes *inside the WASI guest*, never in the local Python process.
DRIVER=r"""
import contextlib,io,json,os,sys,unittest
class Live(io.StringIO):
    budget=26000
    def write(self,s):
        if self.budget>0:
            frame=json.dumps(s[:self.budget],ensure_ascii=False)
            if len(frame.encode())<=self.budget:
                print("!"+frame,file=actual,flush=True)
            self.budget-=len(frame.encode())+2
        return super().write(s)
log=Live()
actual=sys.stdout
sys.path.insert(0,'/project')
with contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
    suite=unittest.defaultTestLoader.discover('/project',top_level_dir='/project')
    result=unittest.TextTestRunner(stream=log,verbosity=2).run(suite)
text=log.getvalue()
payload=dict(total=result.testsRun,failed=len(result.failures),errors=len(result.errors),
             skipped=len(result.skipped),unexpected=len(result.unexpectedSuccesses),
             expected_failures=len(result.expectedFailures),
             log=text if len(text)<=7000 else text[:1400]+'\n[... output truncated ...]\n'+text[-5400:],
             runtime=sys.version.split()[0],platform=sys.platform)
print(json.dumps(payload,ensure_ascii=False),file=actual,flush=True)
"""


def checked(path,sha):
    if path.resolve()!=path or path.lstat().st_nlink!=1 or path.stat().st_size>40*1024*1024:
        raise RuntimeError("runtime location")
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=sha:
        raise RuntimeError("runtime integrity")
    return data


def memory_limit():
    # The Wasm store has a tighter limit. This outer Windows job also bounds
    # native compiler memory and disallows any child process.
    from ctypes import wintypes as wt
    k=ct.WinDLL("kernel32",use_last_error=True)
    k.CreateJobObjectW.restype=wt.HANDLE
    job=k.CreateJobObjectW(None,None)
    if not job or ct.sizeof(ct.c_void_p)!=8:
        raise RuntimeError("64-bit Windows job required")
    info=ct.create_string_buffer(144)
    ct.c_uint32.from_buffer(info,16).value=0x100|0x008
    ct.c_uint32.from_buffer(info,40).value=1
    ct.c_uint64.from_buffer(info,112).value=768*1024*1024
    if not k.SetInformationJobObject(wt.HANDLE(job),9,ct.byref(info),len(info)) or \
            not k.AssignProcessToJobObject(wt.HANDLE(job),wt.HANDLE(-1)):
        raise RuntimeError("job setup failed")


def main():
    memory_limit()
    if sys.argv[1:] not in ([],["--progress"]) or not sys.flags.isolated or not sys.flags.no_site:
        raise RuntimeError("isolated startup required")
    stage=Path.cwd()
    if not ((ROOT/"local") in stage.parents or (ROOT/"out") in stage.parents) or \
            stage.resolve()!=stage or not stage.name.startswith("wasi-"):
        raise RuntimeError("invalid staging area")
    for name in ("lib","project"):
        if (stage/name).resolve()!=stage/name or not (stage/name).is_dir():
            raise RuntimeError("invalid mount")
    checked(RUNTIME/"wasmtime.dll",HASHES["wasmtime.dll"])
    binary=checked(RUNTIME/"python.wasm",HASHES["python.wasm"])
    lib=checked(RUNTIME/"python315.zip",HASHES["python315.zip"])
    with (stage/"lib"/"python315.zip").open("xb") as out:
        out.write(lib)
    dll=ct.CDLL(str(RUNTIME/"wasmtime.dll"),winmode=0x800)
    P,Z,S,B,I=ct.c_void_p,ct.c_size_t,ct.c_char_p,ct.c_bool,ct.c_int64

    def api(name,ret,*argtypes):
        f=getattr(dll,name)
        f.argtypes=argtypes
        f.restype=ret
        return f

    def ok(error):
        if error:
            raise RuntimeError("wasmtime execution failed")

    def ptr(p):
        if not p:
            raise RuntimeError("wasmtime initialization failed")
        return p

    cfg=ptr(api("wasm_config_new",P)())
    api("wasmtime_config_consume_fuel_set",None,P,B)(cfg,True)
    api("wasmtime_config_cranelift_opt_level_set",None,P,ct.c_uint8)(cfg,0)
    engine=ptr(api("wasm_engine_new_with_config",P,P)(cfg))
    store=ptr(api("wasmtime_store_new",P,P,P,P)(engine,None,None))
    api("wasmtime_store_limiter",None,P,I,I,I,I,I)(store,192*1024*1024,200000,4,8,4)
    ctx=ptr(api("wasmtime_store_context",P,P)(store))
    ok(api("wasmtime_context_set_fuel",P,P,ct.c_uint64)(ctx,26_000_000_000))
    wasi=ptr(api("wasi_config_new",P)())
    # No inherited environment, stdin, network, DNS, local user profile or writable mounts.
    api("wasi_config_allow_ip_name_lookup",None,P,B)(wasi,False)
    preopen=api("wasi_config_preopen_dir",B,P,S,S,B)
    for sub,guest in (("lib",b"/runtime/lib"),("project",b"/project")):
        ptr(preopen(wasi,str(stage/sub).encode(),guest,False))
    args=[b"/runtime/python",b"-B",b"-S",b"-P",b"-X",b"utf8",b"-c",(DRIVER if sys.argv[1:] else DRIVER.replace("log=Live()","log=io.StringIO()")).encode()]
    ptr(api("wasi_config_set_argv",B,P,Z,P)(wasi,len(args),(S*len(args))(*args)))
    ptr(api("wasi_config_set_env",B,P,Z,P,P)(wasi,2,(S*2)(b"PYTHONHOME",b"PYTHONPATH"),
          (S*2)(b"/runtime",b"/runtime/lib/python315.zip")))
    callback=ct.CFUNCTYPE(ct.c_ssize_t,P,P,Z)
    written=0
    @callback
    def collect(_,buf,n):
        nonlocal written
        if written<80000:
            chunk=ct.string_at(buf,min(n,80000-written))
            written+=len(chunk)
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()
        return n
    api("wasi_config_set_stdout_custom",None,P,callback,P,P)(wasi,collect,None,None)
    # Leave guest stderr unconnected. The fixed runner captures test output;
    # native diagnostics and startup messages never enter the report.
    ok(api("wasmtime_context_set_wasi",P,P,P)(ctx,wasi))
    linker=ptr(api("wasmtime_linker_new",P,P)(engine))
    ok(api("wasmtime_linker_define_wasi",P,P)(linker))
    module=P()
    ok(api("wasmtime_module_new",P,P,S,Z,P)(engine,binary,len(binary),ct.byref(module)))
    ok(api("wasmtime_linker_module",P,P,P,S,Z,P)(linker,ctx,b"py",2,module))
    fn=(ct.c_uint64*2)()
    ok(api("wasmtime_linker_get_default",P,P,P,S,Z,P)(linker,ctx,b"py",2,fn))
    trap=P()
    err=api("wasmtime_func_call",P,P,P,P,Z,P,Z,P)(ctx,fn,None,0,None,0,ct.byref(trap))
    code=ct.c_int(-1)
    if trap or err and (not api("wasmtime_error_exit_status",B,P,P)(err,ct.byref(code)) or code.value):
        return 2
    return 0


if __name__=="__main__":
    raise SystemExit(main())
