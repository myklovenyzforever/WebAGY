"""Serialize physical effects independently of transport, request keys and visible conversations.

Only digests and opaque journal references are persistent. Owners commit before any
external effect. A missing/expired/hidden outcome is not permission to run again.
"""
from __future__ import annotations
import json
import threading
import time
from concurrent.futures import Future
from .guard import digest, require, Fault
from .store import one, js, now, uid
from .turn_trace import IN_FLIGHT

REVIEW="相同任务已登记，结果已移走、失效或仍需核对。未重复执行，请先核对本机记录。"
PROBES={"list_drives","inspect_dev_environment"}
PROBE_TTL=12
CLI_READS={"git_status","git_diff","github_pull_request","github_pr_checks","github_runs"}
CLI_TTL=3
_TRANSIENT={}
_LOCK=threading.Lock()


def path(s):
    return s.replace("\\","/").rstrip("/").casefold() if type(s) is str else s


def intent(scope,op,args,revision=""):
    # Defaults from different SDKs, path separators, edit ordering and regenerated
    # request keys do not create another operation. Never normalize source text.
    clean={k:v for k,v in args.items() if k not in ("request_key","reason","after_receipt","work_ref")}
    for k in ("directory","path","destination","entry","test_file"):
        if k in clean:clean[k]=path(clean[k])
    for key,default in (("test_file",""),("arguments",[]),("science",False),("offset",0)):
        if clean.get(key)==default:clean.pop(key,None)
    if isinstance(clean.get("edits"),list):
        edits=[dict(e,path=path(e["path"])) if type(e) is dict and "path" in e else e for e in clean["edits"]]
        clean["edits"]=sorted(edits,key=js)
    return digest(js(["webagy-effect-1",scope,op,clean,revision]))


def owner(c,key):
    row=one(c,"SELECT entry FROM execution_fences WHERE intent=?",key)
    return row[0] if row else None


def reserve(c,key,entry):
    # Always called in the same BEGIN IMMEDIATE as the original journal row.
    changed=c.execute("INSERT OR IGNORE INTO execution_fences VALUES(?,?,?)",(key,entry,now()))
    require(changed.rowcount==1,"DUPLICATE","任务已登记，未再次执行")


def visible(c,entry):
    row=one(c,"""SELECT at,state,result FROM disk_ops d WHERE id=? AND NOT EXISTS
                 (SELECT 1 FROM hidden_history h WHERE h.seq=d.rowid AND h.at=d.at)""",entry)
    require(row and row["state"] in ("running","done"),"REVIEW",REVIEW)
    return row


def alias_by_key(c,req,fp):
    if not req:return None
    row=one(c,"SELECT * FROM execution_alias WHERE request=?",req)
    if row:require(row["fingerprint"]==fp,"KEY_CONFLICT","此操作编号已被使用")
    return row


def available_alias(c,row):
    # During the initial request the trace may not have been committed yet.
    # Archive removes the polling handle immediately, even if its target is visible.
    if row["expires"]<=now():return False
    if not row["serial"]:return True
    from .turn_trace import RAISED
    return bool(one(c,"""SELECT 1 FROM bridge_calls b WHERE b.serial=? AND b.name!='removed'
        AND NOT EXISTS(SELECT 1 FROM hidden_history h WHERE h.seq=? AND h.at=b.at)""",
        row["serial"],RAISED+row["serial"]))


def ticket(c,entry,scope,req,fp):
    # A separate display and polling handle per duplicate request. No other chat's
    # operation ID is sent on a semantic hit. It never conveys permission.
    row=alias_by_key(c,req,fp)
    if row:
        require(row["target"]==entry and row["scope"]==scope and available_alias(c,row),"REVIEW",REVIEW)
        # Even if two conversations choose the same request key, their traces
        # get independent handles. Only the first reserves that request key.
        req=None
    alias=uid("entry")
    c.execute("INSERT INTO execution_alias VALUES(?,?,?,?,?,?,NULL)",
              (alias,entry,scope,now()+86400000,req,fp))
    box=IN_FLIGHT.get()
    if box is not None:box["alias"]=alias
    return alias


