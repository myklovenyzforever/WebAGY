"""On-demand Windows file access. No project import, shell or network paths."""
from __future__ import annotations

import ctypes
import hashlib
import os
import re
import stat
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .guard import (BAD_NAME, DENIED, EXTENSIONS, ROOT, SECRET, SPECIAL, Fault,
                    linked, part_ok, read_regular, require, safe_text)

TEXT = (EXTENSIONS | set("text ipynb yaml mdx ndjson jsonl txt rst tsv ltx inp inc mol2 sdf xsf pdbqt poscar xyz vasp lmp lammpstrj log output data out xvg top gro mdanalysis m cfg props properties bib bibtex ris biblatex fasta".split())) - set("ps1 cmd bat sh gradle cmake".split())
MEDIA = set("pdf docx pptx xlsx odt ods odp jpg jpeg png bmp gif webp tif tiff heic wav mp3 flac mp4 mov avi mkv webm npy npz h5 hdf5 traj xtc trr dcd mat opju".split())
SPECIAL_NAMES = (SPECIAL-{"makefile","cmakelists.txt","dockerfile"})|{"poscar","contcar","incar","kpoints","potcar"}
MAX_FILE=32*1024*1024
MAX_CONTENT=16*1024*1024
MAX_EDIT=196608
MAX_TEXT_RESULT=12000
# Never address system components, login stores, software hooks, recovery data or the agent itself.
FOLDERS=DENIED|set("windows windows.old programdata appdata boot efi recovery perfLogs applicationdata msocache drivers intel windowsapps winsxs config.msi bootmgr system32 syswow64 recycle recycler startup autorun hooks libexec bin site-packages pythonlibs ssh gcloud keyrings cloudflared windowsapps keychains crypto dpapi systemprofile protect systemprofiles microsoftedge googlechrome signal thunderbird thunderbirdprofiles appdata.roaming browserdata user-data chrome edge firefox mozilla chromium brave opera wallet wallets webagy vault passwordstore credentialstore powershell windowspowershell".casefold().split())|{
    "program files","program files (x86)","program files (arm)","system volume information",
    "documents and settings","application data","local settings","application support",
    "user data","start menu","windows powershell","default user","credential manager",
    "microsoft shared","common files","browser profile","google chrome","windows defender",
    "windows nt","windows kits","windows security","startup folder","microsoft edge","mozilla firefox","google drive for desktop",
    "windows mail","windows terminal","credential provider","profile data","google updater","local low","localappdataLow".casefold(),
    "internet explorer","启动","开始菜单","凭据","密钥","私钥","密码","浏览器数据","证书",
}
BLOCK_FILE=set("ntuser.dat desktop.ini autorun.inf pagefile.sys swapfile.sys hiberfil.sys boot.ini hosts known_hosts authorized_keys auth config credentials netrc credentials.json history webdata webauthn manifest.json user.js prefs.js extension.js sitecustomize.py usercustomize.py setup.py conftest.py manage.py local.webagy.companion.json user.config code.exe.config user.settings.json profiles.ini hosts.yml gh-config.yml pip.ini pip.conf gitconfig kubeconfig user.reg appsettings.json build.rs autoexec.bat profile.ps1 settings.json launch.json tasks.json extensions.json mcp.json global.json package.json tsconfig.json composer.json pyproject.toml environment.yml pom.xml config.toml config.json config.yaml config.yml local.state config.ini agents.md claude.md gemini.md".split())|{"login data","web data","local state","secure preferences"}
NAMES=re.compile(r"(?i)(?:pass(?:word|wd)|secret|credential|cookie|id_(?:rsa|ed25519|dsa|ecdsa)|access[_-]?key|api[_-]?key|private[_-]?key|client[_-]?id|oauth|(?:^|[-._ ])(?:login|session|auth|bearer|token|keys?|otp|seed|wallet|vault|keystore|cert(?:ificate)?s?)(?:$|[-._ ])|密[钥碼码]|私钥|口令|令牌|助记词|凭证|凭据|登录信息|账号密码|验证码|证书)")
MORE_SECRETS=re.compile(r"(?i)(?:-----BEGIN [^\r\n]{0,50}PRIVATE KEY|\b(?:Authorization|Proxy-Authorization|Cookie|Set-Cookie)\s*:|\b(?:passwd|pwd|access[ _-]?key|client[ _-]?(?:id|secret)|auth[ _-]?token|session[ _-]?(?:id|token)|passphrase|login[ _-]?token|key[ _-]?secret|密码|口令|密钥|助记词)[\s\"']{0,6}[:=：,]|\b(?:ya29\.|1//0|xox[baprs]-|gh[opusr]_|github_pat_|sk-[a-z0-9]+-)[a-z0-9_.-]{8,}|\b(?:ssh-rsa|ssh-ed25519)\s+[a-z0-9+/]{24})")
ATTR_UNSAFE=0x2|0x4|0x400|0x1000|0x4000|0x40000|0x400000
DIRECTORY="@folder"
BOM=b"\xef\xbb\xbf"


