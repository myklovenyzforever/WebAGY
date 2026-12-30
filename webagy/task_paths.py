"""Per-task display aliases for ordinary absolute paths. No alternate permissions.

The desktop mints two different names for the same physical directory. The native
reader can observe one in a *sent user message*. The gateway records only the
digest alongside each request. Neither end trusts the name for authorization.
"""
from __future__ import annotations
import re
import secrets
from . import computer as fs,drive_paths as dp,turn_trace
from .store import one,flag,js,now
from .guard import digest,require

MARK=re.compile(r"wgt_[a-f0-9]{20}")
PREFIX=re.compile(r"^WAG-([a-f0-9]{20}):(?:/(.*))?$",re.I)
UNAVAILABLE="任务路径已失效、存在冲突或无权访问。请在 WebAGY 重新复制任务路径。"
LIFE=7*86400000


def tag_of(token):
    return digest("webagy-task-path-v1|"+token)


def create(files,args):
    """Called only on the desktop pipe. Store no unredacted route in a database index."""
    from .dev_snapshot import root_name
    require(files.environments and type(args) is dict and set(args)=={"folder"} and
            type(args["folder"]) is str,"TASK","请选择 v4 已授权的文件夹")
    root=root_name(args["folder"])
    with files.db(True) as c:
        selection=files.selection(c)
        work=flag(c,"disk_auto_work")
        require(work and selection and selection[2]==work,"TASK","任务路径仅适用于已开启所有对话的磁盘权限")
        family=selection[0]
        paths=files.live(c,work,family)
        directory=paths.resolve(root,folder=True)
        require(directory!=paths.home,"TASK","请选择具体文件夹，不能使用用户根目录")
        identity=dp._identity(directory)
        expiry=min(now()+LIFE,one(c,"SELECT until_ms FROM disk_gate WHERE id=1")[0])
        c.execute("UPDATE task_paths SET root=NULL WHERE expires<=? AND root IS NOT NULL",(now(),))
        require(one(c,"SELECT COUNT(*) FROM task_paths WHERE root IS NOT NULL")[0]<1024,
                "TASK","有效的任务路径已达到上限，请先停用旧路径")
        token=secrets.token_hex(10)
        c.execute("INSERT INTO task_paths(tag,scope,expires,root) VALUES(?,?,?,?)",
                  (tag_of("wgt_"+token),digest(js([work,family])),expiry,fs.protect([root,identity])))
    return {"path":"WAG-"+token+":/","expires":expiry}


def close(store,args):
    require(type(args) is dict and set(args)=={"confirm"} and args["confirm"] is True,
            "CONFIRM","只可在桌面停用任务路径")
    with store.db(True) as c:
        return c.execute("UPDATE task_paths SET root=NULL,expires=0 WHERE root IS NOT NULL").rowcount


def bind(store,family,args,keys):
    """Before planning, locking or deduplicating, convert all addresses to real paths."""
    box=turn_trace.IN_FLIGHT.get()
    if box is None or not store.environments:return args
    fields={k:args[k] for k in keys if k in args}
    if not any(type(v) is str and v[:4].lower()=="wag-" for v in fields.values()):return args
    matches={k:PREFIX.fullmatch(v.replace("\\","/")) if type(v) is str else None for k,v in fields.items()}
    require(all(matches.values()) and len({m[1].lower() for m in matches.values()})==1,
            "TASK","同一次文件操作的源和目标需使用同一个任务路径")
    alias=next(iter(matches.values()))[1].lower()
    tag=tag_of("wgt_"+alias)
    with store.db() as c:
        work=flag(c,"disk_auto_work")
        require(work and (not args.get("work_ref") or work==args.get("work_ref")),"TASK",UNAVAILABLE)
        paths=store.live(c,work,family)
        row=one(c,"""SELECT root FROM task_paths WHERE tag=? AND scope=? AND conflict=0
                    AND root IS NOT NULL AND expires>?""",tag,digest(js([work,family])),now())
        require(row,"TASK",UNAVAILABLE)
        base,stamp=fs.unprotect(row[0])
        box.update(task=tag,task_work=work,task_root=base,task_alias="WAG-"+alias+":/")
        require(dp._identity(paths.resolve(base,folder=True))==stamp,"TASK",UNAVAILABLE)
    out=dict(args)
    for k,m in matches.items():
        suffix=m[2] or ""
        require(not suffix.startswith("/"),"PATH","任务路径中的分隔符重复")
        out[k]=base+("/"+suffix if suffix else "")
        dp.parts(out[k])  # Reject .., streams and device syntax before any path normalization.
    return out


