"""One opt-in project-code runner. Requires an existing, locally pinned Docker image.
Never runs untrusted Python on the host. No bind mounts or network for the test.
"""
from __future__ import annotations

import io
import json
import re
import secrets
import subprocess
import tarfile
import threading
from pathlib import Path

from .guard import MAX_REPLY, relative, require, safe_text
from .store import authorized, event, file_at, js, now, one, paths, uid, work

DOCKER = Path(r"C:\Program Files\Docker\Docker\resources\bin\docker.exe")
IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
# Trusted, constant entry point. Inputs are bytes in a locally generated tar, never shell strings.
ENTRY = """import sys,tarfile,os,unittest
with tarfile.open(fileobj=sys.stdin.buffer,mode='r|') as t:
    for m in t:
        if not m.isfile() or not m.name.startswith('src/') or '..' in m.name.split('/'):
            raise ValueError()
        os.makedirs(os.path.dirname(m.name),exist_ok=True)
        with open(m.name,'xb') as f:
            f.write(t.extractfile(m).read())
os.chdir('src')
sys.path.insert(0,os.getcwd())
suite=unittest.defaultTestLoader.discover('.')
result=unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() and result.testsRun else 1)
"""


def runner(store):
    cfg = store.base / "runner.json"
    if not DOCKER.is_file() or not cfg.is_file():
        return None
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
        img = data.get("python_image_id", "")
        return img if IMAGE.fullmatch(img) else None
    except (ValueError, OSError, AttributeError, TypeError):
        return None


def queue(c, w, a, call, origin):
    require(a.get("kind") == "python_unittest", "KIND", "仅允许预置的 Python unittest")
    require(not one(c,"SELECT 1 FROM jobs WHERE work=? AND state IN ('pending','running')",w["id"]),
            "BUSY", "当前工作已有待处理测试")
    jid = uid("job")
    c.execute("INSERT INTO jobs VALUES(?,?,?,?,?,'pending','',?,?,?,NULL)",
              (jid, w["id"], w["rev"],now(),a["kind"],call,w["epoch"],origin))
    return {"job_id":jid, "state":"pending", "info":"需要本机用户审查并手动批准固定的容器测试。"}


def archive(c,w):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf,mode="w") as t:
        for name in paths(c,w):
            content = file_at(c,w,relative(name)).encode()
            item = tarfile.TarInfo("src/"+name)
            item.size = len(content)
            item.mode = 0o400
            t.addfile(item,io.BytesIO(content))
            require(buf.tell()<=48*1024*1024, "SIZE","容器测试最多接受 48 MiB 快照")
    return buf.getvalue()


def command(image, name):
    require(IMAGE.fullmatch(image) and re.fullmatch(r"webagy-[a-f0-9]{16}",name),"RUNNER","运行器配置无效")
    return [str(DOCKER), "--host", "npipe:////./pipe/dockerDesktopLinuxEngine", "run", "--rm",
        "--pull=never","--name",name,"--network=none","--read-only","--cap-drop=ALL","--pids-limit=64",
        "--security-opt=no-new-privileges","--user=65534:65534","--cpus=1","--memory=512m","--memory-swap=512m",
        "--tmpfs=/work:rw,noexec,nosuid,nodev,size=128m,mode=1777","--workdir=/work",
        "--log-driver=none","--entrypoint=/usr/local/bin/python","-i",image,"-I","-B","-c",ENTRY]


def execute(image, data):
    name = "webagy-"+secrets.token_hex(8)
    flags = getattr(subprocess,"CREATE_NO_WINDOW",0)
    p = subprocess.Popen(command(image,name),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT,creationflags=flags)
    result = bytearray()

    def collect():
        with p.stdout:
            while chunk := p.stdout.read(4096):
                if len(result)<32000:
                    result.extend(chunk)

    def send():
        try:
            with p.stdin:
                p.stdin.write(data)
        except OSError:
            pass

    output = threading.Thread(target=collect,daemon=True)
    output.start()
    threading.Thread(target=send,daemon=True).start()
    try:
        rc = p.wait(timeout=90)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait(5)
        subprocess.run([str(DOCKER),"--host","npipe:////./pipe/dockerDesktopLinuxEngine","rm","-f",name],
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,creationflags=flags)
        return "failed","超过 90 秒，已请求停止容器。请在 Docker Desktop 核实清理状态。"
    output.join(2)
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", result.decode("utf-8","replace"))[:MAX_REPLY]
    safe_text(text,50_000)
    return ("ok" if rc==0 else "failed"),f"容器退出码 {rc}\n{text}"


def decide_job(store, wid, jid, accept):
    with store.db(True) as c:
        w = work(c,wid)
        j = one(c,"SELECT * FROM jobs WHERE work=? AND id=? AND state='pending'",wid,jid)
        require(j,"JOB","任务已处理或不属于本工作")
        if not accept:
            c.execute("UPDATE jobs SET state='rejected',finished=? WHERE id=?",(now(),jid))
            event(c,w,"reject","拒绝容器测试","未执行")
            return "rejected"
        image = runner(store)
        require(image, "RUNNER","没有可用的本机 Docker Desktop 和固定镜像，不会在宿主机降级执行")
        require(w["rev"]==j["rev"] and (w["epoch"]==j["epoch"] or j["origin"]=="local"), "STALE","工作版本或授权已变化")
        authorized(w,j["origin"],write=True)
        data = archive(c,w)
        c.execute("UPDATE jobs SET state='running' WHERE id=?",(jid,))
        c.execute("INSERT INTO job_runs VALUES(?,?)",(jid,now()))
        event(c,w,"approve_test",image,"已批准此版本的容器测试")

    def run():
        try:
            state,body = execute(image,data)
        except Exception:
            state,body = "failed","运行器未完成或输出包含疑似凭据，已阻止回传。请在本机核查容器状态。"
        with store.db(True) as c:
            c.execute("UPDATE jobs SET state=?,report=?,finished=? WHERE id=? AND state='running'", (state,body,now(),jid))
            event(c,w,"test_result",f"Python unittest · v{w['rev']}","成功" if state=="ok" else "失败", state)

    threading.Thread(target=run,daemon=False).start()
    return "running"
