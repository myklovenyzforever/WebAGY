"""Resolve a project-local Python without running activation, package code or a user shell."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import os
import re
import sys
import tomllib
import winreg
from .guard import Fault,linked,local_path,require,read_regular
from .env_sources import directory,package_bytes,simple,DENY
from . import env_runner_data as runner
from . import drive_paths as dp

NO_PYTHON="项目指定的 Python 环境不可用。请核对 .venv、环境名称或已安装的 Python 次版本"
IMPORT=re.compile(r"(?m)^[ \t]*(?:from|import)\s+([a-zA-Z_]\w*)")
NAME=re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,95}")
RUNTIME_SKIPS={"site-packages","test","tests","ensurepip","tkinter","venv","idlelib","turtledemo","distutils.tests"}
DIST_SKIPS={"pip","uv","conda","keyring","virtualenv","jupyterlab","notebook","ipython","mamba"}
ALIASES={"pil":"pillow","yaml":"pyyaml","sklearn":"scikit-learn","cv2":"opencv-python",
         "skimage":"scikit-image","dateutil":"python-dateutil","bs4":"beautifulsoup4","attr":"attrs",
         "serial":"pyserial","_pytest":"pytest","dotenv":"python-dotenv"}
REGISTRY_KEYS=("PythonCore","Astral","ContinuumAnalytics","Anaconda")
SAFE_ENV_NAME=re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9._-]{0,60}")


def canon(name):
    return re.sub(r"[-_.]+","-",name.lower())


@dataclass(frozen=True)
class Python:
    base:Path
    prefix:Path
    minor:int
    kind:str
    system:bool=False

    def sites(self):
        roots=[self.prefix]
        if self.system and self.base!=self.prefix:roots.append(self.base)
        return [p/"Lib"/"site-packages" for p in roots]

    def pytest(self):
        for folder in self.sites():
            try:
                local_path(folder)
            except FileNotFoundError:continue
            if os.path.lexists(folder/"pytest"):
                p=local_path(folder/"pytest"/"__init__.py")
                if p.is_file():return "environment"
        if not runner.available(self.minor):return "unavailable"
        return "offline-8.4.2" if self.minor==9 else "offline-9.2.0"

    def describe(self):
        return dict(source=self.kind,python="3."+str(self.minor),version=self.version(),pytest=self.pytest(),
                    system_packages=self.system,activation=False)

    def version(self):
        import win32api
        fallback=f"3.{self.minor}"
        # Read a data resource; no interpreter or activation script is started.
        try:
            dll=str(local_path(self.base/f"python3{self.minor}.dll"))
            version=win32api.GetFileVersionInfo(dll,r"\StringFileInfo\000004b0\ProductVersion")
            if type(version) is str and re.fullmatch(rf"3\.{self.minor}\.\d+",version):return version
        except (win32api.error,OSError):pass
        return fallback


def engine(base,kind):
    base=local_path(base)
    require((base/"python.exe").is_file() and (base/"Lib"/"os.py").is_file(),"PYTHON",NO_PYTHON)
    native=[m for m in range(9,15) if (base/f"python3{m}.dll").is_file()]
    require(len(native)==1,"PYTHON",NO_PYTHON)
    if kind=="conda":
        local_path(base/"conda-meta")
        require(any(re.fullmatch(r"python-3\."+str(native[0])+r"\..*\.json",p.name,re.I)
                    for p in (base/"conda-meta").glob("python-*.json")),"CONDA",NO_PYTHON)
    return Python(base,base,native[0],kind)


def registered():
    """Only CPython registration directories, never PATH executables or WindowsApps aliases."""
    yield Path(sys.base_prefix)
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        for vendor in REGISTRY_KEYS:
            try:
                with winreg.OpenKey(hive,"SOFTWARE\\Python\\"+vendor) as key:
                    for i in range(min(32,winreg.QueryInfoKey(key)[0])):
                        try:
                            tag=winreg.EnumKey(key,i)
                            raw=winreg.QueryValue(key,tag+r"\InstallPath")
                            if isinstance(raw,str) and re.fullmatch(r"[a-zA-Z]:[\\/][^:]*",raw):
                                yield Path(raw)
                        except OSError:pass
            except OSError:pass


def conda_roots():
    """Recognize conda's local prefix registry, common locations and named envs. Never read .condarc."""
    home=Path.home()
    for source in [home/".conda"/"environments.txt"]:
        try:
            lines=read_regular(local_path(source),128*1024).decode("utf-8-sig").splitlines()
            for item in lines[:120]:
                if re.fullmatch(r"[a-zA-Z]:[\\/][^:\x00]+",item.strip()):
                    yield Path(item.strip())
        except (Fault,OSError,UnicodeError):pass
    active=os.environ.get("CONDA_PREFIX","")
    if re.fullmatch(r"[a-zA-Z]:[\\/][^:\x00]+",active):yield Path(active)
    parents=[home/".conda"/"envs"]
    for parent in (home,home/"AppData/Local",Path(os.environ.get("ProgramData","C:/ProgramData")),
                   *(Path(f"{k}:/") for k in "CDE")):
        for name in ("miniconda3","anaconda3","miniforge3","mambaforge"):
            base=parent/name
            try:local_path(base/"conda-meta")
            except (OSError,Fault):continue
            yield base
            parents.append(base/"envs")
    for folder in parents:
        try:
            local_path(folder)
            for i,p in enumerate(folder.iterdir()):
                if i>=96:break
                if SAFE_ENV_NAME.fullmatch(p.name):yield p
        except (OSError,Fault):pass