def public_paths(box,payload):
    """Listings should be usable as-is without losing the caller's path on the next read."""
    if not box.get("task_alias"):return payload
    prefix=box["task_root"]+"/"
    def replace(p):
        return box["task_alias"]+p[len(prefix):] if isinstance(p,str) and p.startswith(prefix) else p
    if isinstance(payload.get("entries"),list):
        for item in payload["entries"]:
            if isinstance(item,dict) and "path" in item:item["path"]=replace(item["path"])
    if isinstance(payload.get("versions"),dict):
        payload["versions"]={replace(k):v for k,v in payload["versions"].items()}
    return payload


def job(c,handle):
    """Only the caller's own handle. A replay ticket must never follow its target."""
    box=turn_trace.IN_FLIGHT.get()
    if box is None or not turn_trace.available(c):return
    # A poll can follow only its own request, not the target of a replay.
    source=one(c,"""SELECT b.serial FROM bridge_calls b LEFT JOIN execution_alias e ON e.serial=b.serial
          WHERE b.name!='removed' AND (b.disk=? OR e.id=?)""",handle,handle)
    if source:box["poll_of"]=source[0]
    row=one(c,"""SELECT t.tag FROM task_dispatch t JOIN bridge_calls b ON b.serial=t.serial
                 LEFT JOIN execution_alias a ON a.serial=b.serial
                 WHERE b.name!='removed' AND (b.disk=? OR a.id=?)""",handle,handle)
    if row:box.update(task=row[0],task_via="job")


# Only these tools have no folder argument. A direct receipt edge, never
# chronological adjacency, can associate a short prelude with its named task.
NO_ROOT={"list_drives","inspect_dev_environment","github_runs","github_pull_request","github_pr_checks"}


def record(c,serial,box,parent,name):
    tag=box.get("task")
    if not tag:return
    c.execute("INSERT INTO task_dispatch VALUES(?,?,?)",(serial,tag,box.get("task_via","path")))
    while parent:
        row=one(c,"""SELECT b.name,b.parent,b.sealed,t.tag FROM bridge_calls b
                  LEFT JOIN task_dispatch t ON t.serial=b.serial
                  WHERE b.serial=? AND b.scope=(SELECT scope FROM bridge_calls WHERE serial=?)""",parent,serial)
        if not row or row[0] not in NO_ROOT or row[2] or row[3]:break
        if one(c,"SELECT 1 FROM bridge_calls WHERE parent=? AND serial<>?",parent,serial):break
        c.execute("INSERT INTO task_dispatch VALUES(?,?,'prelude')",(parent,tag))
        serial,parent=parent,row[1]


def claim(c,owner,tokens,questions):
    """Same name seen in two chats is ambiguous even with the same title or project."""
    from .chat_mirror import safe_question
    for token in tokens:
        if not MARK.fullmatch(token):continue
        tag=tag_of(token)
        state=one(c,"SELECT owner,conflict FROM task_paths WHERE tag=?",tag)
        if not state or state["conflict"]:continue
        if state["owner"] and state["owner"]!=owner:
            c.execute("UPDATE task_paths SET conflict=1,root=NULL,question=NULL,owner='' WHERE tag=?",(tag,))
            continue
        question=safe_question(questions.get(token,""))
        c.execute("""UPDATE task_paths SET owner=?,question=COALESCE(question,?) WHERE tag=?""",
                  (owner,fs.protect(question) if question else None,tag))


