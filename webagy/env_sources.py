"""Safe materialization of local dependency trees. Never import third-party modules here."""
from __future__ import annotations
from contextlib import contextmanager,ExitStack
from pathlib import Path
import hashlib
import os
import re
import stat
import time
from .guard import Fault, local_path, linked, read_regular, require, BAD_NAME
from . import drive_paths as dp

MAX_FILES=48000
MAX_SIZE=900*1024**2
MAX_LIBRARY=128*1024**2
BLOCK_DIRS={".git",".hg",".svn",".ssh",".aws",".gcloud","__pycache__",".npm",".venv",".env",
            "node_modules/.cache","wallet","profiles","credentials","_credentials"}
BLOCK_LEAVES={"id_rsa","id_ed25519","credentials.json","auth.json","secret.json","secrets.json",
              "config.local.json","tokens.json","cookies.json","direct_url.json","pip.ini","pip.conf",
              "npmrc","_netrc","known_hosts","sitecustomize.py","usercustomize.py","local state"}
BAD_SUFFIX={".pem",".der",".crt",".key",".ppk",".pfx",".p12",".kdbx",".sqlite",".db",".pth",".lnk",
            ".bat",".vbs",".ps1",".sh",".reg",".url",".cmd",".com",".exe"}
DENY="依赖目录存在链接、非常规文件或不安全的路径，请使用本机真实目录和离线安装的依赖"
CHANGED="开发环境、构建配置或依赖在执行期间改变，请重新测试"


@contextmanager
def directory(p,*,nested=False):
    """Pin the ancestor chain once, then lock just new directories during descent."""
    with ExitStack() as stack:
        if not nested:
            require(p==local_path(p),"DEPENDENCY_PATH",DENY)
            for parent in reversed(p.parents):
                if parent.parent!=parent:stack.enter_context(_pin(parent))
        stack.enter_context(_pin(p))
        yield


@contextmanager
def _pin(p):
    """Pin a directory against a concurrent rename. Never traverse a junction."""
    import win32file as wf,win32con as wc
    try:
        h=wf.CreateFile(str(p),0,wc.FILE_SHARE_READ|wc.FILE_SHARE_WRITE,None,wc.OPEN_EXISTING,
                        wc.FILE_FLAG_BACKUP_SEMANTICS|0x00200000,None)
    except Exception:
        raise Fault("DEPENDENCY_PATH",DENY) from None
    try:
        st=p.lstat()
        require(not linked(st) and stat.S_ISDIR(st.st_mode) and not st.st_file_attributes&(dp.ATTR_UNSAFE&~2),
                "DEPENDENCY_PATH",DENY)
        yield
    finally:h.Close()


def simple(s):
    return (s and not s.startswith((".","~","$")) and s[-1] not in " ." and
        (not BAD_NAME.search(s) or s.lower().endswith((".py",".js",".mjs",".cjs",".ts",".pyd",".dll")))
        and s.casefold() not in BLOCK_LEAVES|BLOCK_DIRS and not re.search(
             r'[\x00-\x1f:<>/\\|?"*\x7f\u202a-\u202e\u2066-\u2069]',s))


def identity(st):
    # On this Windows host lstat() can report a different allocation size for
    # a pinned directory. It is not the length of any selected dependency.
    # Revalidate the directory's identity/type, membership time and attributes,
    # and continue checking exact sizes for every regular file and open handle.
    size=None if stat.S_ISDIR(st.st_mode) else st.st_size
    return (st.st_dev,st.st_ino,st.st_mtime_ns,size,st.st_nlink,st.st_file_attributes)


def valid_links(p,st):
    """uv and conda commonly deduplicate libraries. Exclude links to arbitrary user files."""
    if st.st_nlink==1:return True
    if not 1<st.st_nlink<=96:return False
    import win32file
    try:
        names=list(win32file.FindFileNames(str(p)))
        if len(names)!=st.st_nlink:return False
        for name in names:
            other=Path(p.anchor+str(name).lstrip("\\"))
            if other==p:continue
            parts=[k.casefold() for k in other.parts]
            if other.name.casefold()!=p.name.casefold():return False
            joined="/".join(parts)
            # The stdlib has modules named token.py and secrets.py. Conda
            # hardlinks them to its Python cache. Keep the exception that narrow.
            if BAD_NAME.search(other.name):
                if not (p.parent.name.casefold()=="lib" and other.parent.name.casefold()=="lib"
                        and p.name.casefold() in {"token.py","secrets.py"}
                        and re.search(r"/(?:pkgs/python-3\.[^/]+|envs/[^/]+)/lib/",joined)):
                    return False
            if not ("/lib/site-packages/" in joined or "/uv/cache/archive-" in joined or
                    re.search(r"/(?:anaconda3|miniconda3|miniforge3|mambaforge|\.conda|conda)/(?:pkgs/|envs/[^/]+/(?:lib/|dlls/|library/bin/|python[\d.]*\.(?:dll|exe)$))",joined)):
                return False
        return True
    except (OSError,ValueError,win32file.error):return False


def package_bytes(p,limit=1024*1024):
    """Small, fixed metadata files only. Never evaluate setup, activation or entry-point code."""
    p=local_path(p)
    with directory(p.parent):
        return _metadata_bytes(p,limit)