def catalog():
    entries={}
    system=list(registered())
    for prefix in dict.fromkeys([*system,*conda_roots()]):
        try:
            base=local_path(prefix)
            if base in entries:continue
            conda=(base/"conda-meta").is_dir()
            if not conda and base not in system:continue
            entries[base]=engine(base,"conda" if conda else ("default" if base==Path(sys.base_prefix) else "registered"))
        except (OSError,Fault,ValueError):continue
    return list(entries.values())


def project_toml(inputs):
    raw=inputs.inspect("pyproject.toml")
    if raw is None:return {}
    try:return tomllib.loads(raw.decode("utf-8-sig"))
    except (UnicodeError,ValueError,RecursionError):
        raise Fault("PYPROJECT","无法解析 pyproject.toml，请核对文件语法") from None


def python_hint(inputs):
    raw=inputs.text(".python-version",512)
    if raw is not None:
        spec=raw.strip()
        m=re.fullmatch(r"(?:cpython-)?3\.(9|1[0-4])(?:\.\d+)?",spec)
        require(m,"PYTHON","不支持该 .python-version。请指定单一 CPython 3.9–3.14 版本")
        return spec.removeprefix("cpython-")
    return None


def conda_hint(inputs):
    for name in ("environment.yml","environment.yaml"):
        raw=inputs.inspect(name)
        if raw is None:continue
        # Only a plain top-level environment name is a selector. Ignore prefixes, URLs, variables.
        line=re.search(rb"(?m)^name:[ \t]*['\"]?([A-Za-z0-9_][A-Za-z0-9_.-]{0,60})['\"]?[ \t]*(?:#.*)?\r?$",raw)
        if line:return line[1].decode("ascii")
    return None


