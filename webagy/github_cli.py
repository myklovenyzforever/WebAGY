"""Opt-in github.com queries through the installed CLI. Only desktop can select a repository."""
from __future__ import annotations
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from .dev_runtime import gh_binary
from .guard import DATA,Fault,local_path,require

PR="number,state,changedFiles,additions,deletions,isDraft,headRefOid"
RUN="databaseId,status,conclusion,headSha"
BUCKETS={"pass","fail","pending","skipping","cancel"}
STATES={"queued","in_progress","completed","waiting","requested","pending"}
ENDS={"success","failure","cancelled","neutral","skipped","timed_out","action_required",
      "stale","startup_failure","pending",""}
REPO=re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
MESSAGE="GitHub CLI 查询未完成。请核对 GitHub.com 登录、仓库权限、编号与网络，未向 Gemini 转发原始错误。"


def repo_name(text):
    require(type(text) is str and REPO.fullmatch(text) and ".." not in text and not text.endswith((".",".git")),
            "REPO","只接受 github.com 的 owner/repo，不要粘贴完整网址、令牌或参数")
    from .drive_paths import protect_text
    return protect_text(text)


def command(operation,repo,number=None):
    name="github.com/"+repo_name(repo)
    if operation=="identity" and number is None:
        return ["repo","view",name,"--json","id,nameWithOwner"]
    if operation=="github_runs" and number is None:
        return ["run","list","--repo",name,"--limit","8","--json",RUN]
    require(type(number) is int and 0<number<=2147483647,"PR","请提供有效的 PR 编号")
    require(operation in ("github_pull_request","github_pr_checks"),"OP","未开放此 GitHub 操作")
    action,fields=("view",PR) if operation=="github_pull_request" else ("checks","bucket")
    return ["pr",action,str(number),"--repo",name,"--json",fields]


def _process(store,operation,repo,number,stop):
    import ctypes
    import msvcrt
    # Never start a network-capable CLI in fixtures. gh itself handles its Windows
    # github.com profile only after a separate desktop opt-in. No environment tokens.
    require(store.base==DATA and not store.fixture,"GH","测试环境禁止使用真实 GitHub 身份")
    argv=command(operation,repo,number)
    exe=gh_binary()
    env={key:os.environ[key] for key in ("SYSTEMROOT","WINDIR","APPDATA","LOCALAPPDATA","USERPROFILE") if os.environ.get(key)}
    env.update(GH_HOST="github.com",GH_PROMPT_DISABLED="1",GH_NO_UPDATE_NOTIFIER="1",
               GH_NO_EXTENSION_UPDATE_NOTIFIER="1",GH_TELEMETRY="false",GH_PAGER="",NO_COLOR="1",
               GIT_TERMINAL_PROMPT="0",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL="NUL",
               GH_CONFIG_DIR=str(Path(env["APPDATA"])/"GitHub CLI"))
    stop()
    with tempfile.TemporaryDirectory(dir=local_path(store.base),prefix="gh-") as temp:
        env.update(TEMP=temp,TMP=temp,HOME=temp)
        with subprocess.Popen([str(exe),*argv],cwd=temp,env=env,shell=False,
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,close_fds=True) as proc:
            data=bytearray()
            until=time.monotonic()+12
            pipe=ctypes.c_void_p(msvcrt.get_osfhandle(proc.stdout.fileno()))
            avail=ctypes.c_ulong()
            try:
                while True:
                    stop()
                    require(time.monotonic()<until,"GH_TIMEOUT","GitHub CLI 查询超时")
                    if ctypes.windll.kernel32.PeekNamedPipe(pipe,None,0,None,ctypes.byref(avail),None) and avail.value:
                        data.extend(os.read(proc.stdout.fileno(),min(65536,avail.value)))
                        require(len(data)<=128*1024,"GH_SIZE","GitHub 结果过长")
                        continue
                    if proc.poll() is not None:
                        if ctypes.windll.kernel32.PeekNamedPipe(pipe,None,0,None,ctypes.byref(avail),None) and avail.value:continue
                        break
                    time.sleep(.04)
            finally:
                if proc.poll() is None:proc.kill()
            require(proc.returncode in ((0,1,8) if operation=="github_pr_checks" else (0,)),"GH",MESSAGE)
            return json.loads(data)


def query(store,operation,repo,number,stop):
    command(operation,repo,number)
    try:
        record=_process(store,operation,repo,number,stop)
        stop()
        if operation=="identity":
            require(type(record) is dict and repo_name(record["nameWithOwner"]).casefold()==repo.casefold()
                    and re.fullmatch(r"[a-zA-Z0-9_=\-+/]{5,180}",record["id"]),"REPO","仓库身份不符，无法继续")
            return {"repository":record["nameWithOwner"],"id":record["id"]}
        if operation=="github_pull_request":
            require(type(record) is dict and record["number"]==number and record["state"] in ("OPEN","CLOSED","MERGED")
                    and type(record["isDraft"]) is bool and re.fullmatch("[0-9a-f]{40}",record["headRefOid"])
                    and all(type(record[k]) is int and 0<=record[k]<2**31
                            for k in ("number","changedFiles","additions","deletions")),"GH",MESSAGE)
            return {k:record[k] for k in PR.split(",")}
        if operation=="github_pr_checks":
            require(type(record) is list and 0<len(record)<=500
                    and all(type(r) is dict and r["bucket"] in BUCKETS for r in record),"GH",MESSAGE)
            return {"number":number,"checks":dict(Counter(r["bucket"] for r in record))}
        require(operation=="github_runs" and type(record) is list and len(record)<=8,"GH",MESSAGE)
        runs=[]
        for r in record:
            require(type(r) is dict and type(r["databaseId"]) is int and 0<r["databaseId"]<2**63
                    and r["status"] in STATES and r["conclusion"] in ENDS
                    and re.fullmatch("[0-9a-f]{40}",r["headSha"]),"GH",MESSAGE)
            runs.append({k:r[k] for k in RUN.split(",")})
        return {"runs":runs}
    except Fault:raise
    except Exception:raise Fault("GH",MESSAGE) from None


def inspect(store,config,operation,number,stop):
    repo=config["repository"]
    def verify():
        require(query(store,"identity",repo,None,stop)==config,"REPO","仓库已转移、改名或重新创建，请在桌面重新授权")
    verify()
    report=query(store,operation,repo,number,stop)
    verify()
    return {"repository":repo,**report}
