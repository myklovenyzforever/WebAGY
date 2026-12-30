"""Explicitly started, stoppable Windows MCP origin and its one dedicated tunnel."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import http.client
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import time
from collections import deque

from . import consent, __version__
from .guard import ROOT, DATA, Fault, Snapshot, linked, read_regular, require
from .store import Store, now, js, flag, one, set_flag

LOOP="127.0.0.1"
PORT=17843
METRICS=17844
BUNDLED=ROOT/"runtime"/"bin"
BINARY_ROOT=BUNDLED if (BUNDLED/"cloudflared-2026.12.2.exe").is_file() else DATA/"bin"
BINARY=BINARY_ROOT/"cloudflared-2026.12.2.exe"
SHA256="6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264"
STATUS=DATA/"online.json"
STOP=DATA/"disconnect.request"
NO_WINDOW=0x08000000
SAMPLE="sample,pressure_Pa,CH4_mol_kg,C2H6_mol_kg\n{},100000,0.805,1.721\n"


def trial_status(store):
    with store.db() as db:
        wid=flag(db,"mcp_trial")
        w=one(db,"SELECT * FROM works WHERE id=?",wid)
        if not w:
            return None
        opened,read=one(db,"""SELECT
                MAX(CASE WHEN op='resume_work' THEN finish END),
                MAX(CASE WHEN op='read_file' AND detail='sample.csv' THEN finish END)
                FROM calls WHERE work=? AND origin='http' AND rev=0 AND state='ok'""",wid)
        # Only offer the original one-hour permission. A modified or re-shared work
        # may now have unrelated content and must not become a verification prompt.
        original=(w["access"]=="http" and w["mode"]=="read" and w["epoch"]==1 and w["rev"]==0)
        marker=None
        if read:
            row=one(db,"SELECT body FROM files WHERE project=? AND path='sample.csv'",w["project"])
            if row and (match:=re.search(r"AGY-[A-F0-9]{10}",row[0])) and row[0]==SAMPLE.format(match[0]):
                marker=match[0]
        return {"id":wid,"expires":w["expires"] if original else 0,"opened":opened,
                "read":read,"sample":marker}


def trial(store):
    # A new, independent synthetic snapshot only. Never grant a selection from
    # the user's data, or re-authorize an old work that might now contain edits.
    marker="AGY-"+secrets.token_hex(5).upper()
    csv=SAMPLE.format(marker)
    pid=store.publish_snapshot(Snapshot("Gemini 连通验证",{"sample.csv":csv},{},len(csv)))
    wid=store.new_work(pid,"读取合成吸附数据")
    store.access(wid,"http","read",60)
    with store.db(True) as c:
        set_flag(c,"mcp_trial",wid)
    return wid


def configured(base):
    return (base==DATA and BINARY.is_file() and (DATA/"tunnel.dpapi").is_file()
            and (DATA/"cloudflared.yml").is_file() and (DATA/"owner.json").is_file())


def status(base=DATA):
    ready=configured(base)
    off={"available":ready,"running":False,"connected":False}
    if not ready:
        return off
    try:
        obj=json.loads(read_regular(STATUS,64*1024))
        if not (0<=now()-obj["tick"]<16000):
            return off
        return dict(off,version=obj.get("version"),**{k:obj[k] for k in ("running","connected","error","started")})
    except (OSError,Fault,KeyError,ValueError,TypeError):
        return off


def may_resume(base,service,prior,marker):
    """Only a deliberate --connect launch can reuse a previously started connection."""
    if base!=DATA or not service.get("available") or not service.get("configured"):return False
    if service.get("running") or service.get("grants")!=1 or (service.get("expires") or 0)<=now():return False
    if type(prior) is not dict or prior.get("error") or not prior.get("started"):return False
    instance=prior.get("instance")
    return bool(type(instance) is str and re.fullmatch("[0-9a-f]{24}",instance)
                and instance!=marker and prior.get("running") is True)


def resume(store):
    from .dashboard import bridge
    service=bridge(store)
    if service.get("running") or not service.get("available"):return "unchanged"
    with store.db() as c:
        if flag(c,"shortcut_paused")=="1":return "paused"
    try:
        prior=json.loads(read_regular(STATUS,64*1024))
        try:marker=read_regular(STOP,128).decode("ascii")
        except FileNotFoundError:marker=""
    except (OSError,Fault,UnicodeError,ValueError):return "manual"
    if not may_resume(store.base,service,prior,marker):return "manual"
    begin(store.base)
    return "started"


def begin(base=DATA):
    require(configured(base),"LIVE","未配置本机专用隧道")
    if not status(base)["running"]:
        proc=subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")),"-B","-X","utf8",
                               "-m","webagy.live","serve"],cwd=ROOT,stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=NO_WINDOW)
        for _ in range(60):
            time.sleep(.2)
            if status(base)["running"]:
                break
            if proc.poll() is not None:
                break
    require(status(base)["running"],"LIVE","启动失败，请检查运行状态和本机回环端口")
    return status(base)


def stop(base=DATA):
    require(configured(base),"LIVE","当前未配置隧道")
    if status(base)["running"]:
        marker=json.loads(read_regular(STATUS,64*1024))["instance"]
        STOP.write_text(marker,encoding="ascii")
        for _ in range(70):
            time.sleep(.2)
            if not status(base)["running"]:
                return status(base)
        raise Fault("STOP","尚未确认隧道停止，请核对状态")
    return status(base)


def protected_process():
    import win32crypt,win32job,win32api
    require(not linked(BINARY.parent.lstat()) and BINARY.resolve().parent==BINARY_ROOT,
            "BIN","隧道程序路径异常")
    require(hashlib.sha256(read_regular(BINARY,80*1024*1024)).hexdigest()==SHA256,
            "BIN","隧道程序校验失败")
    require(read_regular(DATA/"cloudflared.yml",128).strip()==b"no-autoupdate: true",
            "CONFIG","隧道配置已变化")
    # Put this process itself inside a non-inheritable kill-on-close job. The
    # connector is automatically assigned at creation even on abrupt parent exit.
    job=win32job.CreateJobObject(None,"Local\\WebAGY-"+secrets.token_hex(16))
    info=win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"]|=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,info)
    win32job.AssignProcessToJobObject(job,win32api.GetCurrentProcess())
    token=win32crypt.CryptUnprotectData(read_regular(DATA/"tunnel.dpapi",4096),None,None,None,1)[1]
    # Child process only. No command line, process-wide environment change or token file.
    env={k:v for k,v in os.environ.items() if k.upper() in
         {"SYSTEMROOT","WINDIR","SYSTEMDRIVE","PATH","COMSPEC","TEMP","TMP","PROGRAMDATA","LOCALAPPDATA"}}
    env["TUNNEL_TOKEN"]=token.decode("ascii")
    cmd=[str(BINARY),"tunnel","--config",str(DATA/"cloudflared.yml"),"--no-autoupdate",
         "--edge-ip-version","4","--protocol","http2","--metrics",f"{LOOP}:{METRICS}",
         "--management-diagnostics=false","--loglevel","warn","run"]
    proc=subprocess.Popen(cmd,cwd=DATA,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE,creationflags=NO_WINDOW)
    return proc,job


def health():
    client=http.client.HTTPConnection(LOOP,METRICS,timeout=1)
    try:
        client.request("GET","/ready")
        return client.getresponse().status==200
    except (OSError,http.client.HTTPException):
        return False
    finally:
        client.close()


def exclusive(port):
    sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
    sock.bind((LOOP,port))
    sock.setblocking(False)
    return sock


class Bridge:
    def __init__(self):
        self.state={"instance":secrets.token_hex(12),"pid":os.getpid(),"started":now(),"version":__version__,
                    "running":False,"connected":False,"error":"","connector":0}
        self.events=deque(maxlen=64)

    def save(self):
        self.state["tick"]=now()
        tmp=DATA/("online-"+self.state["instance"]+".tmp")
        try:
            tmp.write_text(js(dict(self.state,events=list(self.events))),encoding="utf8")
            tmp.replace(STATUS)
        except PermissionError:
            pass

    def record(self,path,status,features):
        self.events.append([now(),path,status,features])

    def requested(self):
        try:
            return read_regular(STOP,128).decode("ascii")==self.state["instance"]
        except (Fault,OSError,UnicodeError):
            return False

    def diagnostics(self,stream):
        # Keep a fixed diagnostic class only. Never retain cloudflared log lines.
        for line in stream:
            message=line.lower()
            for marker,label in ((b"unauthorized","credential"),(b"unknown flag","flag"),
                 (b"flag provided","flag"),(b"failed to parse","config"),(b"x509","tls"),
                 (b"failed to dial","dial"),(b"i/o timeout","timeout"),(b"failed to serve","edge"),
                 (b"connection refused","refused"),(b"no such host","dns"),(b"certificate","tls")):
                if marker in message:
                    self.state["diagnostic"]=label
                    break

    async def run(self,sock):
        import uvicorn
        import threading
        from .file_edge import Services
        app=Services(Store(),self.record)
        config=uvicorn.Config(app,host=LOOP,port=PORT,proxy_headers=False,access_log=False,
                  server_header=False,log_config=None,ws="none",http="h11",loop="asyncio",
                  limit_concurrency=32,backlog=32,timeout_keep_alive=5,timeout_graceful_shutdown=6,
                  h11_max_incomplete_event_size=32768,lifespan="on")
        server=uvicorn.Server(config)
        task=asyncio.create_task(server.serve(sockets=[sock]))
        child=None
        try:
            for _ in range(100):
                if server.started or task.done():
                    break
                await asyncio.sleep(.05)
            if not server.started:
                raise RuntimeError("origin")
            with exclusive(METRICS):
                pass
            child,self.job=protected_process()
            threading.Thread(target=self.diagnostics,args=(child.stderr,),daemon=True).start()
            self.state.update(running=True,connector=child.pid)
            self.save()
            while not self.requested():
                if child.poll() is not None or task.done():
                    self.state["error"]="connector-exit" if child.poll() is not None else "origin-exit"
                    break
                self.state["connected"]=await asyncio.to_thread(health)
                self.save()
                await asyncio.sleep(1.25)
        finally:
            if child is not None and child.poll() is None:
                child.terminate()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    child.wait(3)
            server.should_exit=True
            await task

    def serve(self):
        logging.disable(logging.CRITICAL)
        # Reserve the listener before enabling forwarding. If already bound, the
        # existing service and its state file are left completely untouched.
        with exclusive(PORT) as sock:
            self.save()
            try:
                asyncio.run(self.run(sock))
            except Exception as exc:
                self.state["error"]=type(exc).__name__
            finally:
                self.state.update(running=False,connected=False)
                self.save()


def main():
    action=sys.argv[1:] or ["status"]
    if action==["serve"]:
        bridge=Bridge()
        bridge.serve()
        return
    if action==["start"]:
        begin()
    elif action==["stop"]:
        stop()
    elif action!=["status"]:
        raise SystemExit("Expected start | stop | status")
    s=Store()
    print(js({"service":status(),"oauth":consent.description(s)}))


if __name__=="__main__":
    main()
