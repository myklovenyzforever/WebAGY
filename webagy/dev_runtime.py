"""Pinned local interpreters. Programs run only in a new offline Windows AppContainer."""
from __future__ import annotations
import contextlib
import importlib.metadata
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from . import drive_paths as dp, local_tests as rt
from .dev_snapshot import file_name
from .guard import DATA,ROOT,Fault,local_path,linked,require,safe_text

MAX_SECONDS=180
SCIENCE={"numpy","numpy.libs","pandas","pandas.libs","dateutil","six.py","tzdata","pytz"}
SKIP={"__pycache__","test","tests","testing_data","benchmarks","doc","docs","examples","_examples"}
GIT_DLLS=("libpcre2-8-0.dll","libiconv-2.dll","libintl-8.dll","libwinpthread-1.dll",
          "zlib1.dll","libgcc_s_seh-1.dll","libcrypto-3-x64.dll","libzstd.dll")


def git_binary():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\GitForWindows") as key:
            base=local_path(Path(winreg.QueryValueEx(key,"InstallPath")[0]))
        for name in ("ucrt64","mingw64"):
            candidate=base/name/"bin"/"git.exe"
            if candidate.is_file():
                return local_path(candidate)
    except (OSError,TypeError,ValueError):
        pass
    raise Fault("GIT","没有找到机器级 Git for Windows 安装")


def gh_binary():
    try:
        exe=local_path(Path(os.environ["ProgramFiles"])/"GitHub CLI"/"gh.exe")
        if exe.is_file():return exe
    except (OSError,KeyError):pass
    raise Fault("GH","未找到标准安装的 GitHub CLI")


def stage_git(stage):
    source=git_binary()
    dest=stage/"git-runtime"
    dest.mkdir()
    for name in ("git.exe",*GIT_DLLS):
        p=source.parent/name
        if p.is_file():shutil.copyfile(local_path(p),dest/name)
    return dest/"git.exe"


def science_versions():
    base=Path(sys.base_prefix)/"Lib"/"site-packages"
    versions={}
    for name in ("numpy","pandas"):
        try:
            dist=importlib.metadata.distribution(name)
            if Path(dist.locate_file("")).resolve()==base and re.fullmatch(r"[0-9a-zA-Z.+-]{1,40}",dist.version):
                versions[name]=dist.version
        except (importlib.metadata.PackageNotFoundError,OSError):pass
    return versions


def copy_science(stage,stop):
    require(science_versions(),"RUNTIME","当前 Python 没有可用的 NumPy 或 pandas")
    base=local_path(Path(sys.base_prefix)/"Lib"/"site-packages")
    dest=stage/"bin"/"Lib"
    count=total=0
    for name in sorted(SCIENCE):
        parent=base/name
        if not parent.exists():continue
        local_path(parent)
        todo=[parent]
        while todo:
            src=todo.pop()
            st=src.lstat()
            require(not linked(st),"RUNTIME","科学库包含链接，已停止")
            if src.is_dir():
                if src.name not in SKIP and not src.name.startswith("."):
                    todo.extend(src.iterdir())
                continue
            if (src.suffix.lower() not in {".py",".dll",".pyd"} and name not in {"tzdata","pytz"}):continue
            count+=1
            total+=st.st_size
            require(count<=12000 and total<=300*1024*1024 and st.st_nlink==1,"RUNTIME","科学库文件数量、格式或大小异常")
            if count%150==0:stop()
            dst=dest/src.relative_to(base)
            dst.parent.mkdir(parents=True,exist_ok=True)
            with src.open("rb") as a,dst.open("xb") as b:shutil.copyfileobj(a,b)


def _release_stage(temp,stage,stamp):
    # Windows can still have an image section open briefly after the job has
    # drained. Retry only teardown of the same private directory, never work.
    for delay in (0,.025,.05,.1,.2,.4,.5,.75):
        if delay:
            time.sleep(delay)
            try:
                same=os.path.samestat(stamp,stage.lstat()) and local_path(stage)==stage
            except FileNotFoundError:
                return
            require(same,"STAGE","隔离目录已被替换，已停止清理")
        try:
            temp.cleanup()
            return
        except OSError as exc:
            if getattr(exc,"winerror",0) not in (5,32,33):raise
    raise Fault("STAGE_BUSY","隔离目录中的临时文件仍被占用。未重新执行任务。")


@contextlib.contextmanager
def stage_for(store):
    base=local_path(store.base)
    require(base==DATA or ROOT/"out" in base.parents,"STAGE","工作目录已改变")
    temp=tempfile.TemporaryDirectory(dir=base,prefix="dev-")
    stage=local_path(Path(temp.name))
    require(stage.parent==base and stage.name.startswith("dev-"),"STAGE","隔离目录异常")
    stamp=stage.lstat()
    try:
        (stage/"project").mkdir()
        yield stage
    finally:
        _release_stage(temp,stage,stamp)


def write_tree(stage,files,stop):
    project=stage/"project"
    for pos,(name,content) in enumerate(files.items()):
        if pos%100==0:stop()
        target=project/file_name(name)
        target.parent.mkdir(parents=True,exist_ok=True)
        require(local_path(target.parent).is_relative_to(project),"STAGE","临时目录异常")
        with target.open("xb") as f:f.write(safe_text(content).encode())


