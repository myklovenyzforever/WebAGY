"""Reversible copy-only, multi-file edits with an exact base checkpoint."""
import difflib
import json

from .guard import digest, label, relative, require, safe_text
from .store import authorized, checkpoint, event, js, now, one, paths, uid, version, work, file_at


def diff_entry(name, old, new):
    a, b = (old or "").splitlines(True), (new or "").splitlines(True)
    raw = difflib.unified_diff(a, b, "a/" + name if old is not None else "/dev/null",
                              "b/" + name if new is not None else "/dev/null", n=3)
    result, plus, minus = [], 0, 0
    for i, line in enumerate(raw):
        if i > 1:
            plus += line.startswith("+")
            minus += line.startswith("-")
        result.append(line)
        if not line.endswith("\n"):
            result.append("\n\\ No newline at end of file\n")
    return {"path": name, "added": plus, "removed": minus, "diff": "".join(result),
            "old": old, "new": new}


def diff_set(c, w, plan=None, *, rev=None):
    rev = w["rev"] if rev is None else rev
    if plan:
        row = one(c, "SELECT * FROM plans WHERE work=? AND id=?", w["id"], plan)
        require(row, "PLAN", "找不到当前工作的提案")
        changed = json.loads(row["changes"])
        return [diff_entry(k, file_at(c, w, k, row["rev"], missing=True), v) for k, v in changed.items()]
    names = [r[0] for r in c.execute("SELECT DISTINCT path FROM versions WHERE work=? AND rev<=? ORDER BY path",
                                     (w["id"], rev))]
    result = []
    for name in names:
        old = file_at(c, w, name, base=True, missing=True)
        new = file_at(c, w, name, rev, missing=True)
        if old != new:
            result.append(diff_entry(name, old, new))
    return result


def prepare(c, w, edits):
    require(type(edits) is list and 0 < len(edits) <= 12, "EDIT_SIZE", "需要 1–12 项精确替换")
    available = {p.casefold():p for p in paths(c, w)}
    changes = {}
    for edit in edits:
        require(isinstance(edit, dict) and {"path", "old", "new"} <= edit.keys()
                and edit.keys() <= {"path", "old", "new"}, "EDIT", "请填写 path、old、new")
        name = relative(edit["path"])
        require(not name.casefold().endswith(".pdf.txt"), "SOURCE", "文献提取文本不可编辑")
        before, after = safe_text(edit["old"], 80_000), safe_text(edit["new"], 80_000)
        require(before != after, "NO_CHANGE", "新旧内容相同")
        cur = changes[name] if name in changes else file_at(c, w, name, missing=True)
        if before == "":
            folded = name.casefold()
            require(cur is None and folded not in available and
                    not any(p.startswith(folded + "/") or folded.startswith(p + "/") for p in available),
                    "EXISTS", "空 old 只能用于创建全新文件")
            updated = after
            available[folded] = name
        else:
            require(cur is not None and cur.count(before) == 1,
                    "CONTEXT", "原文未找到或匹配多处，请读取该版本并补充上下文")
            updated = cur.replace(before, after, 1)
        require(len(updated.splitlines()) <= 18_000, "SIZE", "单个可编辑文件最多 18000 行")
        changes[name] = safe_text(updated)
    require(sum(len(v.encode()) for v in changes.values()) <= 1024*1024, "PATCH_SIZE", "本次变更过大")
    return changes