def _metadata_bytes(p,limit):
    before=p.lstat()
    require(not linked(before) and stat.S_ISREG(before.st_mode) and before.st_size<=limit
            and valid_links(p,before),"DEPENDENCY_PATH",DENY)
    with p.open("rb") as f:
        require(identity(os.fstat(f.fileno()))==identity(before),"CHANGED",CHANGED)
        data=f.read(limit+1)
        require(len(data)==before.st_size and identity(os.fstat(f.fileno()))==identity(before),"CHANGED",CHANGED)
    return data


class Inputs:
    """Only fixed project config paths, never arbitrary hidden paths from MCP arguments."""
    def __init__(self,root,stop):
        self.root=local_path(root)
        self.stop=stop
        self.files={}
        self.changes={}
        self.packages={}
        self.observed={}
        self.count=self.size=self.skipped=0
        self.started=time.monotonic()

    def mark(self,p,st):
        old=self.packages.setdefault(p,identity(st))
        require(old==identity(st),"CHANGED",CHANGED)

    def presence(self,p):
        """An absent venv or modules directory becoming present also changes the environment."""
        try:
            st=local_path(p).lstat()
            stamp=(st.st_dev,st.st_ino)
        except FileNotFoundError:stamp=None
        require(self.observed.setdefault(p,stamp)==stamp,"CHANGED",CHANGED)
        return stamp is not None

    def inspect(self,relative,limit=512*1024):
        p=self.root/relative
        require(not Path(relative).is_absolute() and ".." not in Path(relative).parts
                and p.is_relative_to(self.root),"CONFIG",DENY)
        if p not in self.files:
            try:
                with directory(p.parent):
                    data=read_regular(p,limit)
                    require(not p.lstat().st_file_attributes&(dp.ATTR_UNSAFE&~2),"CONFIG",DENY)
            except FileNotFoundError:data=None
            self.files[p]=data
            self.changes[p]=hashlib.sha256(data).digest() if data is not None else None
        return self.files[p]

    def text(self,name,limit=512*1024):
        data=self.inspect(name,limit)
        if data is None:return None
        try:return dp.protect_text(data.decode("utf-8-sig"))
        except UnicodeError:raise Fault("CONFIG","项目配置必须使用 UTF-8") from None

    def verify(self):
        """Recheck the selected configuration, dependency files and tree immediately before publication."""
        for p in self.observed:self.presence(p)
        for p,stamp in self.changes.items():
            self.stop()
            try:
                with directory(p.parent):
                    new=hashlib.sha256(read_regular(p,2*1024**2)).digest()
            except FileNotFoundError:new=None
            require(new==stamp,"CHANGED",CHANGED)
        for i,(p,saved) in enumerate(self.packages.items()):
            if i%100==0:self.stop()
            try:require(identity(p.lstat())==saved,"CHANGED",CHANGED)
            except OSError:raise Fault("CHANGED",CHANGED) from None

    def copy_file(self,src,dst,*,trusted_executable=False):
        import shutil
        is_new=src not in self.packages
        self.count+=int(is_new)
        if self.count%64==0:
            self.stop()
            require(time.monotonic()-self.started<480,"TIMEOUT","环境准备和测试超过总时限")
        st=src.lstat()
        require(stat.S_ISREG(st.st_mode) and not linked(st) and not st.st_file_attributes&dp.ATTR_UNSAFE
                and valid_links(src,st) and (trusted_executable or src.suffix.lower() not in BAD_SUFFIX),
                "DEPENDENCY_PATH",DENY)
        if is_new:self.size+=st.st_size
        require(st.st_size<=MAX_LIBRARY and self.count<=MAX_FILES and self.size<=MAX_SIZE,
                "DEPENDENCY_SIZE","所选环境超过 48,000 份依赖、900 MiB 或单个库 128 MiB，请缩小依赖环境")
        self.mark(src,st)
        with src.open("rb") as a:
            require(identity(os.fstat(a.fileno()))==identity(st),"CHANGED",CHANGED)
            with dst.open("xb") as b:
                shutil.copyfileobj(a,b,1024*1024)
                require(b.tell()==st.st_size,"CHANGED",CHANGED)
            require(identity(os.fstat(a.fileno()))==identity(st),"CHANGED",CHANGED)

    def copy_tree(self,base,dest,accept,*,locked=False,strict=False):
        self.stop()
        with directory(base,nested=locked):
            self.mark(base,base.lstat())
            dest.mkdir(exist_ok=True,parents=True)
            with os.scandir(base) as entries:
                for index,item in enumerate(entries):
                    if index%64==0:self.stop()
                    require(index<MAX_FILES and self.skipped<180000,"DEPENDENCY_SIZE","环境目录项过多")
                    name=item.name
                    if not simple(name):
                        self.skipped+=1
                        continue
                    st=item.stat(follow_symlinks=False)
                    if linked(st) or st.st_file_attributes&dp.ATTR_UNSAFE:
                        require(not strict,"DEPENDENCY_PATH",DENY)
                        self.skipped+=1
                        continue
                    p=base/name
                    folder=stat.S_ISDIR(st.st_mode)
                    if not accept(p,folder) or (not folder and p.suffix.lower() in BAD_SUFFIX):
                        self.skipped+=1
                        continue
                    if folder:
                        self.copy_tree(p,dest/name,accept,locked=True,strict=strict)
                    else:self.copy_file(p,dest/name)

    def counts(self):
        return {"copied_files":self.count,"copied_bytes":self.size,"excluded_entries":self.skipped}