def versions(store,stop):
    # A fresh stage for each executable. No registry paths or login state in the reply.
    found={}
    for name in ("git","gh","node","python"):
        stop()
        try:
            if name=="python":
                if name in rt.engines():found[name]=sys.version.split()[0]
                continue
            with stage_for(store) as stage:
                if name=="git":exe=stage_git(stage)
                elif name=="gh":
                    exe=stage/"gh.exe"
                    shutil.copyfile(gh_binary(),exe)
                else:exe=rt.prepare(stage,"node")[0]
                code,text=rt.execute(stage,exe,["--version"],8,stop,restricted=name in {"git","gh"})
                v=re.match(r"^(?:(?:git|gh) version |v)?(\d+\.\d+\.\d+(?:\.windows\.\d+)?)\b",text)
                if not code and v:found[name]=v[1]
        except (OSError,Fault):
            stop()
    return {"versions":found,"optional_python_libraries":science_versions(),
            "execution":"Filtered UTF-8 sources in temporary read-only Windows AppContainer; offline, single process.",
            "limits":{"seconds":MAX_SECONDS,"files":4000,"total_mib":32,"file_kib":768},
            "tests":["unittest","node:test"],"git":"local inspection only"}


def script_arguments(args):
    require(type(args) is list and len(args)<=24 and all(type(x) is str for x in args),
            "ARGUMENT","入口仅接受最多 24 个文本参数")
    require(sum(len(x) for x in args)<=1500,"ARGUMENT","入口参数过长")
    for value in args:
        dp.protect_text(value)
        require(0<len(value)<=250 and not re.search(r"[\x00-\x1f\x7f;&|`<>$\\:*?\"'\u202a-\u202e\u2066-\u2069]",value)
                and not value.startswith("/") and ".." not in value.split("/")
                and not dp.NAMES.search(value) and not value.startswith("@"),
                "ARGUMENT","请使用普通数值、开关、文本或相对路径，不可提供命令、凭据或外部地址")
    return args


def _python_tests(test):
    # Root discovery stops at non-packages in CPython 3.12. For each test file
    # also discover from the directory above its enclosing package chain. This
    # keeps relative imports intact and runs each discoverable suite just once.
    common=r"""from pathlib import Path
def suite_root(p):
    base=p.parent
    while base!=Path('.') and (base/'__init__.py').is_file():
        base=base.parent
    return base
"""
    if test:
        return common+r"""p=Path(sys.argv[1])
tests=unittest.defaultTestLoader.discover(str(p.parent),pattern=p.name,top_level_dir=str(suite_root(p)))"""
    return common+r"""tests=unittest.TestSuite()
for base in sorted({Path('.')} | {suite_root(p) for p in Path('.').rglob('test*.py')}):
    tests.addTests(unittest.TestLoader().discover(str(base),top_level_dir=str(base)))"""


def native(store,files,kind,stop,*,entry="",args=None,test="",science=False):
    require(kind in ("python","node") and kind in rt.engines(),"RUNTIME","该解释器不可用")
    require(type(science) is bool and (not science or kind=="python"),"RUNTIME","科学库仅支持 Python")
    if entry or test:
        name=file_name(entry or test)
        require(name in files and rt.is_entry(name,kind) and not (entry and test),
                "ENTRY","请输入目录内已有的源码相对路径，注意大小写和后缀")
    if entry:script_arguments(args or [])
    else:require(not args,"ARGUMENT","测试不接受命令参数")
    try:
        with stage_for(store) as stage:
            stop()
            exe,command=rt.prepare(stage,kind)
            if science:copy_science(stage,stop)
            write_tree(stage,files,stop)
            if entry:
                command=[*rt.entry_args(kind,entry),*(args or [])]
            elif kind=="python":
                # A fixed launcher, not user-supplied Python command text.
                loader=_python_tests(test).replace("\n","\n    ")
                script=rt.PYTHON.replace("tests=unittest.defaultTestLoader.discover('.',top_level_dir='.')",loader)
                command=[*command[:-1],script,test]
            elif test:command.extend(["--","./"+test])
            stop()
            code,output=rt.execute(stage,exe,command,MAX_SECONDS,stop,scientific=science,
                                   test_frames=not entry and kind=="python")
            stop()
            # Scan the complete captured result before selecting excerpts.
            dp.protect_text(output)
            version=("CPython "+sys.version.split()[0] if kind=="python" else "Node.js")
            if entry:
                report={"runtime":version+" · AppContainer","entry":entry,
                        "state":"ok" if code==0 else "failed","exit_code":code,
                        "log":rt.sanitize(output,stage)}
            else:
                try:report=rt.parse(code,output,kind,stage,files)
                except (ValueError,KeyError,TypeError,Fault):
                    report={"state":"failed","runtime":version+" · AppContainer",
                            "log":rt.sanitize(output,stage) or "测试进程未产生完整结果"}
                report["exit_code"]=code
                report["test_file"]=test or None
            if science:report["python_libraries"]=science_versions()
            dp.protect_text(report["log"])
            return report
    except Fault:raise
    except Exception:
        raise Fault("NATIVE","启动本机隔离进程失败，未使用宿主终端降级运行") from None
