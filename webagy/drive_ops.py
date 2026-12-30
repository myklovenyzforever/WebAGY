"""Reversible per-file operations. No wildcard changes, process execution or OS permission edits."""
from __future__ import annotations
import base64
import ctypes
import os
from contextlib import contextmanager
from dataclasses import dataclass
from .drive_paths import (DIRECTORY, MAX_CONTENT, MAX_EDIT, MAX_TEXT_RESULT, MAX_FILE,
    checksum, decode, file_kind, must, parts, protect_text)
from .guard import Fault, read_regular
from .store import uid

READ_OPS={"list_drives","list_directory","find_files","file_info","read_file"}
WRITE_OPS={"create_folder","create_file","write_file","edit_text","copy_file","move_file","trash_file","remove_empty_folder"}


def version(data):
    if data is None or data==DIRECTORY:return data
    return checksum(data)


def _streams(p):
    import win32file
    try:
        streams=win32file.FindStreams(str(p))
    except Exception as e:
        # FAT volumes have no named data streams.
        if getattr(e,"winerror",None) in (1,38,50):return
        raise
    must(all(name=="::$DATA" for _,name in streams),"STREAM",
         "目标有附加数据流，避免丢失文件标记，未修改")


def _writable(p):
    must(not (getattr(p.lstat(),"st_file_attributes",0)&1),"READ_ONLY","目标文件设为只读，未修改")


def read(paths,op,a):
    if op=="list_drives":
        names=[]
        for letter in sorted(paths.granted):
            try:paths.root(letter)
            except (OSError,Fault):continue
            names.append({"root":letter+":/","type":paths.granted[letter]["kind"],"mode":paths.granted[letter]["mode"]})
        data={"drives":names,"access":"Ordinary files only. Page through lists. No hidden, system, executable, credential, cloud placeholder or network paths."}
        try:
            _,drive=paths.desktop()
            data["known_folders"]={"desktop":{"path":"@Desktop/","mode":paths.granted[drive]["mode"],
                "example_file":"@Desktop/example.html"}}
        except (OSError,Fault):
            data["known_folders"]={"desktop":{"mode":"unavailable"}}
        return data
    name=a["path"]
    if op in ("list_directory","find_files"):
        return paths.listing(name,a.get("offset",0),a.get("query",""),op=="find_files")
    with paths.lock(name):
        data=paths.load(name)
        kind=file_kind(parts(name)[1][-1])
        result={"kind":kind,"bytes":len(data),"version":checksum(data)}
        if op=="file_info":return result
        must(op=="read_file","OP","没有这项文件操作")
        if kind=="text":
            text,codec,_=decode(data)
        elif name.casefold().endswith(".pdf"):
            from .research import extract_pdf
            must(len(data)<=MAX_CONTENT,"SIZE","PDF 超过 16 MiB")
            text,codec=protect_text(extract_pdf(data)),"pdf-text"
        elif name.casefold().endswith((".docx",".xlsx",".pptx")):
            from .office_text import extract
            text,codec=protect_text(extract(data,name)),"office-text"
        else:
            raise Fault("BINARY","此格式提供文件信息与本机文件管理，不将二进制内容发给模型")
        offset=a.get("offset",0)
        must(type(offset) is int and 0<=offset<=len(text),"OFFSET","字符位置超出文件范围")
        if offset or a.get("version"):
            must(a.get("version")==result["version"],"CHANGED","文件已改变，重新读取第一页")
        end=min(len(text),offset+MAX_TEXT_RESULT)
        return {**result,"format":codec,"text":text[offset:end],"offset":offset,
                "next_offset":end if end<len(text) else None,"total_chars":len(text)}


def _absent(paths,raw,folder=False):
    return paths.resolve(raw,folder=folder,create=True)


def _empty(paths,raw):
    p=paths.resolve(raw,folder=True)
    _,bits=parts(raw)
    must(p!=paths.home and p not in paths.home.parents and p not in paths.protected,"PROTECTED","不能删除用户目录")
    try:desktop=paths.resolve(paths.desktop()[0],folder=True)
    except (OSError,Fault):desktop=None
    must(p!=desktop,"PROTECTED","不能移除桌面目录")
    # Check protection before touching directory entries. A protected folder
    # must not even be enumerated by pathlib on newer Python versions.
    must(bits and not any(p.iterdir()),"NOT_EMPTY","只能移除普通空目录")
    return p


def _text(data,text):
    must(type(text) is str and len(text.encode("utf8"))<=MAX_EDIT,"SIZE","单次写入文本上限为 192 KiB")
    protect_text(text)
    _,codec,bom=decode(data) if data is not None else ("","utf-8",b"")
    try:
        return bom+text.encode(codec)
    except UnicodeError:raise Fault("ENCODING","新内容无法用原编码表示，原文件保持不变") from None


@dataclass(frozen=True)
class Change:
    path:str
    before:object
    after:object


