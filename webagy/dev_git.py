"""Git for Windows on an ephemeral repo. The installed git never opens the user's working tree."""
from __future__ import annotations
import contextlib
import os
import re
import time
from pathlib import Path
from . import drive_paths as dp, local_tests as rt
from .dev_runtime import stage_for,stage_git,write_tree
from .dev_snapshot import confirm_root,file_name
from .guard import Fault,linked,require,read_regular

GIT_ARGS=["--no-pager","--no-optional-locks","--literal-pathspecs","--no-replace-objects",
          "--git-dir=.git","--work-tree=.","-c","core.hooksPath=NUL","-c","core.fsmonitor=false",
          "-c","core.quotePath=false","-c","core.autocrlf=true","-c","submodule.recurse=false"]
OID=re.compile(r"[a-f0-9]{40}")
MISSING="仅支持含有普通 .git 目录和本地对象的 Git 工作树"


@contextlib.contextmanager
def directory(p):
    import win32file as wf,win32con as wc
    # .git may be hidden. No other attribute exception, no gitdir files or junctions.
    h=wf.CreateFile(str(p),0,wc.FILE_SHARE_READ|wc.FILE_SHARE_WRITE,None,wc.OPEN_EXISTING,
                    wc.FILE_FLAG_BACKUP_SEMANTICS|0x00200000,None)
    try:
        st=p.lstat()
        require(not linked(st) and p.is_dir() and p.resolve(strict=True)==p
                and not st.st_file_attributes&(dp.ATTR_UNSAFE&~2),"GIT",MISSING)
        yield p
    finally:h.Close()


def read_meta(p,limit):
    require(dp._allowed_stat(p.lstat(),False),"GIT",MISSING)
    return read_regular(p,limit)


def head(src):
    data=read_meta(src/"HEAD",512).decode("ascii").strip()
    if OID.fullmatch(data):return data
    branch=data.removeprefix("ref: refs/heads/")
    require(data.startswith("ref: refs/heads/") and
            all(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,99}",n) and dp._part(n)
                for n in branch.split("/")),"GIT","仅支持标准 Git 分支或固定 HEAD")
    try:
        with contextlib.ExitStack() as stack:
            p=src
            for n in ("refs","heads",*branch.split("/")[:-1]):
                p=stack.enter_context(directory(p/n))
            commit=read_meta(p/branch.split("/")[-1],128).decode("ascii").strip()
    except FileNotFoundError:
        commit=None
    if commit is None and (src/"packed-refs").exists():
        for line in read_meta(src/"packed-refs",4*1024*1024).splitlines():
            value,_,ref=line.partition(b" ")
            if ref==("refs/heads/"+branch).encode():
                commit=value.decode("ascii")
                break
    require(commit is None or OID.fullmatch(commit),"GIT","无效的本地 Git 提交")
    return commit


def metadata(src,dest,stop):
    # No config, hooks, alternates, worktree redirects, credentials or user Git environment.
    start=time.monotonic()
    commit=head(src)
    (dest/"refs"/"heads").mkdir(parents=True)
    (dest/"HEAD").write_text((commit or "ref: refs/heads/unborn")+"\n",encoding="ascii",newline="\n")
    if (src/"index").exists():
        index=read_meta(src/"index",8*1024*1024)
        require(index.startswith(b"DIRC"),"GIT","只支持普通 Git 索引")
        (dest/"index").write_bytes(index)
    target=dest/"objects"
    target.mkdir()
    total=count=0
    with directory(src/"objects") as objects:
        for sub in objects.iterdir():
            if not re.fullmatch("pack|[0-9a-f]{2}",sub.name):continue
            pattern=r"pack-[0-9a-f]{40}\.(?:idx|pack)" if sub.name=="pack" else "[0-9a-f]{38}"
            with directory(sub):
                folder=target/sub.name
                folder.mkdir()
                for obj in sub.iterdir():
                    if not re.fullmatch(pattern,obj.name):continue
                    if count%64==0:stop()
                    count+=1
                    require(count<=16000 and time.monotonic()-start<20,
                            "GIT_SIZE","Git 对象过多，请先使用源码搜索或单测")
                    data=read_meta(obj,min(160*1024*1024-total,96*1024*1024))
                    total+=len(data)
                    (folder/obj.name).write_bytes(data)
    require(head(src)==commit,"CHANGED","Git 版本已变化")
    return commit


def current_file(paths,root,tree,name):
    try:
        file_name(name)
        if name in tree.files:return True
        # Only a verified missing regular file is a deletion. No false
        # deletions for files excluded from the temporary source tree.
        paths.resolve(root+"/"+name,create=True)
        return True
    except (OSError,Fault):
        return False


def inspect(store,paths,tree,stop,*,name=None,offset=0):
    require(type(offset) is int and 0<=offset<=512*1024,"OFFSET","无效 Git 分页位置")
    if name is not None:
        require(file_name(name) in tree.files,"GIT_FILE","差异审查需要当前存在的可读取源码相对路径")
    with stage_for(store) as stage:
        exe=stage_git(stage)
        with paths.lock(tree.root,include_leaf=True):
            root,d=confirm_root(paths,tree.root)
            require(dp._identity(d)==tree.stamp,"CHANGED","Git 目录已变化")
            try:
                with directory(d/".git") as src:
                    commit=metadata(src,stage/"project"/".git",stop)
            except Fault:raise
            except Exception:raise Fault("GIT",MISSING) from None
        write_tree(stage,tree.files if name is None else {name:tree.files[name]},stop)
        def run(*args):
            stop()
            code,out=rt.execute(stage,exe,[*GIT_ARGS,*args],12,stop,restricted=True)
            require(code==0 and "\ufffd" not in out,"GIT","Git 无法读取该本地版本或索引，未使用宿主环境重试")
            return out
        result={"head":commit,"basis":"Filtered source tree; no hooks, local settings, remotes or submodules. CRLF normalized."}
        if name is None:
            text=run("status","--porcelain=v1","-z","--no-renames","--untracked-files=all","--ignore-submodules=all")
            items=[]
            for line in text.split("\0"):
                if not line:continue
                require(re.match(r"^[ MADRCUT?!]{2} ",line),"GIT","Git 状态输出不完整")
                path=line[3:]
                if current_file(paths,root,tree,path):
                    items.append({"xy":line[:2],"path":path})
            take=24
            return {**result,"changes":items[offset:offset+take],"count":len(items),
                    "next_offset":offset+take if len(items)>offset+take else None}
        require(commit,"GIT","该仓库还没有 HEAD")
        # Inspect the full old file for secrets, including lines outside diff hunks.
        tracked=run("ls-tree","-z","HEAD","--",name)
        require(re.fullmatch(r"100(?:644|755) blob [0-9a-f]{40}\t"+re.escape(name)+"\0",tracked),
                "GIT_FILE","仅比较 HEAD 中存在的普通源码文件")
        original=run("cat-file","blob","HEAD:"+name)
        dp.protect_text(original)
        diff=run("diff","--no-ext-diff","--no-textconv","--no-renames","--no-color","--ignore-cr-at-eol",
                 "--ignore-submodules=all","HEAD","--",name)
        dp.protect_text(diff)
        require(offset<=len(diff),"OFFSET","超出差异范围")
        end=offset+10000
        return {**result,"path":name,"version":tree.versions[name],"diff":diff[offset:end],
                "next_offset":end if end<len(diff) else None}