def propose(c, w, origin, edits, reason, inspection=None, *, tested=False):
    authorized(w, origin, write=True)
    reason=label(reason,200)
    changes=prepare(c,w,edits)
    require(one(c, "SELECT COUNT(*) FROM plans WHERE work=? AND state='pending'", w["id"])[0] < 20,
            "QUEUE", "请先处理待审查变更")
    pid = uid("plan")
    c.execute("INSERT INTO plans VALUES(?,?,?,?,?,?,?,?,?,NULL)",
              (pid, w["id"], w["rev"], now(), reason, js(changes), "pending", w["epoch"], origin))
    auto = origin != "local" and w["mode"] == "auto" and w["auto_left"] > 0 and w["auto_until"] > now()
    syntax_ok=not inspection or inspection["passed"]==inspection["total"]
    if origin!="local" and w["mode"]=="loop":
        require(tested and inspection and syntax_ok and w["auto_until"]>now(),"TEST_REQUIRED",
                "当前授权需要通过语法检查并完成隔离单测")
        # This session reserved its attempt before launching the worker.
        return apply(c,w,pid,manual=False)
    if auto and syntax_ok:
        c.execute("UPDATE works SET auto_left=auto_left-1 WHERE id=?", (w["id"],))
        return apply(c, w, pid, manual=False)
    return {"plan_id": pid, "state": "pending", "paths": list(changes),"requires_syntax_review":not syntax_ok}


def commit(c, w, changes, note, *, direct=False):
    require(direct or w["mode"]!="project","PROJECT","请先停止项目开发，再单独修改副本")
    rev = w["rev"] + 1
    for name, value in changes.items():
        c.execute("INSERT INTO versions VALUES(?,?,?,?,?)",
                  (w["id"], rev, name, value or "", "deleted" if value is None else digest(value)))
    c.execute("UPDATE works SET rev=?,updated=? WHERE id=? AND rev=?", (rev, now(), w["id"], w["rev"]))
    c.execute("UPDATE plans SET state='stale' WHERE work=? AND rev<? AND state='pending'", (w["id"], rev))
    c.execute("UPDATE jobs SET state='stale',finished=? WHERE work=? AND rev<? AND state='pending'", (now(), w["id"], rev))
    return checkpoint(c, w["id"], rev, note)


def apply(c, w, pid, *, manual):
    row = one(c, "SELECT * FROM plans WHERE work=? AND id=?", w["id"], pid)
    require(row and row["state"] == "pending" and row["rev"] == w["rev"], "STALE", "提案已处理或基线已改变")
    if row["origin"] != "local":
        require(row["epoch"] == w["epoch"], "REVOKED", "授权已变化，请重新提交")
        authorized(w, row["origin"], write=True)
    changes = json.loads(row["changes"])
    c.execute("UPDATE plans SET state='applied',applied=? WHERE id=?", (w["rev"]+1, pid))
    cp = commit(c, w, changes, row["reason"])
    if manual:
        event(c, w, "apply", row["reason"], f"副本 v{w['rev']+1} · {len(changes)} 个文件")
    return {"plan_id": pid, "state": "applied", "paths": list(changes), "checkpoint_ref": cp, "rev": w["rev"]+1}


def decide(store, wid, pid, accept):
    with store.db(True) as c:
        w = work(c, wid)
        if accept:
            return apply(c, w, pid, manual=True)
        r = c.execute("UPDATE plans SET state='rejected' WHERE id=? AND work=? AND state='pending'", (pid, wid))
        require(r.rowcount, "STALE", "提案已处理")
        event(c, w, "reject", "拒绝了提案", "未修改副本")
        return {"state": "rejected"}


def restore(store, wid, current, target):
    with store.db(True) as c:
        w = work(c, wid)
        require(version(c, wid, w["rev"]) == current, "STALE", "回退前版本已经变化")
        row = one(c, "SELECT rev FROM checkpoints WHERE work=? AND id=?", wid, target)
        require(row and row[0] < w["rev"], "TARGET", "请选择本对话较早的检查点")
        names = [a[0] for a in c.execute("SELECT DISTINCT path FROM versions WHERE work=? AND rev>?", (wid, row[0]))]
        changes = {k: file_at(c, w, k, row[0], missing=True) for k in names}
        cp = commit(c, w, changes, f"恢复至 v{row[0]}")
        event(c, w, "restore", f"恢复 v{row[0]}", f"新检查点 v{w['rev']+1}")
        return cp