def plan(paths,op,a):
    name=a["path"]
    if op=="create_folder":
        _absent(paths,name,True)
        return [Change(name,None,DIRECTORY)]
    if op=="remove_empty_folder":
        _empty(paths,name)
        return [Change(name,DIRECTORY,None)]
    if op=="create_file":
        dest=_absent(paths,name)
        must(file_kind(dest.name)=="text","TYPE","仅创建普通文本文件")
        return [Change(name,None,_text(None,a["text"]))]
    data=paths.load(name)
    must(version(data)==a.get("version"),"CHANGED","磁盘版本不符，重新读取后再操作")
    src=paths.resolve(name)
    if op!="copy_file":_writable(src)
    _streams(src)
    if op in ("copy_file","move_file"):
        dest=a["destination"]
        p=_absent(paths,dest)
        must(p.suffix.casefold()==src.suffix.casefold(),"TYPE","跨盘复制或改名必须保留原扩展名")
        return [Change(dest,None,data)]+([Change(name,data,None)] if op=="move_file" else [])
    if op=="trash_file":
        return [Change(name,data,None)]
    must(op in ("write_file","edit_text") and file_kind(src.name)=="text","TYPE","不覆盖二进制或受保护的文件")
    if op=="edit_text":
        text,codec,bom=decode(data)
        old,new=a["old"],a["new"]
        must(old and text.count(old)==1,"MATCH","替换原文必须有且只有一处匹配")
        must(len(new.encode("utf8"))<=MAX_EDIT,"SIZE","替换内容过大")
        try:after=bom+protect_text(text.replace(old,new,1)).encode(codec)
        except UnicodeError:raise Fault("ENCODING","新内容与原编码不符") from None
    else:after=_text(data,a["text"])
    must(len(after)<=MAX_CONTENT and after!=data,"NO_CHANGE","内容没有变化或超过文本上限")
    decode(after)
    return [Change(name,data,after)]


def _confirm(paths,name,data,other):
    if data is None:return _absent(paths,name,other==DIRECTORY)
    if data==DIRECTORY:return _empty(paths,name)
    p=paths.resolve(name)
    _writable(p)
    _streams(p)
    must(paths.load(name)==data,"CHANGED","文件已变化，已停止并保留备份")
    return p


def _swap(paths,c):
    """Capture the actual displaced file, then check bytes before removing the temporary copy."""
    p=_confirm(paths,c.path,c.before,c.after)
    if c.before==DIRECTORY:
        p.rmdir()
        return
    if c.after==DIRECTORY:
        p.mkdir()
        return
    tmp=p.with_name("."+uid("wga")+".tmp")
    saved=p.with_name("."+uid("old")+".tmp")
    staged=False
    try:
        if c.after is not None:
            with tmp.open("xb") as f:
                staged=True
                f.write(c.after);f.flush();os.fsync(f.fileno())
        _confirm(paths,c.path,c.before,c.after)
        if c.before is None:
            tmp.rename(p)  # Windows rename refuses an existing destination.
            staged=False
            return
        if c.after is None:
            p.rename(saved)
        else:
            kernel=ctypes.WinDLL("kernel32",use_last_error=True)
            if not kernel.ReplaceFileW(str(p),str(tmp),str(saved),0,None,None):
                raise ctypes.WinError(ctypes.get_last_error())
            staged=False
        try:
            same=read_regular(saved,MAX_FILE)==c.before
            _streams(saved)
        except Exception:
            same=False
        if same:
            try:
                saved.unlink()
                return
            except OSError:
                # The displaced copy could not be disposed of. Roll back while
                # it is still available, just as for a concurrent modification.
                pass
        if saved.exists():
            try:
                if c.after is None:saved.rename(p)
                else:
                    _confirm(paths,c.path,c.after,c.before)
                    if not kernel.ReplaceFileW(str(p),str(saved),None,0,None,None):
                        raise OSError()
            except Exception:raise Fault("RECOVERY","检测到并发变更，已保留临时文件，请在本机核对") from None
            raise Fault("CHANGED","检测到并发变更或文件占用，已退回原件")
        raise Fault("RECOVERY","移出的文件不可用，请在本机核对恢复记录")
    finally:
        if staged:tmp.unlink(missing_ok=True)


@contextmanager
def publish(paths,changes):
    applied=[]
    try:
        for change in changes:
            _swap(paths,change)
            applied.append(change)
        for c in applied:_confirm(paths,c.path,c.after,c.before)
        yield
    except BaseException:
        for c in reversed(applied):
            try:_swap(paths,Change(c.path,c.after,c.before))
            except Exception:raise Fault("RECOVERY","回退时发现文件已改变，请在本机检查恢复记录") from None
        raise


def pack(changes):
    return [{"path":c.path,"expected":version(c.after),
             "before":base64.b64encode(c.before).decode("ascii") if type(c.before) is bytes else c.before,
             "file":type(c.before) is bytes} for c in changes]


def invert(paths,records):
    result=[]
    for r in reversed(records):
        path,expected=r["path"],r["expected"]
        prior=base64.b64decode(r["before"],validate=True) if r["file"] else r["before"]
        if expected in (None,DIRECTORY):
            current=expected
        else:
            current=paths.load(path)
            must(version(current)==expected,"CHANGED","文件在本次操作后又被修改，未撤销")
        _confirm(paths,path,current,prior)
        result.append(Change(path,current,prior))
    return result