def resolve(inputs):
    candidates=catalog()
    chosen=None
    for marker in (".venv","venv","env",".conda","conda"):
        folder=inputs.root/marker
        if not inputs.presence(folder):continue
        require(local_path(folder)==folder,"PYTHON",DENY)
        if (folder/"conda-meta").is_dir():
            chosen=engine(folder,"conda")
            break
        cfg=inputs.text(marker+"/pyvenv.cfg",16384)
        if cfg is None:
            require(marker not in (".venv",".conda"),"PYTHON",NO_PYTHON)
            continue
        fields={k.strip().lower():v.strip() for k,sep,v in (s.partition("=") for s in cfg.splitlines()) if sep}
        home=fields.get("home","")
        # Never use a value from pyvenv.cfg to start a process or probe an arbitrary directory.
        found=[p for p in candidates if p.base==Path(home)]
        require(len(found)==1,"PYTHON","venv 的基础 Python 没有注册或已迁移，拒绝执行自定义解释器")
        version=fields.get("version",fields.get("version_info",""))
        base=found[0]
        require(not version or re.match(rf"3\.{base.minor}(?:\.|$)",version),"PYTHON",NO_PYTHON)
        require(local_path(folder/"Scripts"/"python.exe").is_file() and local_path(folder/"Lib/site-packages").is_dir(),
                "PYTHON","所选 venv 不完整，请核对 Scripts 和 site-packages")
        chosen=Python(base.base,folder,base.minor,"venv",
                      fields.get("include-system-site-packages","false").lower()=="true")
        break
    hint=python_hint(inputs)
    project=project_toml(inputs).get("project",{})
    require(type(project) is dict,"PYPROJECT","[project] 配置无效")
    policy=project.get("requires-python","")
    require(type(policy) is str and len(policy)<240,"PYPROJECT","requires-python 不是有效的版本约束")
    from packaging.specifiers import SpecifierSet,InvalidSpecifier
    try:spec=SpecifierSet(policy)
    except InvalidSpecifier:raise Fault("PYPROJECT","无法识别 requires-python 版本约束") from None
    def compatible(p):
        version=p.version()
        return (not hint or version==hint or version.startswith(hint+".")) and spec.contains(version)
    if not chosen:
        preferred=conda_hint(inputs)
        matches=[p for p in candidates if p.kind=="conda" and p.prefix.name.casefold()==(preferred or inputs.root.name).casefold()]
        require(len(matches)<=1 and (not preferred or matches),"CONDA","声明的 Conda 名称不存在或不唯一，请在项目下使用 .conda 或 .venv")
        if matches:chosen=matches[0]
    if not chosen:
        known=[p for p in candidates if p.kind in ("registered","default") and compatible(p)]
        require(known,"PYTHON",NO_PYTHON)
        chosen=max(known,key=lambda p:(p.kind=="default",p.minor))
    require(compatible(chosen),"PYTHON","项目版本声明与所选本地环境不匹配")
    return chosen


def requested(files,inputs,science,pytest):
    top={"pytest"} if pytest else set()
    if science:top.update(("numpy","pandas"))
    # Treat local requirements as names only, not commands, URLs or installation requests.
    project=project_toml(inputs).get("project",{})
    declared=project.get("dependencies",[]) if isinstance(project,dict) else []
    req=inputs.inspect("requirements.txt",768*1024) or b""
    lines=req.decode("utf8","ignore").splitlines()
    if isinstance(declared,list):lines.extend(declared)
    for line in lines:
        if not isinstance(line,str) or any(x in line for x in (":","@","/","\\")):continue
        m=re.match(r"^\s*([a-zA-Z0-9_][\w.-]*)(?=[\s\[;=~!<>#]|$)",line)
        if m:top.add(m[1])
    for name,text in files.items():
        if name.lower().endswith(".py"):
            top.update(IMPORT.findall(text))
            top.update(re.findall(r"""(?:import_module|__import__)\(\s*['"]([a-zA-Z_]\w*)""",text))
            for line in re.findall(r"(?m)^[ \t]*import\s+([^\n;#]{1,1000})",text):
                for expr in line.split(","):
                    match=re.match(r"\s*([a-zA-Z_]\w*)",expr)
                    if match:top.add(match[1])
    return {canon(v) for v in top if NAME.fullmatch(v) and canon(v) not in DIST_SKIPS}


def package_name(path):
    # Normalized wheel .dist-info names separate the version with the final dash.
    return canon(path.name[:-10].rsplit("-",1)[0])


def metadata(folder,filename,limit=1024*1024):
    try:return package_bytes(folder/filename,limit).decode("utf8",errors="replace")
    except FileNotFoundError:return ""