def must(value,code="PROTECTED",message="此位置受保护、类型不支持或无权访问"):
    require(value,code,message)


def public_error(exc):
    if isinstance(exc,Fault):
        return exc
    if isinstance(exc,FileNotFoundError):
        return Fault("NOT_FOUND","没有找到目标，请重新列出所在目录")
    if isinstance(exc,FileExistsError):
        return Fault("EXISTS","目的地已存在，不会覆盖")
    return Fault("UNAVAILABLE","文件不可用、已被占用，或 Windows 拒绝了本次操作")


def _part(name):
    return (part_ok(name) and name.casefold() not in FOLDERS|BLOCK_FILE and not name.startswith("$")
            and not BAD_NAME.search(name) and not NAMES.search(name) and not SECRET.search(name)
            and not re.search(r"~[0-9]|[\x7f-\x9f\u200b-\u200f\ufeff]",name)
            and name.casefold() not in {"conin$","conout$","clock$"})


def _extension(name):
    return name.casefold().rsplit(".",1)[-1] if "." in name else ""


def file_kind(name):
    name=name.casefold()
    ext=_extension(name)
    if not _part(name) or name.endswith((".config.js",".config.ts",".config.mjs",".config.cjs")):
        return ""
    if name in SPECIAL_NAMES or ext in TEXT:
        return "text"
    return "binary" if ext in MEDIA else ""


def parts(raw):
    must(type(raw) is str and 3<=len(raw)<=420,"PATH","请使用盘符开头的完整本机路径")
    raw=raw.replace("\\","/")
    must(re.fullmatch(r"[A-Za-z]:/.*",raw) and ":" not in raw[2:] and "//" not in raw,
         "PATH","仅可使用本地盘符路径，不允许相对、网络、设备或数据流路径")
    names=raw[3:].removesuffix("/").split("/") if len(raw)>3 else []
    must(all(_part(n) for n in names))
    return raw[0].upper(),names


def _identity(p):
    s=p.lstat()
    must(not linked(s) and stat.S_ISDIR(s.st_mode))
    return f"{s.st_dev:x}-{s.st_ino:x}"


def _local(drive):
    root=drive+":\\"
    k=ctypes.windll.kernel32
    kind=k.GetDriveTypeW(root)
    buf=ctypes.create_unicode_buffer(2048)
    must(kind in (2,3) and k.QueryDosDeviceW(drive+":",buf,len(buf)) and
         re.fullmatch(r"\\Device\\HarddiskVolume\d+",buf.value,re.I),
         "VOLUME","仅允许直连的本机数据卷，映射盘、虚拟盘符和网络盘不在授权内")
    return root,kind


def _volume_identity(root):
    # A reused letter must not restore access even when a USB filesystem
    # reports zero or a duplicate serial number for its root directory.
    buf=ctypes.create_unicode_buffer(80)
    must(ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(root,buf,len(buf))
         and re.fullmatch(r"\\\\\?\\Volume\{[0-9a-fA-F-]{36}\}\\",buf.value,re.I),
         "VOLUME","无法核对本机卷的唯一标识")
    return buf.value.casefold()+_identity(Path(root))


def volumes():
    """Return only letters and mount identities. Never walk a drive during approval."""
    mask=ctypes.windll.kernel32.GetLogicalDrives()
    roots={}
    for i in range(26):
        if not (mask>>i)&1:continue
        drive=chr(65+i)
        try:
            root,kind=_local(drive)
            roots[drive]=dict(stamp=_volume_identity(root),kind="removable" if kind==2 else "fixed")
        except (OSError,Fault):pass
    return roots


