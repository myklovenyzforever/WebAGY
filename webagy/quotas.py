"""Display-only Gemini Web usage snapshots. Independent of OAuth, work and MCP."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .guard import digest, linked, local_path, require
from .store import js, now

MAX_AGE = 60000
HOUR = 3600000
WINDOWS = (5 * HOUR, 168 * HOUR)
HEADER = {"type", "event", "profile", "seq", "at"}
EVENTS = {"enabled", "paused", "sample", "unreadable"}
PROFILE = re.compile("[0-9a-f]{24}")


def validate(message):
    def valid(condition):
        require(condition, "QUOTA", "用量消息格式不符")

    valid(type(message) is dict and message.get("type") == "quota")
    event = message.get("event")
    valid(type(event) is str and event in EVENTS)
    fields = HEADER | ({"slot", "windows"} if event == "sample" else set())
    valid(message.keys() == fields)
    valid(type(message["profile"]) is str and PROFILE.fullmatch(message["profile"]))
    valid(type(message["seq"]) is int and 0 < message["seq"] < 2**53)
    valid(type(message["at"]) is int and abs(now() - message["at"]) <= MAX_AGE)
    if event == "sample":
        valid(type(message["slot"]) is int and -1 <= message["slot"] <= 999)
        windows = message["windows"]
        valid(type(windows) is list and len(windows) == 2)
        for item, span in zip(windows, WINDOWS):
            valid(type(item) is dict and item.keys() == {"used", "reset"})
            # Store basis points to avoid NaN, infinity and locale-dependent numbers.
            valid(type(item["used"]) is int and 0 <= item["used"] <= 10000)
            end = item["reset"]
            valid(end is None or (type(end) is int and message["at"] - MAX_AGE <= end <= message["at"] + span + 120000))


@contextmanager
def _snapshot(base, write=False):
    base = Path(base)
    path = base / "usage.sqlite3"
    if not write and not path.exists():
        yield None, {}
        return
    base.mkdir(exist_ok=True, parents=True)
    local_path(base)
    for suffix in ("", "-journal", "-shm", "-wal"):
        candidate = path.with_name(path.name + suffix)
        try:
            stat = candidate.lstat()
        except FileNotFoundError:
            continue
        require(not linked(stat) and stat.st_nlink == 1 and candidate.is_file(), "LINK", "用量存储路径不可用")
    db = sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"), uri=True, timeout=3,
                        isolation_level=None)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        if write:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS current (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)")
        if not write and not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='current'").fetchone():
            yield db, {}
            return
        item = db.execute("SELECT body FROM current WHERE id=1").fetchone()
        state = json.loads(item[0]) if item else {}
        yield db, state
        if write:
            db.execute("INSERT OR REPLACE INTO current VALUES(1,?)", (js(state),))
            db.commit()
    finally:
        db.close()


def receive(base, message):
    validate(message)
    event = message["event"]
    profile = digest("usage:" + message["profile"])
    with _snapshot(base, True) as (_, state):
        if state.get("blocked"):
            return {"status": "blocked"}
        if message["at"] <= state.get("discard_before", 0):
            return {"status": "stale"}
        if state.get("profile", profile) != profile:
            # No other profile can clear, replace or publish this installation's reading.
            return {"status": "other-profile"}
        if message["seq"] <= state.get("seq", 0) or message["at"] < state.get("seen", 0):
            return {"status": "stale"}
        if event == "paused":
            state.clear()
            state.update(status="paused", seen=message["at"], discard_before=message["at"])
            return {"status": "paused"}
        if state.get("status") == "paused" and event != "enabled":
            return {"status": "paused"}
        state.update(profile=profile, seq=message["seq"], seen=message["at"])
        if event == "sample":
            if state.get("slot", message["slot"]) != message["slot"]:
                state["status"] = "changed"
                return {"status": "changed"}
            windows = [dict(item) for item in message["windows"]]
            # A still-open page can keep the same percentage and an old clock
            # beyond its deadline. A parser returning no new clock is not a reset.
            for current, old in zip(windows, state.get("windows", [])):
                if (current["reset"] is None and current["used"] == old["used"]
                        and old["reset"] is not None and old["reset"] <= message["at"]):
                    current["reset"] = old["reset"]
            state.update(slot=message["slot"], windows=windows, at=message["at"], status="synced")
        elif event == "unreadable" and state.get("status") != "changed":
            state["status"] = "unreadable"
        elif state.get("status") not in ("changed", "synced", "unreadable"):
            state["status"] = "waiting"
        return {"status": state["status"]}


def read(base):
    with _snapshot(base) as (_, state):
        result = {"status": state.get("status", "empty"), "seen": state.get("seen", 0)}
        if state.get('click'):
            from .quota_click import feedback
            result['refresh']=feedback(state,now())
        if result["status"] == "synced" and "windows" in state:
            result.update(at=state["at"], windows=state["windows"])
        return result


def control(base, action):
    """Only the desktop pipe may block incoming readings or release a source."""
    require(action in ("block", "allow", "forget"), "QUOTA", "未知同步操作")
    with _snapshot(base, True) as (_, state):
        if action == "allow":
            require(state.get("blocked"), "QUOTA", "本机已接收用量")
        blocked = action == "block" or (action == "forget" and state.get("blocked"))
        state.clear()
        state["discard_before"] = now()
        if blocked:
            state.update(blocked=True, status="blocked")
    return read(base)