def groups(c):
    """Read time join: both arrival orders (browser first or HTTP first) work after restart."""
    if not turn_trace.available(c) or not one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='task_paths'"):
        return {}
    out={}
    for tag,owner,conflict,serial,disk,at,seq,ts in c.execute("""SELECT p.tag,p.owner,p.conflict,b.serial,b.disk,b.at,d.rowid,d.at
        FROM task_dispatch t JOIN task_paths p ON p.tag=t.tag JOIN bridge_calls b ON b.serial=t.serial
        LEFT JOIN disk_ops d ON d.id=b.disk WHERE b.name!='removed' AND (p.owner!='' OR p.conflict=1)"""):
        if disk and not seq:continue
        out.setdefault(tag,(owner,conflict,set()))[2].add((seq,ts) if disk else (turn_trace.RAISED+serial,at))
    return out


def forget_chat(c,owner):
    c.execute("UPDATE task_paths SET owner='',question=NULL,root=NULL,conflict=1 WHERE owner=?",(owner,))


def clear(c):
    c.execute("UPDATE task_paths SET owner='',question=NULL,root=NULL,conflict=1 WHERE owner!=''")
    c.execute("DELETE FROM task_dispatch")


def project(c,data):
    """A transient overlay so that task-only evidence cannot become a web receipt."""
    from .history_bin import label
    tasks=groups(c)
    if not tasks or not data["profile"]:return data
    seen={}
    blocked=set(map(tuple,data.get("blocked",[])))
    chats={}
    for chat in data["chats"]:
        owner=label(data["profile"],chat["route"])
        chats[owner]={**chat,"refs":list(chat["refs"]),"turns":list(chat.get("turns",[])),"task_refs":{}}
        for r in chat["refs"]:seen[tuple(r)]=owner
    separated=set(data.get("separated",[]))
    for tag,(owner,conflict,refs) in tasks.items():
        # Once a person confirms a handoff, this label can never be evidence
        # for another automatic assignment. Independent receipts still apply.
        if tag in separated:continue
        if conflict:
            blocked.update(refs)
            continue
        other={r for r in refs if r in seen and seen[r]!=owner}
        if other:
            blocked.update(refs)
            continue
        if owner not in chats:continue
        chat=chats[owner]
        # A shared path proves the task, not the number of follow-up messages.
        # Do not merge unobserved requests into an already verified reply.
        extra=refs-seen.keys()-blocked
        if extra:
            chat["refs"].extend(sorted(extra))
            chat["turns"].append(sorted(extra))
            chat["task_refs"].update({n:tag for n,t in extra})
    return {**data,"chats":list(chats.values()),"blocked":list(blocked)}


def question_map(c,owner,slots):
    result={}
    if not slots:return result
    for tag,body in c.execute("""SELECT tag,question FROM task_paths WHERE owner=? AND
                                    question IS NOT NULL AND conflict=0""",(owner,)):
        if tag not in slots:continue
        try:text=fs.unprotect(body)
        except Exception:continue
        if type(text) is str and text and len(text)<=1600:result[slots[tag]]=text
    return result


def purge_event(c,seq,at):
    if seq>=turn_trace.RAISED:
        row=one(c,"SELECT serial FROM bridge_calls WHERE serial=? AND at=?",seq-turn_trace.RAISED,at)
    else:
        row=one(c,"""SELECT b.serial FROM bridge_calls b JOIN disk_ops d ON b.disk=d.id
                 WHERE d.rowid=? AND d.at=?""",seq,at)
    if not row:return
    tag=one(c,"SELECT tag FROM task_dispatch WHERE serial=?",row[0])
    if not tag:return
    c.execute("DELETE FROM task_dispatch WHERE serial=?",(row[0],))
    if not one(c,"SELECT 1 FROM task_dispatch WHERE tag=?",tag[0]):
        c.execute("UPDATE task_paths SET question=NULL,root=NULL,owner='',conflict=1 WHERE tag=?",tag)