def file_hit(c,entry,scope,req,fp):
    row=visible(c,entry)
    require(row["state"]=="done" and row["result"],"REVIEW",REVIEW)
    return {"state":"duplicate","executed":False,"replayed":True,"original_at":row["at"],
            "operation_id":ticket(c,entry,scope,req,fp),
            "message":"相同变更已处理，本次没有写入。原记录不代表当前文件状态。"}


def job_hit(c,entry,scope,alias):
    # Do not disclose the previous caller's diagnostics, arguments, paths or ID.
    row=visible(c,entry)
    saved=one(c,"SELECT reply FROM dev_results WHERE id=? AND scope=? AND expires>?",entry,scope,now())
    require(saved,"REVIEW",REVIEW)
    if row["state"]=="running":
        from .computer import DEV_TIMEOUT
        require(0<=now()-row["at"]<DEV_TIMEOUT,"REVIEW",REVIEW)
        info={"state":"running"}
    else:
        from .computer import unprotect
        require(saved["reply"],"REVIEW",REVIEW)
        result=unprotect(saved["reply"])
        report=result.get("tests",result)
        info={k:report[k] for k in ("total","passed","exit_code","outputs","evidence","suite") if k in report}
        info.update({k:result[k] for k in ("state","snapshot","written_count") if k in result})
        info["message"]="复用本次授权下相同源码和参数的历史检查摘要。本次没有重新运行或写入。"
    return {**info,"operation_id":alias,"replayed":True,"executed":False,"original_at":row["at"]}


def job_alias(c,entry,scope,req,fp):
    return job_hit(c,entry,scope,ticket(c,entry,scope,req,fp))


def probe(key,validate,run):
    """Join a short burst of identical machine capability probes in this process.

    Key includes the installation, grant, operation and access settings. Never used
    for file contents, command results or changing operations.
    """
    assert key[-1] in (PROBES|CLI_READS)
    command=key[-1] in CLI_READS
    ttl=CLI_TTL if command else PROBE_TTL
    with _LOCK:
        t=time.monotonic()
        for k,(until,task) in list(_TRANSIENT.items()):
            if task.done() and until<=t:_TRANSIENT.pop(k,None)
        hit=_TRANSIENT.get(key)
        if not hit:
            task=Future()
            _TRANSIENT[key]=(t+ttl,task)
    if hit:
        original=hit[1].result(timeout=30)
        validate()
        return {**original,"replayed":True,"executed":False,"cache_seconds":ttl}
    try:
        result=run()
        validate()
        if command:
            # Never share Git output, repository identity, diffs, branches or files
            # across chats. Only the matching request gets its own acknowledgment.
            task.set_result({"state":"duplicate","message":"相同的只读命令刚刚提交。本次未执行，不返回其他请求的内容。"})
        else:task.set_result({k:v for k,v in result.items() if k!="operation_id"})
        return result
    except BaseException as exc:
        task.set_exception(exc)
        with _LOCK:_TRANSIENT.pop(key,None)
        raise


def allow_next(store,args):
    """A local gesture can release one completed test/command, never a mutation."""
    from .devtools import LONG,PATCH
    require(type(args) is dict and set(args)=={"seq","at","confirm"} and args["confirm"] is True and
            all(type(args[k]) is int and 0<args[k]<2**53 for k in ("seq","at")),"CONFIRM","请核对要复跑的任务")
    with store.db(True) as c:
        row=one(c,"SELECT id,op FROM disk_ops WHERE rowid=? AND at=?",args["seq"],args["at"])
        require(row and row["op"] in LONG-{PATCH} and visible(c,row["id"])["state"]=="done",
                "REVIEW","仅能允许重新运行已完成的脚本、测试或构建")
        count=c.execute("DELETE FROM execution_fences WHERE entry=?",(row["id"],)).rowcount
        require(count==1,"STALE","该记录没有仍在生效的防重复标记")
    return True