def libraries(env,inputs,files,dest,*,science=False,pytest=False):
    top=requested(files,inputs,science,pytest)
    sites=[]
    indexes={}
    roots={}
    for base in env.sites():
        try:local_path(base)
        except FileNotFoundError:continue
        sites.append(base)
        inputs.mark(base,base.lstat())
        with directory(base):
            for i,item in enumerate(base.iterdir()):
                require(i<6400,"PACKAGES","环境条目过多")
                if not simple(item.name) or linked(item.lstat()):continue
                if item.name.endswith(".dist-info") and item.is_dir():
                    indexes.setdefault(package_name(item),item)
                elif item.is_dir() or item.suffix.lower() in (".py",".pyd"):
                    key=item.name.split(".")[0] if item.name.endswith((".py",".pyd")) else item.name
                    roots.setdefault(canon(key),item)
    aliases={**ALIASES}
    for i,(key,meta) in enumerate(indexes.items()):
        if i%25==0:inputs.stop()
        try:
            for line in metadata(meta,"top_level.txt",32768).splitlines():
                if NAME.fullmatch(line):aliases.setdefault(canon(line),key)
        except (Fault,OSError):pass
    seen=set()
    packages=set()
    pending=list(top)
    def select(root):
        if root and root.parent in sites and simple(root.name):
            packages.add(root)
    while pending:
        inputs.stop()
        raw=pending.pop()
        key=aliases.get(raw,raw)
        if key in seen or key in DIST_SKIPS:continue
        seen.add(key)
        require(len(seen)<=800,"PACKAGES","依赖闭包过大")
        select(roots.get(raw))
        select(roots.get(key))
        select(roots.get(key+"-libs"))
        info=indexes.get(key)
        if not info:continue
        select(info)
        for line in metadata(info,"METADATA",4*1024*1024).splitlines():
            if not line:break
            if not line.lower().startswith("requires-dist:"):continue
            desc=line.partition(":")[2].strip()
            m=re.match(r"([A-Za-z0-9_.-]+)",desc)
            if m and not re.search(r"\bextra\s*(?:==|in)",desc):pending.append(canon(m[1]))
        # RECORD is used as an index only. Its paths are never opened directly.
        for item in metadata(info,"RECORD",6*1024*1024).splitlines():
            name=item.partition(",")[0].partition("/")[0]
            if not NAME.fullmatch(name):continue
            if name.endswith((".py",".pyd")):name=name.split(".")[0]
            key2=canon(name)
            if key2 not in DIST_SKIPS:select(roots.get(key2))
    dest.mkdir(exist_ok=True)
    copied=set()
    for p in sorted(packages):
        if p.name.casefold() in copied:continue
        copied.add(p.name.casefold())
        inputs.stop()
        target=dest/p.name
        if p.is_dir():
            def accept(q,folder):
                if p.name.endswith(".dist-info"):return q.name in {"METADATA","WHEEL","entry_points.txt","top_level.txt"}
                if folder:return q.name.lower() not in {"tests","test","benchmarks","docs","examples","_examples","testing_data"}
                return q.suffix.lower() in {".py",".pyd",".dll",".pyi",".json",".csv",".txt",".mplstyle",".dat",".xml",".npz",".npy",".yaml",".yml",".ttf",".afm",".gz",".css",".js",".html"} or p.name.lower() in ("tzdata","pytz") or q.name=="matplotlibrc"
            inputs.copy_tree(p,target,accept)
        else:
            with directory(p.parent):inputs.copy_file(local_path(p),target)
    return len(copied)


def materialize(inputs,env,stage,files,*,science=False,pytest=False):
    dest=stage/"bin"
    dest.mkdir()
    def allow(p,folder):
        if folder:return p.name.lower() not in RUNTIME_SKIPS
        return p.suffix.lower() in {".py",".pyd",".dll"}
    with directory(env.base):
        for name in ("python.exe",f"python3{env.minor}.dll","python3.dll","vcruntime140.dll","vcruntime140_1.dll"):
            src=env.base/name
            if src.is_file():inputs.copy_file(src,dest/name,trusted_executable=name=="python.exe")
        for sub in ("Lib","DLLs"):
            inputs.copy_tree(env.base/sub,dest/sub,allow)
        if (env.base/"conda-meta").is_dir() and (env.base/"Library/bin").is_dir():
            # Include conda's self-contained DLL directory, no activation hooks or EXEs.
            inputs.copy_tree(env.base/"Library/bin",dest/"Library/bin",
                             lambda p,d:not d and p.suffix.lower()==".dll")
    package_count=libraries(env,inputs,files,dest/"Lib/site-packages",science=science,pytest=pytest)
    if pytest and env.pytest()!="environment":runner.unpack(stage,env.minor,inputs.stop)
    return package_count
