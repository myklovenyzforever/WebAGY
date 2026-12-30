"""Local work identity, immutable versions and a transactional event ledger."""
from __future__ import annotations

import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .guard import DATA, Fault, Snapshot, digest, label, require, relative, safe_text

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
 id TEXT PRIMARY KEY, name TEXT NOT NULL, created INTEGER NOT NULL, stats TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files(
 project TEXT REFERENCES projects ON DELETE CASCADE, path TEXT, body TEXT NOT NULL,
 sha TEXT NOT NULL, PRIMARY KEY(project,path));
CREATE TABLE IF NOT EXISTS works(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects ON DELETE CASCADE,
 title TEXT NOT NULL, created INTEGER NOT NULL, updated INTEGER NOT NULL, seq INTEGER DEFAULT 0,
 rev INTEGER DEFAULT 0, epoch INTEGER DEFAULT 0, access TEXT DEFAULT 'local', mode TEXT DEFAULT 'read', expires INTEGER DEFAULT 0,
 auto_until INTEGER DEFAULT 0, auto_left INTEGER DEFAULT 0, parent TEXT, summary TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS versions(
 work TEXT REFERENCES works ON DELETE CASCADE, rev INTEGER, path TEXT, body TEXT NOT NULL,
 sha TEXT NOT NULL, PRIMARY KEY(work,path,rev));
CREATE TABLE IF NOT EXISTS project_grants(
 work TEXT PRIMARY KEY REFERENCES works ON DELETE CASCADE,
 root TEXT NOT NULL, directory_id TEXT, engine TEXT, family TEXT, initial INTEGER, disk_rev INTEGER,
 baseline_tests INTEGER, epoch INTEGER, closed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS project_history(
 work TEXT REFERENCES works ON DELETE CASCADE, rev INTEGER, previous INTEGER, root TEXT,
 stamp TEXT, PRIMARY KEY(work,rev));
CREATE TABLE IF NOT EXISTS project_entry(
 work TEXT PRIMARY KEY REFERENCES project_grants ON DELETE CASCADE, path TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checkpoints(
 id TEXT PRIMARY KEY, work TEXT REFERENCES works ON DELETE CASCADE, rev INTEGER,
 created INTEGER, note TEXT, UNIQUE(work,rev));
CREATE TABLE IF NOT EXISTS calls(
 id TEXT PRIMARY KEY, work TEXT REFERENCES works ON DELETE CASCADE, seq INTEGER,
 start INTEGER NOT NULL, finish INTEGER, op TEXT NOT NULL, origin TEXT, state TEXT, detail TEXT,
 outcome TEXT, rev INTEGER, request_key TEXT, fingerprint TEXT, replay TEXT,
 UNIQUE(work,seq), UNIQUE(work,request_key));
CREATE TABLE IF NOT EXISTS plans(
 id TEXT PRIMARY KEY, work TEXT REFERENCES works ON DELETE CASCADE, rev INTEGER,
 created INTEGER, reason TEXT, changes TEXT, state TEXT, epoch INTEGER, origin TEXT, applied INTEGER);
CREATE TABLE IF NOT EXISTS plan_checks(
 plan TEXT PRIMARY KEY REFERENCES plans ON DELETE CASCADE, diagnostics TEXT);
CREATE TABLE IF NOT EXISTS artifacts(
 id TEXT PRIMARY KEY, work TEXT REFERENCES works ON DELETE CASCADE, rev INTEGER,
 created INTEGER, title TEXT, body TEXT, kind TEXT);
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, work TEXT REFERENCES works ON DELETE CASCADE, rev INTEGER,
 created INTEGER, kind TEXT, state TEXT, report TEXT, call_id TEXT, epoch INTEGER,
 origin TEXT, finished INTEGER);
CREATE TABLE IF NOT EXISTS job_runs(
 job TEXT PRIMARY KEY REFERENCES jobs ON DELETE CASCADE, started INTEGER);
CREATE TABLE IF NOT EXISTS receipts(
 hash TEXT PRIMARY KEY, work TEXT REFERENCES works ON DELETE CASCADE, expires INTEGER, consumed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS routes(
 route TEXT PRIMARY KEY, work TEXT UNIQUE REFERENCES works ON DELETE CASCADE, linked INTEGER);
CREATE TABLE IF NOT EXISTS flags(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history_bin(
 id TEXT PRIMARY KEY, at INTEGER NOT NULL, body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS hidden_history(
 seq INTEGER NOT NULL, at INTEGER NOT NULL, bin TEXT NOT NULL, PRIMARY KEY(seq,at));
CREATE INDEX IF NOT EXISTS in_history_bin ON hidden_history(bin);
CREATE TABLE IF NOT EXISTS hidden_chats(
 label TEXT PRIMARY KEY, bin TEXT NOT NULL, manual INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS execution_fences(
 intent TEXT PRIMARY KEY, entry TEXT NOT NULL, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS fence_by_entry ON execution_fences(entry);
CREATE TABLE IF NOT EXISTS execution_alias(
 id TEXT PRIMARY KEY, target TEXT NOT NULL, scope TEXT NOT NULL, expires INTEGER NOT NULL,
 request TEXT UNIQUE, fingerprint TEXT, serial INTEGER);
CREATE INDEX IF NOT EXISTS alias_by_target ON execution_alias(target);
CREATE INDEX IF NOT EXISTS alias_by_serial ON execution_alias(serial);
CREATE TABLE IF NOT EXISTS task_paths(
 tag TEXT PRIMARY KEY, scope TEXT NOT NULL, expires INTEGER NOT NULL, root BLOB,
 owner TEXT NOT NULL DEFAULT '', conflict INTEGER NOT NULL DEFAULT 0, question BLOB);
CREATE INDEX IF NOT EXISTS task_by_owner ON task_paths(owner);
CREATE TABLE IF NOT EXISTS task_dispatch(
 serial INTEGER PRIMARY KEY, tag TEXT NOT NULL, via TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS dispatch_by_task ON task_dispatch(tag);
CREATE TABLE IF NOT EXISTS local_starts(
 entry TEXT PRIMARY KEY, launches INTEGER NOT NULL, first_ms INTEGER, last_ms INTEGER);
CREATE TABLE IF NOT EXISTS observed_turns(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, started INTEGER NOT NULL,
 observed INTEGER NOT NULL, ended INTEGER NOT NULL DEFAULT 0, body BLOB);
CREATE INDEX IF NOT EXISTS observed_owner ON observed_turns(owner);
CREATE INDEX IF NOT EXISTS observed_time ON observed_turns(started);
CREATE TABLE IF NOT EXISTS observed_exclusions(
 seq INTEGER NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(seq,at));
CREATE TABLE IF NOT EXISTS dispatch_polls(serial INTEGER PRIMARY KEY,source INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS turn_questions(
 chat TEXT NOT NULL,seq INTEGER NOT NULL,at INTEGER NOT NULL,body BLOB NOT NULL,
 PRIMARY KEY(chat,seq,at));
CREATE TABLE IF NOT EXISTS inbox(
 id TEXT PRIMARY KEY, created INTEGER, reason TEXT, resolved INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS desk_sessions(
 work TEXT PRIMARY KEY REFERENCES works ON DELETE CASCADE, protected BLOB);
CREATE TABLE IF NOT EXISTS watches(
 work TEXT PRIMARY KEY REFERENCES works ON DELETE CASCADE, root TEXT, stamp TEXT, rev INTEGER);
CREATE TABLE IF NOT EXISTS tool_sizes(
 call TEXT PRIMARY KEY REFERENCES calls ON DELETE CASCADE, sent INTEGER, received INTEGER, chars INTEGER);
CREATE TABLE IF NOT EXISTS live_log(
 call TEXT PRIMARY KEY REFERENCES calls ON DELETE CASCADE, body TEXT);
CREATE INDEX IF NOT EXISTS artifact_by_work ON artifacts(work,created);
CREATE INDEX IF NOT EXISTS plans_by_work ON plans(work,created);
CREATE INDEX IF NOT EXISTS jobs_by_work ON jobs(work,created);
CREATE INDEX IF NOT EXISTS calls_timeline ON calls(start,work,seq);
CREATE INDEX IF NOT EXISTS calls_by_source ON calls(origin,start);
CREATE INDEX IF NOT EXISTS jobs_by_call ON jobs(call_id);
PRAGMA user_version=1;
"""


def now():
    return int(time.time() * 1000)


def uid(prefix):
    return prefix + "_" + secrets.token_urlsafe(18)


def js(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def one(c, sql, *args):
    return c.execute(sql, args).fetchone()


def all_rows(c, sql, *args):
    return [dict(x) for x in c.execute(sql, args)]


def flag(c, key, default=""):
    row = one(c, "SELECT value FROM flags WHERE key=?", key)
    return row[0] if row else default


def set_flag(c, key, value):
    c.execute("INSERT OR REPLACE INTO flags(key,value) VALUES (?,?)", (key, str(value)))


def work(c, wid):
    row = one(c, "SELECT * FROM works WHERE id=?", wid)
    require(row, "WORK", "请输入当前对话专属的工作引用，或在本机复制续接语")
    return dict(row)


def version(c, wid, rev):
    r = one(c, "SELECT id FROM checkpoints WHERE work=? AND rev=?", wid, rev)
    require(r, "VERSION", "此版本不属于当前工作")
    return r[0]


def paths(c, w, rev=None):
    rev = w["rev"] if rev is None else rev
    return [r[0] for r in c.execute("""SELECT path FROM files WHERE project=? UNION
             SELECT v.path FROM versions v JOIN
             (SELECT path,MAX(rev) AS r FROM versions WHERE work=? AND rev<=? GROUP BY path) q
             ON v.path=q.path AND v.rev=q.r WHERE v.work=? AND v.sha!='deleted' ORDER BY path""",
             (w["project"], w["id"], rev, w["id"]))]


def file_at(c, w, path, rev=None, *, base=False, missing=False):
    relative(path)
    rev = w["rev"] if rev is None else rev
    row = None if base else one(c, """SELECT body,sha FROM versions WHERE work=? AND path=?
           AND rev<=? ORDER BY rev DESC LIMIT 1""", w["id"], path, rev)
    if row is None:
        row = one(c, "SELECT body,sha FROM files WHERE project=? AND path=?", w["project"], path)
    if row is not None and row["sha"] == "deleted":
        row = None
    if row is None and missing:
        return None
    require(row, "NOT_FOUND", "当前工作版本中没有此文件")
    return row["body"]


def begin(c, w, op, origin, detail="", key=None, fp=None):
    record = uid("call")
    t = now()
    seq = one(c, "UPDATE works SET seq=seq+1,updated=? WHERE id=? RETURNING seq", t, w["id"])[0]
    c.execute("""INSERT INTO calls(id,work,seq,start,op,origin,state,detail,rev,request_key,fingerprint)
        VALUES(?,?,?,?,?,?,'running',?,?,?,?)""",
        (record, w["id"], seq, t, op, origin, detail, w["rev"], key, fp))
    return record


def end(c, record, outcome, state="ok", replay=None):
    c.execute("DELETE FROM live_log WHERE call=?",(record,))
    c.execute("UPDATE calls SET finish=?,state=?,outcome=?,replay=? WHERE id=? AND state='running'",
              (now(), state, outcome[:2048], js(replay) if replay else None, record))


def history(c, wid, before=None):
    fields = """SELECT c.id,c.seq,c.start,c.finish,c.op,c.origin,c.state,c.detail,c.outcome,c.rev,
                s.chars,s.sent,s.received FROM calls c LEFT JOIN tool_sizes s ON s.call=c.id WHERE c.work=?"""
    params = [wid]
    if before is not None:
        require(type(before) is int and 0 < before < 2**63, "HISTORY", "无效的历史位置")
        fields += " AND c.seq<?"
        params.append(before)
    return all_rows(c,fields+" ORDER BY c.seq DESC LIMIT 250",*params)[::-1]


def expire_remote(c, w):
    c.execute("UPDATE plans SET state='expired' WHERE work=? AND state='pending' AND origin!='local'", (w["id"],))
    c.execute("DELETE FROM receipts WHERE work=?", (w["id"],))
    c.execute("UPDATE jobs SET state='expired',finished=? WHERE work=? AND state='pending' AND origin!='local'",
              (now(), w["id"]))


def event(c, w, op, detail, outcome, state="ok"):
    end(c, begin(c, w, op, "local", detail), outcome, state)


def checkpoint(c, wid, rev, note):
    ck = uid("cp")
    c.execute("INSERT INTO checkpoints VALUES(?,?,?,?,?)", (ck, wid, rev, now(), note))
    return ck


def notice(c, why):
    # Do not persist arbitrary caller-provided IDs, messages or unknown inputs.
    c.execute("INSERT INTO inbox(id,created,reason) VALUES(?,?,?)", (uid("info"), now(), why))
    c.execute("DELETE FROM inbox WHERE rowid NOT IN (SELECT rowid FROM inbox ORDER BY rowid DESC LIMIT 100)")


def authorized(w, origin, *, write=False):
    if origin == "local":
        return
    require(origin in ("stdio", "http") and w["access"] == origin and now() < w["expires"],
            "ACCESS", "工作引用无效、权限已撤销或授权已过期，请在 WebAGY 核对")
    if write:
        require(w.get("mode", "review") != "read", "READ_ONLY", "当前为只读授权")


class Store:
    def __init__(self, base=DATA):
        self.base = Path(base)
        self.base.mkdir(parents=True, exist_ok=True)
        self.path = self.base / "webagy.sqlite3"
        with self.db(setup=True) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
        self.reconcile()

    def reconcile(self):
        """Mark abandoned calls uncertain. Never repeat a write on restart."""
        t = now()
        with self.db(True) as c:
            c.execute("""UPDATE calls SET state='unknown',finish=?,outcome='处理进程中断或超时，请先核实'
                         WHERE state='running' AND start<?""", (t,t-900_000))
            c.execute("""UPDATE jobs SET state='unknown',finished=?,report='未确认容器退出，请在本机检查'
                         WHERE state='running' AND COALESCE((SELECT started FROM job_runs WHERE job=jobs.id),
                         created)<?""", (t,t-900_000))
            for table in ("plans","jobs"):
                c.execute(f"""UPDATE {table} SET state='expired'
                          WHERE state='pending' AND origin!='local' AND work IN
                          (SELECT id FROM works WHERE expires<=?)""",(t,))
            c.execute("DELETE FROM live_log WHERE call IN (SELECT id FROM calls WHERE state!='running')")
            c.execute("DELETE FROM receipts WHERE expires<=?", (t,))

    @contextmanager
    def db(self, write=False, setup=False):
        c = sqlite3.connect(self.path, timeout=12, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA trusted_schema=OFF")
            c.execute("PRAGMA secure_delete=ON")
            if not setup:
                c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def publish_snapshot(self, snap: Snapshot, title=None, selected=None):
        names = list(snap.files) if selected is None else selected
        require(isinstance(names, list) and names and all(x in snap.files for x in names)
                and len(names) == len(set(names)), "SELECTION", "请选择快照内的文件")
        pid = uid("proj")
        with self.db(True) as c:
            stats = {"files": len(names), "size": sum(len(snap.files[n].encode()) for n in names),
                     "excluded": dict(snap.excluded)}
            c.execute("INSERT INTO projects VALUES(?,?,?,?)", (pid, label(title or snap.name), now(), js(stats)))
            c.executemany("INSERT INTO files VALUES(?,?,?,?)",
                          ((pid, relative(n), safe_text(snap.files[n]), digest(snap.files[n])) for n in names))
        return pid

    def new_work(self, project, title, parent=None):
        wid = uid("work")
        with self.db(True) as c:
            require(one(c, "SELECT 1 FROM projects WHERE id=?", project), "PROJECT", "项目不存在")
            if parent:
                p = one(c, """SELECT w.project,w.id,cp.rev FROM checkpoints cp JOIN works w
                              ON cp.work=w.id WHERE cp.id=?""", parent)
                require(p and p["project"] == project, "PARENT", "只能从同一项目的检查点分支")
            c.execute("INSERT INTO works(id,project,title,created,updated,parent) VALUES(?,?,?,?,?,?)",
                      (wid, project, label(title, 80), now(), now(), parent))
            if parent:
                c.execute("""INSERT INTO versions SELECT ?,0,v.path,v.body,v.sha FROM versions v JOIN
                           (SELECT path,MAX(rev) AS r FROM versions WHERE work=? AND rev<=? GROUP BY path) q
                           ON v.path=q.path AND v.rev=q.r WHERE v.work=?""", (wid, p["id"], p["rev"], p["id"]))
            checkpoint(c, wid, 0, "从检查点分支" if parent else "导入基线")
        return wid

    def access(self, wid, channel, mode="read", minutes=60, *, checkpoint=None, expected_epoch=None):
        require(channel in ("local", "http", "stdio") and mode in ("read", "review", "auto","loop")
                and minutes in (15, 30, 60, 240, 1440), "SCOPE", "未知权限组合")
        with self.db(True) as c:
            w = work(c, wid)
            if channel != "local" and (checkpoint is not None or expected_epoch is not None):
                require(expected_epoch==w["epoch"] and checkpoint==version(c,wid,w["rev"]),
                        "STALE","版本或权限已改变，请重新打开工作授权")
            if w["mode"]=="project":
                require(channel=="local","SCOPE","请先停止项目开发，再切换到副本模式")
            if mode=="loop":
                from . import loop
                require(channel!="local" and minutes in (15,30) and expected_epoch==w["epoch"],
                        "SCOPE","连续开发需要当前授权版本，时长限定为 15 或 30 分钟")
                loop.check_enable(c,w,checkpoint)
            until = now() + minutes * 60_000 if channel != "local" else 0
            auto = channel != "local" and mode in ("auto","loop")
            tries=loop.LIMIT if mode=="loop" else 12 if auto else 0
            c.execute("""UPDATE works SET epoch=epoch+1,access=?,mode=?,expires=?,auto_until=?,auto_left=?
                         WHERE id=?""", (channel, mode if until else "read", until,
                         min(until, now()+30*60_000) if auto else 0,tries,wid))
            expire_remote(c,w)
            event(c, w, "access", channel, "已收回授权" if not until else
                  {"read":"只读", "review":"逐项审查", "auto":"限时自动应用到副本",
                   "loop":"连续开发 · Python 副本修改和 WASI 单测"}[mode]+f" · {minutes} 分钟")

    def revoke_http(self, expected):
        """A local stop action. Keep the connection, local work and stdio assignments intact."""
        with self.db(True) as c:
            rows=all_rows(c,"SELECT id,rev,epoch FROM works WHERE access='http'")
            require(rows and {r["id"]:r["epoch"] for r in rows}==expected,
                    "STALE","工作权限已变化，请核对列表后再收回")
            for w in rows:
                c.execute("""UPDATE works SET epoch=epoch+1,access='local',mode='read',
                             expires=0,auto_until=0,auto_left=0 WHERE id=?""",(w["id"],))
                expire_remote(c,w)
                event(c,w,"access","HTTP MCP","已从本机统一收回工作授权")
            return len(rows)

    def delete_project(self, pid, expected):
        with self.db(True) as c:
            row = one(c, "SELECT name FROM projects WHERE id=?", pid)
            require(row and row[0] == expected, "CONFIRM", "项目名称不匹配")
            for table in ("jobs","calls"):
                require(not one(c, f"""SELECT 1 FROM {table} j JOIN works w ON j.work=w.id
                        WHERE w.project=? AND j.state='running'""", pid), "RUNNING", "请等待运行中的任务完成")
            c.execute("DELETE FROM projects WHERE id=?", (pid,))

    def rename(self, wid, title):
        with self.db(True) as c:
            work(c, wid)
            c.execute("UPDATE works SET title=? WHERE id=?", (label(title, 80), wid))

    def state(self, wid=None):
        with self.db() as c:
            projects = all_rows(c, "SELECT * FROM projects ORDER BY created DESC")
            for p in projects:
                p["stats"] = json.loads(p["stats"])
            works = all_rows(c, """SELECT w.*,cp.id checkpoint_ref, r.linked,
                (SELECT closed FROM project_grants WHERE work=w.id) direct_closed,
                (SELECT COUNT(*) FROM plans WHERE work=w.id AND state='pending') +
                (SELECT COUNT(*) FROM jobs WHERE work=w.id AND state='pending') pending,
                (SELECT COUNT(*) FROM calls WHERE work=w.id AND state='running') +
                (SELECT COUNT(*) FROM jobs WHERE work=w.id AND state='running') running
                FROM works w JOIN checkpoints cp ON cp.work=w.id AND cp.rev=w.rev
                LEFT JOIN routes r ON r.work=w.id ORDER BY w.updated DESC,w.rowid DESC""")
            active = flag(c, "route")
            pair = one(c, "SELECT work FROM routes WHERE route=?", active)
            data = {"projects": projects, "works": works,
                    "inbox": all_rows(c, "SELECT * FROM inbox WHERE resolved=0 ORDER BY created DESC"),
                    "follow": flag(c, "follow") == "1", "route": active, "browser_seen": int(flag(c, "browser_seen", "0")),
                    "route_work": pair[0] if pair else None, "nickname": flag(c, "nickname", "本机用户"),
                    "route_tick": flag(c, "route_tick"), "demo_project":flag(c,"demo_project"),
                    "loop_example":flag(c,"loop_example"), "mcp_trial":flag(c,"mcp_trial"), "now": now()}
            if wid:
                data["direct"]=one(c,"""SELECT g.root,g.engine,g.disk_rev,g.initial,g.closed,
                   (SELECT path FROM project_entry e WHERE e.work=g.work) entry,
                   (SELECT previous FROM project_history h WHERE h.work=g.work AND h.rev=g.disk_rev) previous
                   FROM project_grants g WHERE g.work=?""",wid)
                if data["direct"]:data["direct"]=dict(data["direct"])
            if wid and any(w["id"] == wid for w in works):
                w = work(c, wid)
                data.update(calls=history(c,wid),
                    plans=all_rows(c, """SELECT p.id,p.rev,p.created,p.reason,p.state,p.origin,p.applied,d.diagnostics
                         FROM plans p LEFT JOIN plan_checks d ON d.plan=p.id
                         WHERE p.work=? ORDER BY p.rowid DESC LIMIT 100""", wid),
                    jobs=all_rows(c, "SELECT * FROM jobs WHERE work=? ORDER BY rowid DESC LIMIT 100", wid),
                    artifacts=all_rows(c, """SELECT id,rev,created,title,kind FROM artifacts
                         WHERE work=? ORDER BY rowid DESC LIMIT 150""", wid),
                    versions=all_rows(c, "SELECT * FROM checkpoints WHERE work=? ORDER BY rev DESC LIMIT 100", wid),
                    files=paths(c, w))
            return data