def known_desktop():
    """The current user's DesktopDirectory can live outside their profile."""
    value=ctypes.create_unicode_buffer(32768)
    # CSIDL_DESKTOPDIRECTORY, no CSIDL_FLAG_CREATE. No registry traversal or profile enumeration.
    must(ctypes.windll.shell32.SHGetFolderPathW(None,0x10,None,0,value)==0 and value.value,
         "DESKTOP","Windows 未返回当前用户的桌面目录")
    return Path(value.value)


def protect_text(text):
    safe_text(text,MAX_FILE)
    must(not MORE_SECRETS.search(text),"SENSITIVE","文本可能包含凭据，已阻止操作")
    return text


def decode(data):
    must(len(data)<=MAX_CONTENT,"SIZE","文本内容上限为 16 MiB，未截取未经检查的片段")
    if data.startswith(BOM): choices=[("utf-8",BOM)]
    elif data.startswith(b"\xff\xfe"): choices=[("utf-16-le",b"\xff\xfe")]
    elif data.startswith(b"\xfe\xff"): choices=[("utf-16-be",b"\xfe\xff")]
    else: choices=[("utf-8",b""),("gb18030",b"")]
    for codec,bom in choices:
        try:
            value=data[len(bom):].decode(codec)
            if bom+value.encode(codec)==data:
                return protect_text(value),codec,bom
        except UnicodeError:pass
    raise Fault("ENCODING","无法安全识别文本编码")


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def _allowed_stat(s,folder):
    return (not linked(s) and not (getattr(s,"st_file_attributes",0)&ATTR_UNSAFE)
            and (stat.S_ISDIR(s.st_mode) if folder else stat.S_ISREG(s.st_mode) and s.st_nlink==1))


