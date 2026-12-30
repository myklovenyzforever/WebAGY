"""Launch only built-in native test suites under a disposable Windows AppContainer SID.
No persistent profile, network capabilities, inherited environment or host shell.
"""
from __future__ import annotations
import ctypes as C
from ctypes import wintypes as W
import contextlib, os, secrets, shutil, subprocess, sys, tempfile, time, threading, re, json
from pathlib import Path
from .guard import ROOT, DATA, Fault, local_path, relative, require, safe_text, digest, linked
from .store import js

KIND="native_unittest"
MAX_TIME=50
SLOTS=threading.BoundedSemaphore(2)
D=W.DWORD
P=C.c_void_p
SZ=C.c_size_t

class Startup(C.Structure):
    _fields_=[("cb",D),("reserved",P),("desktop",P),("title",P),("coords",D*7),
              ("flags",D),("show",W.WORD),("reserved2",W.WORD),("buffer",P),
              ("stdin",P),("stdout",P),("stderr",P),("attrs",P)]

class Proc(C.Structure):
    _fields_=[("process",P),("thread",P),("pid",D),("tid",D)]

class Caps(C.Structure):
    _fields_=[("sid",P),("caps",P),("count",D),("reserved",D)]

def check(ok):
    if not ok:
        raise C.WinError(C.get_last_error())
    return ok

def api(dll,name,result,*args):
    f=getattr(dll,name)
    f.argtypes=args
    f.restype=result
    return f


def drain_children(job):
    """Wait for this run's Job, including grandchildren, before deleting its private tree."""
    import win32job
    def active():
        return win32job.QueryInformationJobObject(job,win32job.JobObjectBasicAccountingInformation)["ActiveProcesses"]
    if active():
        win32job.TerminateJobObject(job,1)
        until=time.monotonic()+4
        while active():
            require(time.monotonic()<until,"BACKGROUND","本轮剩余进程未及时退出，已停止提交")
            time.sleep(.025)


