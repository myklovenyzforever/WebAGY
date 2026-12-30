"""Short-lived filtered source trees. No import into projects, no .git or environment."""
from __future__ import annotations
from dataclasses import dataclass
import os
import stat
import time
from pathlib import PurePosixPath
from . import drive_paths as dp, drive_ops as ops
from .guard import Fault, MAX_BYTES, ROOT, digest, relative, require
from .store import js

LIMIT=32*1024*1024
CODE=set("py pyi js jsx mjs cjs ts tsx html css scss vue svelte json csv tsv txt md yaml yml toml xml sql rst dat inp in data cif xyz".split())
SKIP=set("out cache caches conda conda-meta logs temp tmp packages artifacts tmpfiles third_party generated".split())
MUTABLE={"python":{".py",".pyi"},"node":{".js",".mjs",".cjs",".ts",".jsx",".tsx",".css",".html"}}


def root_name(raw):
    volume,bits=dp.parts(raw)
    require(bool(bits) and (bits[0].casefold() not in {"users","用户"} or len(bits)>=3),
            "DIRECTORY","请指定代码所在的子目录，不接受盘根或用户根目录")
    return volume+":/"+"/".join(bits)


def file_name(name):
    name=relative(name)
    bits=name.split("/")
    require(all(dp._part(p) for p in bits) and dp.file_kind(bits[-1])=="text"
            and dp._extension(bits[-1]) in CODE,"SOURCE","文件不在可用源码范围内")
    return name


def confirm_root(paths,raw):
    root=root_name(raw)
    letter=root[0]
    require(paths.granted.get(letter,{}).get("mode")=="write",
            "SCOPE","仅允许在明确授权读写的开发盘内运行")
    directory=paths.resolve(root,folder=True)
    require(paths.fixture is not None or (directory!=paths.home and directory not in paths.home.parents
            and directory!=ROOT and directory not in ROOT.parents),
            "DIRECTORY","请选择具体的项目目录")
    return root,directory


@dataclass
class Tree:
    root:str
    stamp:str
    files:dict
    versions:dict
    excluded:int

    def metadata(self):
        return {"snapshot":digest(js([self.stamp,self.versions])),"files":len(self.files),
                "excluded":self.excluded,"scope":"Filtered local source and small text fixtures only."}


def capture(paths,raw,stop):
    root,directory=confirm_root(paths,raw)
    stamp=dp._identity(directory)
    files,versions,seen={},{},set()
    folders=[root]
    visited=skipped=total=0
    started=time.monotonic()
    while folders:
        folder=folders.pop()
        with paths.lock(folder,include_leaf=True):
            parent=paths.resolve(folder,folder=True)
            with os.scandir(parent) as listing:
                for item in listing:
                    if visited%64==0:
                        stop()
                        require(time.monotonic()-started<18,"SIZE","扫描时间过长，请缩小目录")
                    visited+=1
                    require(visited<=30000,"SIZE","目录项过多，请缩小目录")
                    full=folder+"/"+item.name
                    rel=full[len(root)+1:]
                    try:
                        require(len(full)<=420 and dp._part(item.name),"PROTECTED","受保护路径")
                        paths.policy(parent/item.name)
                        st=item.stat(follow_symlinks=False)
                        if stat.S_ISDIR(st.st_mode):
                            require(dp._allowed_stat(st,True) and item.name.casefold() not in SKIP,
                                    "PROTECTED","已跳过该目录")
                            folders.append(full)
                            continue
                        file_name(rel)
                        require(st.st_size<=MAX_BYTES,"SIZE","文件过大")
                        data=paths.load(full)
                        text,encoding,_=dp.decode(data)
                        require(encoding=="utf-8" and len(data)<=MAX_BYTES,"ENCODING","源码需要 UTF-8")
                    except (Fault,OSError,UnicodeError):
                        skipped+=1
                        continue
                    require(rel.casefold() not in seen,"DUPLICATE","项目有大小写重名")
                    total+=len(data)
                    require(total<=LIMIT and len(files)<4000,"SIZE","请选择不超过 4000 个文件、32 MiB 的代码子目录")
                    seen.add(rel.casefold())
                    files[rel]=text
                    versions[rel]=dp.checksum(data)
    stop()
    require(files,"EMPTY","未找到可用于开发的 UTF-8 源码。请核对目录和文件类型")
    require(dp._identity(paths.resolve(root,folder=True))==stamp,"CHANGED","开发目录发生变化")
    return Tree(root,stamp,dict(sorted(files.items())),versions,skipped)


def search(tree,query,offset):
    require(isinstance(query,str) and 1<=len(query)<=150 and "\n" not in query
            and type(offset) is int and 0<=offset<=200000,"QUERY","请使用简短的单行文本和有效偏移")
    dp.protect_text(query)
    needle=query.casefold()
    matches=[]
    found=0
    budget=9600
    for name,text in tree.files.items():
        if needle not in text.casefold():continue
        for index,line in enumerate(text.splitlines(),1):
            at=line.casefold().find(needle)
            if at<0:continue
            if found>=offset:
                part=line[max(0,at-80):at+210]
                budget-=len(name)+len(part)+60
                if budget<0 or len(matches)>=50:
                    return {"matches":matches,"next_offset":found}
                matches.append({"path":name,"line":index,"excerpt":part})
            found+=1
    return {"matches":matches,"next_offset":None}


def plan(paths,tree,kind,edits):
    from .loop import is_test
    require(kind in MUTABLE and type(edits) is list and 1<=len(edits)<=12,
            "EDITS","一次接受 1–12 个源码文件的字面替换或新建")
    changes=[]
    updated=tree.files.copy()
    seen=set()
    for edit in edits:
        require(type(edit) is dict and set(edit)=={"path","version","old","new"}
                and all(type(v) is str for v in edit.values()),"EDITS","变更字段不完整")
        name=file_name(edit["path"])
        require(PurePosixPath(name).suffix.lower() in MUTABLE[kind] and name.casefold() not in seen,
                "SOURCE","同一文件只允许一处替换，需要对应语言的源码路径")
        seen.add(name.casefold())
        full=tree.root+"/"+name
        dp.parts(full)
        with paths.lock(full):
            if edit["version"]=="" and edit["old"]=="":
                change=ops.plan(paths,"create_file",dict(path=full,text=edit["new"]))[0]
            else:
                require(name in tree.versions and tree.versions[name]==edit["version"],
                        "CHANGED","需要与当前文件匹配的版本和准确大小写")
                require(not is_test(name),"TEST_LOCKED","测试写回流程只允许新增测试，不替换已有测试")
                change=ops.plan(paths,"edit_text",dict(path=full,version=edit["version"],
                                old=edit["old"],new=edit["new"]))[0]
        require(len(change.after)<=MAX_BYTES,"SIZE","修改后源码超过单文件上限")
        updated[name]=dp.decode(change.after)[0]
        changes.append(change)
    require(len(updated)<=4000 and sum(len(v.encode()) for v in updated.values())<=LIMIT,
            "SIZE","待测代码超过隔离上限")
    return changes,updated