class Paths:
    """The only translator from a drive letter to a local path. Fixtures are never supplied by MCP."""
    def __init__(self,granted,fixture=None):
        self.granted=granted
        self.fixture=fixture
        if fixture is not None:
            must(fixture.is_absolute() and ROOT/"out" in fixture.resolve(strict=True).parents)
        self.home=Path.home().resolve()
        self.protected=[ROOT.resolve(),Path(sys.prefix).resolve(),Path(sys.base_prefix).resolve()]
        for k in ("SystemRoot","ProgramFiles","ProgramFiles(x86)","ProgramData","LOCALAPPDATA","APPDATA"):
            if os.environ.get(k):self.protected.append(Path(os.environ[k]).resolve())

    def root(self,drive):
        meta=self.granted.get(drive)
        must(meta and re.fullmatch(r"[A-Z]",drive),"VOLUME","此盘没有本机授权")
        if self.fixture is not None:
            base=self.fixture/drive
            stamp=_identity(base)
        else:
            root,kind=_local(drive)
            must(meta["kind"]==("removable" if kind==2 else "fixed"),"VOLUME","磁盘类型改变")
            base,stamp=Path(root),_volume_identity(root)
        must(stamp==meta["stamp"] and base.resolve(strict=True)==base,
             "VOLUME","卷已改变，需重新确认授权")
        return base

    def desktop(self):
        # A test store can only resolve its own artificial, redirected desktop.
        raw="S:/Redirected/Desktop" if self.fixture is not None else known_desktop().as_posix()
        drive,bits=parts(raw)
        must(bits,"DESKTOP","桌面不能指向卷根目录")
        self.resolve(raw,folder=True)
        return raw,drive

    def expand(self,name):
        must(type(name) is str,"PATH","请输入文件路径")
        text=name.replace("\\","/")
        if text.split("/",1)[0].casefold()!="@desktop":
            return name
        base,_=self.desktop()
        tail=text[len("@desktop"):]
        # Resolve exactly once, before planning, locking or journalling. A future
        # folder redirection cannot move an undo operation to a different file.
        value=base+tail
        parts(value)
        return value

    def policy(self,p):
        if self.fixture is not None:
            must(self.fixture in p.parents)
            return
        must(not any(p==q or q in p.parents for q in self.protected))
        if len(p.parts)>2 and p.parts[1].casefold()=="users":
            must(p==self.home or self.home in p.parents or p.parts[2].casefold()=="public")

    def resolve(self,raw,*,folder=False,create=False):
        drive,names=parts(raw)
        p=self.root(drive)
        must(names or folder and not create,"PATH","不能操作卷根本身")
        for i,n in enumerate(names):
            last=i==len(names)-1
            p=p/n
            self.policy(p)
            if last and not folder:must(file_kind(n))
            if last and create:
                must(not os.path.lexists(p),"EXISTS","目的地已存在，不会覆盖")
                break
            s=p.lstat()
            must(_allowed_stat(s,not last or folder))
            must(p.resolve(strict=True)==p)
        return p

    @contextmanager
    def lock(self,*names,include_leaf=False):
        import win32file as wf, win32con as wc, pywintypes
        parents=set()
        for name in names:
            drive,bits=parts(name)
            must(bits or include_leaf,"PATH","卷根本身不可修改")
            p=self.root(drive)
            for bit in (bits if include_leaf else bits[:-1]):
                p=p/bit
                parents.add(p)
        with ExitStack() as stack:
            for p in sorted(parents,key=lambda p:(len(p.parts),str(p).lower())):
                self.policy(p)
                try:
                    h=wf.CreateFile(str(p),0,wc.FILE_SHARE_READ|wc.FILE_SHARE_WRITE,None,wc.OPEN_EXISTING,
                                    wc.FILE_FLAG_BACKUP_SEMANTICS|0x00200000,None)
                except pywintypes.error:
                    raise Fault("UNAVAILABLE","目录不可用、已被锁定或无法访问") from None
                stack.callback(h.Close)
                must(_allowed_stat(p.lstat(),True) and p.resolve(strict=True)==p)
            yield

    def load(self,raw):
        p=self.resolve(raw)
        content=read_regular(p,MAX_FILE)
        must(not content.startswith((b"MZ",b"\x7fELF")),"TYPE","禁止可执行内容")
        if file_kind(p.name)=="text":decode(content)
        else:
            must(not SECRET.search(content.decode("latin1")),"SENSITIVE","文件疑似含有凭据")
        return content

    def listing(self,raw,offset=0,query="",recursive=False):
        must(type(offset) is int and 0<=offset<=250000 and type(query) is str and len(query)<=100
             and (not recursive or len(query.strip())>=2),"QUERY","递归搜索至少需要两个字符")
        drive,names=parts(raw)
        path=drive+":/"+"/".join(names)
        self.resolve(path,folder=True)
        tally=0
        count=0
        results=[]
        directories=[path]
        while directories:
            root=directories.pop()
            try:
                with ExitStack() as stack:
                    stack.enter_context(self.lock(root,include_leaf=True))
                    p=self.resolve(root,folder=True)
                    listing=stack.enter_context(os.scandir(p))
                    for item in listing:
                        count+=1
                        if count>80000:
                            return dict(entries=results,next_offset=None,partial=True,reason="请缩小到子目录继续搜索")
                        if not _part(item.name):continue
                        suffix=root.rstrip("/")+"/"+item.name
                        if len(suffix)>420:continue
                        try:
                            self.policy(p/item.name)
                            s=item.stat(follow_symlinks=False)
                            folder=stat.S_ISDIR(s.st_mode)
                            # Windows DirEntry may not populate st_nlink. Verify the path itself
                            # for every matching regular file instead of accepting unknown links.
                            if not folder:
                                if query.casefold() not in item.name.casefold() or not file_kind(item.name):continue
                                s=(p/item.name).lstat()
                            if not _allowed_stat(s,folder) or not (folder or file_kind(item.name)):continue
                        except (OSError,Fault):continue
                        if folder and recursive:directories.append(suffix)
                        if query.casefold() not in item.name.casefold():continue
                        if tally>=offset:
                            if len(results)>=60 or sum(len(r["path"]) for r in results)>8000:
                                return dict(entries=results,next_offset=tally,partial=False)
                            results.append(dict(path=suffix,kind="folder" if folder else file_kind(item.name),
                                bytes=None if folder else s.st_size,modified_ms=s.st_mtime_ns//1000000))
                        tally+=1
            except (OSError,Fault):
                if root==path:raise
        return dict(entries=results,next_offset=None,partial=False)