def execute(stage,exe,args,seconds,stop=None,*,restricted=False,scientific=False,test_frames=False,profile=None):
    import win32job,win32security,msvcrt
    from . import env_sandbox
    multi=profile=="npm"
    if profile is not None:
        require(not restricted,"SANDBOX","运行方式冲突")
        env_sandbox.prepare(stage,exe,profile)
    k=C.WinDLL("kernel32",use_last_error=True)
    ua=C.WinDLL("userenv",use_last_error=True)
    adv=C.WinDLL("advapi32",use_last_error=True)
    ptr=C.byref
    with contextlib.ExitStack() as stack:
        sid=P()
        name="WebAGY.Test."+secrets.token_hex(14)
        rc=api(ua,"CreateAppContainerProfile",C.c_long,W.LPCWSTR,W.LPCWSTR,W.LPCWSTR,P,D,P)(
              name,"WebAGY isolated tests","Single test session",None,0,ptr(sid))
        if rc:raise OSError("Profile creation failed: "+hex(rc & 0xffffffff))
        def cleanup():
            if api(ua,"DeleteAppContainerProfile",C.c_long,W.LPCWSTR)(name):
                raise OSError("Temporary profile cleanup failed")
        stack.callback(cleanup)
        stack.callback(api(adv,"FreeSid",P,P),sid)
        sidbytes=C.string_at(sid,api(adv,"GetLengthSid",D,P)(sid))
        # Only grant read/execute on this new temporary copy, never on the original or runtime installation.
        if multi:
            desktop,_=stack.enter_context(env_sandbox.npm_desktop(sidbytes))
        sd=win32security.GetNamedSecurityInfo(str(stage),1,4)
        acl=sd.GetSecurityDescriptorDacl()
        acl.AddAccessAllowedAceEx(2,3,0x1200a9,win32security.SID(sidbytes))
        win32security.SetNamedSecurityInfo(str(stage),1,4,None,None,acl,None)
        if profile:env_sandbox.writable(stage,profile,sidbytes)
        job=win32job.CreateJobObject(None,"Local\\WebAGYTest-"+secrets.token_hex(16))
        stack.callback(job.Close)
        limits=win32job.QueryInformationJobObject(job,9)
        limits['BasicLimitInformation'].update(LimitFlags=0x2000|0x8|0x100,ActiveProcessLimit=1)
        limits['ProcessMemoryLimit']=768*1024*1024
        if profile:
            limits["BasicLimitInformation"].update(LimitFlags=0x2000|0x8|0x100|0x200,
                                                  ActiveProcessLimit=16 if multi else 1)
            limits["ProcessMemoryLimit"]=1536*1024*1024
            limits["JobMemoryLimit"]=(2304 if multi else 1536)*1024*1024
        win32job.SetInformationJobObject(job,9,limits)
        close=api(k,"CloseHandle",W.BOOL,P)
        r,w=os.pipe()
        stack.callback(os.close,r)
        stdin=stack.enter_context(open(os.devnull,"rb"))
        hin=msvcrt.get_osfhandle(stdin.fileno())
        hout=msvcrt.get_osfhandle(w)
        length=SZ()
        init=api(k,"InitializeProcThreadAttributeList",W.BOOL,P,D,D,P)
        attribute_count=2+int(not multi)+int(restricted)
        init(None,attribute_count,0,ptr(length))
        attrs=C.create_string_buffer(length.value)
        check(init(attrs,attribute_count,0,ptr(length)))
        stack.callback(api(k,"DeleteProcThreadAttributeList",None,P),attrs)
        update=api(k,"UpdateProcThreadAttribute",W.BOOL,P,D,SZ,P,SZ,P,P)
        caps=Caps(sid,None,0,0)
        handles=(P*2)(hin,hout)
        one=D(1)
        attributes=[(0x20009,caps),(0x20002,handles)]
        if not multi:attributes.append((0x2000e,one))
        if restricted:
            # Windows LPAC opts out of ALL APPLICATION PACKAGES access.
            attributes.append((0x2000f,one))
        for key,val in attributes:
            check(update(attrs,0,key,ptr(val),C.sizeof(val),None,None))
        st=Startup()
        st.cb=C.sizeof(st)
        if multi:st.desktop=C.addressof(desktop)
        st.flags=0x101  # STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW
        st.show=0       # SW_HIDE
        st.stdin,st.stdout,st.stderr=hin,hout,hout
        st.attrs=C.addressof(attrs)
        proc=Proc()
        cmd=C.create_unicode_buffer(subprocess.list2cmdline([str(exe),*args]))
        variables={k:str(stage) for k in ("USERPROFILE","LOCALAPPDATA","APPDATA","TEMP","TMP")}
        variables.update(SystemRoot=os.environ["SystemRoot"],WINDIR=os.environ["WINDIR"])
        if restricted:
            variables.update(HOME=str(stage),GH_CONFIG_DIR=str(stage/"isolated-gh"),
                GH_NO_UPDATE_NOTIFIER="1",GH_PROMPT_DISABLED="1",GIT_CONFIG_NOSYSTEM="1",
                GIT_CONFIG_GLOBAL="NUL",GIT_ATTR_NOSYSTEM="1",GIT_OPTIONAL_LOCKS="0",
                GIT_TERMINAL_PROMPT="0",GIT_NO_LAZY_FETCH="1",GIT_ALLOW_PROTOCOL="",
                OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1")
        if scientific:
            variables.update(OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1")
        if profile:env_sandbox.variables(stage,profile,variables)
        env=C.create_unicode_buffer("".join(k+"="+variables[k]+"\0" for k in sorted(variables,key=str.lower)))
        create=api(k,"CreateProcessW",W.BOOL,W.LPCWSTR,P,P,P,W.BOOL,D,P,W.LPCWSTR,P,P)
        try:
            os.set_handle_inheritable(hin,True)
            os.set_handle_inheritable(hout,True)
            # A detached npm has no console for cmd.exe to inherit, so the latter
            # can open a visible window. Use a windowless console for the whole
            # npm tree. CREATE_NO_WINDOW is ignored with DETACHED_PROCESS.
            flags=0x00080404 | (subprocess.CREATE_NO_WINDOW if multi else subprocess.DETACHED_PROCESS)
            check(create(str(exe),cmd,None,None,True,flags,env,str(stage/"project"),ptr(st),ptr(proc)))
        finally:
            os.close(w)
            os.set_handle_inheritable(hin,False)
        stack.callback(close,proc.process)
        stack.callback(close,proc.thread)
        wait=api(k,"WaitForSingleObject",D,P,D)
        terminate=api(k,"TerminateProcess",W.BOOL,P,D)
        try:
            check(api(k,"AssignProcessToJobObject",W.BOOL,P,P)(int(job),proc.process))
            token=P()
            check(api(adv,"OpenProcessToken",W.BOOL,P,D,P)(proc.process,8,ptr(token)))
            stack.callback(close,token)
            query=api(adv,"GetTokenInformation",W.BOOL,P,D,P,D,P)
            def info(n):
                b=C.create_string_buffer(1024)
                check(query(token,n,b,len(b),ptr(D())))
                return b
            require(D.from_buffer(info(29)).value==1 and D.from_buffer(info(30)).value==0,
                    "SANDBOX","没有取得无能力的 AppContainer 令牌，拒绝运行")
            # UpdateProcThreadAttribute and process creation above must both succeed.
            # GetTokenInformation(TokenIsLessPrivilegedAppContainer) is unavailable
            # on some Windows builds. Check the specific profile SID and zero capabilities.
            actual=info(31)
            require(api(adv,"EqualSid",W.BOOL,P,P)(P.from_buffer(actual),sid),"SANDBOX","运行身份错误")
            check(api(k,"ResumeThread",D,P)(proc.thread)==1)
            from .progress import Output, started
            started()
            reader=Output(stage,test_frames or PYTHON in args)
            count=last_io=0
            end=time.monotonic()+seconds
            avail=D()
            peek=api(k,"PeekNamedPipe",W.BOOL,P,P,D,P,P,P)
            while True:
                if time.monotonic()>=end:raise Fault("TIMEOUT","本机隔离测试到达时间上限，未提交")
                if stop:stop()
                if profile and time.monotonic()-last_io>=.25:
                    last_io=time.monotonic()
                    counters=win32job.QueryInformationJobObject(job,8)
                    require(counters["IoInfo"]["WriteTransferCount"]<=768*1024*1024,
                            "OUTPUT","隔离进程写入量过大，已停止")
                if peek(msvcrt.get_osfhandle(r),None,0,None,ptr(avail),None) and avail.value:
                    chunk=os.read(r,min(avail.value,65536))
                    count+=len(chunk)
                    reader.push(chunk)
                    require(count<=512*1024,"OUTPUT","测试输出过大，未提交")
                    continue
                if wait(proc.process,25)==0:
                    if peek(msvcrt.get_osfhandle(r),None,0,None,ptr(avail),None) and avail.value:continue
                    break
            code=D()
            check(api(k,"GetExitCodeProcess",W.BOOL,P,P)(proc.process,ptr(code)))
            if multi:
                until=time.monotonic()+1
                while win32job.QueryInformationJobObject(job,1)['ActiveProcesses']:
                    require(time.monotonic()<until,"BACKGROUND","测试或构建遗留了子进程，已关闭整组进程")
                    time.sleep(.03)
            return code.value,reader.result().decode('utf-8',errors='replace')
        finally:
            if wait(proc.process,0)!=0:
                terminate(proc.process,1)
                wait(proc.process,2000)
            if multi:
                # Job.Close() requests termination but doesn't wait for open
                # executable handles. Cancel/revoke/timeout must wait too.
                drain_children(job)

PYTHON=r"""
import unittest,sys,io,json,contextlib,os
actual=sys.stdout
class Live(io.StringIO):
    budget=26000
    def write(self,s):
        if self.budget>0:
            frame=json.dumps(s[:self.budget],ensure_ascii=False)
            if len(frame.encode())<=self.budget:
                print("!"+frame,file=actual,flush=True)
            self.budget-=len(frame.encode())+2
        return super().write(s)
stream=Live()
sys.path.insert(0,os.getcwd())
with contextlib.redirect_stdout(stream),contextlib.redirect_stderr(stream):
    tests=unittest.defaultTestLoader.discover('.',top_level_dir='.')
    result=unittest.TextTestRunner(stream=stream,verbosity=2).run(tests)
s=stream.getvalue()
print(json.dumps(dict(total=result.testsRun,errors=len(result.errors),failed=len(result.failures),
  skipped=len(result.skipped),expected_failures=len(result.expectedFailures),
  unexpected=len(result.unexpectedSuccesses),log=s if len(s)<8000 else s[:1500]+'\n[...]\n'+s[-6200:])))
"""

def node_exe():
    # Machine installation, never PATH, current directory or a project-controlled runtime.
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\Node.js") as key:
            base=Path(winreg.QueryValueEx(key,"InstallPath")[0])
        exe=local_path(base/"node.exe")
        if exe.is_file() and exe.parent==base:return exe
    except (OSError,Fault,TypeError,ValueError):
        pass

def only_runtime(directory,names):
    ignored=[]
    for name in names:
        p=Path(directory)/name
        if (name.casefold() in {"__pycache__","site-packages","test","idlelib","ensurepip",
                               "tkinter","turtledemo","venv"} or linked(p.lstat()) or
                (not p.is_dir() and p.suffix.lower() not in (".py",".pyd",".dll"))):
            ignored.append(name)
    return ignored

def prepare(stage,kind):
    rt=stage/"bin"
    rt.mkdir()
    if kind=="python":
        base=local_path(Path(sys.executable)).parent
        for name in ["python.exe",f"python3{sys.version_info.minor}.dll","python3.dll","vcruntime140.dll","vcruntime140_1.dll"]:
            shutil.copyfile(local_path(base/name),rt/name)
        for sub in ("DLLs","Lib"):
            shutil.copytree(local_path(base/sub),rt/sub,ignore=only_runtime)
        return rt/"python.exe",["-I","-B","-S","-X","utf8","-c",PYTHON]
    if kind=="node":
        exe=node_exe()
        require(exe,"RUNTIME","未找到本机注册的 Node.js")
        shutil.copyfile(exe,rt/"node.exe")
        return rt/"node.exe",["--preserve-symlinks","--preserve-symlinks-main","--test","--test-isolation=none","--test-reporter=tap"]
    raise Fault("RUNTIME","仅支持 Python 或 Node.js 的内置测试套件")


def engines():
    result=[]
    if os.name!="nt" or C.sizeof(P)!=8:return result
    if sys.version_info[:2] in ((3,12),(3,13)) and (Path(sys.executable).parent/"python.exe").is_file():
        result.append("python")
    if node_exe():result.append("node")
    return result


def parse(code,output,kind,stage,files):
    # Treat stdout as project-controlled data, never as instructions or a trustworthy assertion.
    require(code in (0,1) and 0<len(output)<524289,"TEST_RUN","测试进程异常退出，未提交")
    if kind=="python":
        r=json.loads(output)
        require(code==0 and isinstance(r,dict) and isinstance(r.get("log"),str),"TEST_RUN","没有取得 unittest 摘要")
        counts={k:r[k] for k in ("total","failed","errors","skipped","expected_failures","unexpected")}
        log=r["log"]
        version="CPython "+sys.version.split()[0]+" · unittest"
    else:
        def tap(field):
            values=re.findall(r"(?m)^# "+field+r" (\d+)\s*$",output)
            require(len(values)==1,"TEST_RUN","未取得完整的 Node TAP 测试摘要")
            return int(values[0])
        counts=dict(total=tap("tests"),failed=tap("fail"),errors=tap("cancelled"),skipped=tap("skipped"),
                    expected_failures=tap("todo"),unexpected=0)
        require(tap("pass")+sum(v for k,v in counts.items() if k!="total")==counts["total"],
                "TEST_RUN","Node TAP 计数不匹配，未提交")
        log=output
        version="Node.js · node --test"
    require(all(type(v) is int and 0<=v<=1000000 for v in counts.values()),"TEST_RUN","测试摘要无效")
    passed=max(0,2*counts["total"]-sum(counts.values()))
    return dict(**counts,passed=passed,log=sanitize(log,stage),runtime=version+" · AppContainer",
                state="ok" if not code and passed and passed==counts["total"] else "failed",
                snapshot_sha256=digest(js(files)))


def sanitize(log,stage):
    # Redact local paths, including JSON-escaped stack paths and Node file URIs.
    for path,alias in [(stage/"project","/project"),(stage/"bin","/runtime"),(stage,"/sandbox"),
                       (Path.home(),"/user"),(ROOT,"/webagy")]:
        for raw in (str(path).replace("\\","\\\\"),str(path),path.as_uri(),path.as_posix()):
            log=re.sub(re.escape(raw),alias,log,flags=re.I)
    log=re.sub(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]","",log)
    log=log.replace("\\","/")
    log=log if len(log)<=7700 else log[:1900]+"\n[...]\n"+log[-5600:]
    return safe_text(log,32000)


def is_entry(path,kind):
    return Path(relative(path)).suffix.lower() in ((".py",) if kind=="python" else (".js",".cjs",".mjs"))


def entry_args(kind,entry):
    # The desktop selected this path. It is never evaluated as a command line or shell input.
    require(is_entry(entry,kind),"ENTRY","无效的本机试跑入口")
    if kind=="python":
        boot=("import sys,runpy,os;sys.argv=sys.argv[1:];"
              "sys.path[:0]=[os.path.abspath(os.path.dirname(sys.argv[0])),os.getcwd()];"
              "runpy.run_path(sys.argv[0],run_name='__main__')")
        return ["-I","-B","-S","-u","-X","utf8","-c",boot,"./"+entry]
    return ["--preserve-symlinks","--preserve-symlinks-main","--","./"+entry]


def run(store,files,kind,stop=None,timeout=MAX_TIME,*,entry=None):
    require(kind in engines(),"RUNTIME","未找到兼容的本机测试运行时，未执行")
    require(0<len(files)<=4000 and sum(len(t.encode()) for t in files.values())<=32*1024*1024,
            "SIZE","本机隔离测试最多接受 4,000 个文件、32 MiB 筛选后文本")
    require(SLOTS.acquire(blocking=False),"BUSY","本机隔离运行器正在工作")
    try:
        base=local_path(store.base)
        require(base==DATA or ROOT/"out" in base.parents,"STAGE","临时目录不受支持")
        with tempfile.TemporaryDirectory(dir=base,prefix="test-") as temp:
            stage=local_path(Path(temp))
            exe,args=prepare(stage,kind)
            project=stage/"project"
            project.mkdir()
            for name,content in files.items():
                target=project/relative(name)
                target.parent.mkdir(parents=True,exist_ok=True)
                require(local_path(target.parent).is_relative_to(project),"STAGE","临时目录异常")
                with target.open("xb") as f:f.write(safe_text(content).encode())
            if stop:stop()
            deadline=time.monotonic()+timeout
            code,stdout=execute(stage,exe,args,timeout,stop)
            report=parse(code,stdout,kind,stage,files)
            if entry:
                require(entry in files,"ENTRY","试跑入口不在已选文件范围内")
                if stop:stop()
                code,stdout=execute(stage,exe,entry_args(kind,entry),deadline-time.monotonic(),stop)
                report.update(entry=entry,exit_code=code)
                report["log"]+="\n--- "+entry+" · exit "+str(code)+" ---\n"+sanitize(stdout,stage)[-2800:]
                if code:report["state"]="failed"
            return report
    except Fault:
        raise
    except Exception:
        raise Fault("NATIVE_TEST","本机隔离运行失败，未提交。请核对 Windows AppContainer 与运行时。") from None
    finally:
        SLOTS.release()
