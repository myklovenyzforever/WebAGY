"""Display-only v4 receipts. A receipt never conveys any authority or input data."""
from __future__ import annotations

import contextvars
import re
import secrets
from .guard import digest
from .store import now,one

RAISED = 1 << 40  # local-only display sequence for requests with no new disk operation
TOKEN = re.compile(r"wa_[0-9a-f]{20}")
LIMIT = 1024
IN_FLIGHT = contextvars.ContextVar("webagy_receipt", default=None)
TABLE = """CREATE TABLE IF NOT EXISTS bridge_calls(
  serial INTEGER PRIMARY KEY AUTOINCREMENT, receipt TEXT NOT NULL UNIQUE,
  parent INTEGER, scope TEXT NOT NULL, at INTEGER NOT NULL, name TEXT NOT NULL,
  outcome TEXT NOT NULL, disk TEXT UNIQUE, sealed INTEGER NOT NULL DEFAULT 0)"""


def available(c):
    return bool(one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='bridge_calls'"))


def note_journal(entry):
    # asyncio.to_thread copies context, so record into this call's own mutable box.
    box=IN_FLIGHT.get()
    if box is not None:
        box["disk"]=entry


def record(store, family, name, start, previous, box, outcome):
    """Record one dispatched request, including rejected requests, retries and polls.

    Only a valid local predecessor in this grant can extend an unclaimed path.
    Never infer an edge from time, device, request key, project, or foreground tab.
    """
    if not family:return None
    scope=digest("webagy-receipt-v1|"+family)
    receipt="wa_"+secrets.token_hex(10)
    with store.db(True) as c:
        c.execute(TABLE)
        parent=None
        if isinstance(previous,str) and TOKEN.fullmatch(previous):
            row=one(c,"SELECT serial FROM bridge_calls WHERE receipt=? AND scope=? AND sealed=0",previous,scope)
            if row:
                prior=one(c,"SELECT tag FROM task_dispatch WHERE serial=?",row[0])
                if prior and not box.get("task"):
                    from .task_paths import NO_ROOT
                    if name in NO_ROOT:box.update(task=prior[0],task_via="chain")
                if not prior or (box.get("task") and prior[0]==box["task"]):
                    parent=row[0]
        disk=box.get("disk")
        if disk and not one(c,"SELECT 1 FROM disk_ops WHERE id=?",disk):disk=None
        row=c.execute("""INSERT INTO bridge_calls(receipt,parent,scope,at,name,outcome,disk)
                     VALUES(?,?,?,?,?,?,?)""",(receipt,parent,scope,start,name,outcome,disk))
        if box.get("poll_of") and name=="get_development_result":
            c.execute("""INSERT INTO dispatch_polls(serial,source) SELECT ?,serial FROM bridge_calls
                        WHERE serial=? AND scope=? AND name!='removed'""",(row.lastrowid,box["poll_of"],scope))
        if box.get("alias"):
            c.execute("UPDATE execution_alias SET serial=? WHERE id=? AND serial IS NULL",
                      (row.lastrowid,box["alias"]))
        from .task_paths import record as task_record
        task_record(c,row.lastrowid,box,parent,name)
    return {"webagy_receipt":receipt,"linked_previous":bool(parent)}


def standalone(c,after):
    """One row per dispatch without a separate disk journal entry. No request or result payloads."""
    if not available(c):return []
    return c.execute("""SELECT serial,at,name,outcome FROM bridge_calls
                        WHERE serial>? AND disk IS NULL ORDER BY serial""",(after,)).fetchall()


def lookup(c,ids):
    """Expand only explicit receipt edges, stopping on gaps, cycles, or scope changes."""
    found={}
    aliases={}
    entries=[key for key in ids if key.startswith("entry_")]
    if entries and one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='disk_ops'"):
        sql="SELECT id,rowid,at FROM disk_ops WHERE op<>'undo' AND id IN ("+",".join("?"*len(entries))+")"
        for key,n,t in c.execute(sql,entries):found[key]={(n,t)}
        if available(c) and one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='execution_alias'"):
            # Only the duplicate's own receipt. Following target here would mix conversations.
            sql="""SELECT a.id,b.serial,b.at,b.receipt FROM execution_alias a JOIN bridge_calls b ON b.serial=a.serial
                   WHERE b.name!='removed' AND a.id IN ("""+",".join("?"*len(entries))+")"
            for key,n,t,receipt in c.execute(sql,entries):
                found[key]={(RAISED+n,t)}
                aliases[key]=receipt
        if available(c):
            sql="SELECT disk,receipt FROM bridge_calls WHERE name!='removed' AND disk IN ("+",".join("?"*len(entries))+")"
            for key,receipt in c.execute(sql,entries):aliases[key]=receipt
    # An operation_id returned by exactly this dispatch is an equally useful
    # endpoint, even when the model left the wa_ receipt out of its reply.
    keys=list({key for key in ids if TOKEN.fullmatch(key)}|set(aliases.values()))
    if not keys or not available(c):return found
    select="""SELECT b.serial,b.receipt,b.parent,b.scope,b.at,b.disk,d.rowid,d.at
              FROM bridge_calls b LEFT JOIN disk_ops d ON b.disk=d.id WHERE """
    cache={}
    for r in c.execute(select+"b.receipt IN ("+",".join("?"*len(keys))+")",keys):
        cache[r[0]]=r
    to_seal=set()
    for head in list(cache.values()):
        path=set()
        node=head
        while node and len(path)<LIMIT and node[3]==head[3]:
            serial,_,parent,_,at,disk,seq,dt=node
            if disk and not seq:break
            path.add((seq,dt) if disk else (RAISED+serial,at))
            to_seal.add(serial)
            if not parent or parent>=serial:break
            if parent not in cache:cache[parent]=one(c,select+"b.serial=?",parent)
            node=cache[parent]
        if path:found[head[1]]=path
    c.executemany("UPDATE bridge_calls SET sealed=1 WHERE serial=? AND sealed=0",((i,) for i in to_seal))
    for key,receipt in aliases.items():
        if receipt in found:found[key]=found[receipt]
    return {key:found[key] for key in ids if key in found}
