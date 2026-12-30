"""Strict Native Messaging boundary. No tool invocation, file access API or authority grants."""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

from .guard import DATA, ROOT, Fault, digest, require
from .store import Store, flag, js, notice, now, one, set_flag, uid, work

ORIGIN = "chrome-extension://lnljodmjeadbmcjnfohncfmhbmeimgjg/"
KEY = re.compile("[0-9a-f]{64}")
TICKET = re.compile("pair_[A-Za-z0-9_-]{24}")
MAX_FRAME = 2048
MAX_SIDEBAR = 128 * 1024


def connect(c, route, wid):
    require(KEY.fullmatch(route), "ROUTE","未检测到有效对话地址")
    work(c,wid)
    old = one(c,"SELECT work FROM routes WHERE route=?",route)
    other = one(c,"SELECT route FROM routes WHERE work=?",wid)
    if (old and old[0]!=wid) or (other and other[0]!=route):
        notice(c,"对话关联与本机记录冲突，未覆盖原关联")
        return "conflict"
    if not old:
        c.execute("INSERT INTO routes VALUES(?,?,?)",(route,wid,now()))
    set_flag(c,"route_tick",uid("tick"))
    return "paired"


def local_pair(store, wid, route):
    with store.db(True) as c:
        require(route and route==flag(c,"route") and now()-int(flag(c,"browser_seen","0"))<300_000,
                "ROUTE","页面已变动或过期，请返回 Gemini 页后重试")
        return connect(c,route,wid)


def detach(store,wid):
    with store.db(True) as c:
        c.execute("DELETE FROM routes WHERE work=?",(wid,))
        c.execute("DELETE FROM receipts WHERE work=?",(wid,))
        set_flag(c,"route_tick",uid("tick"))


def handle(store,msg):
    require(type(msg) is dict,"MESSAGE","消息无效")
    kind = msg.get("type")
    if kind == "mirror-status":
        from .chat_mirror import status
        return status(store,msg)
    if kind == "sidebar":
        from .chat_mirror import receive
        return receive(store, msg)
    if kind == "quota":
        from .quotas import receive
        return receive(store.base, msg)
    if msg == {"type":"ping"}:
        return {"status":"ready"}
    schemas = {"view":{"type","route","seq","profile","at"},
               "pair":{"type","route","ticket","profile","seq","at"}}
    require(type(kind) is str and kind in schemas and set(msg)==schemas[kind],"MESSAGE","消息无效")
    route = msg["route"]
    require(type(route) is str and (KEY.fullmatch(route) or (not route and kind=="view"))
            and type(msg["profile"]) is str and re.fullmatch("[a-f0-9]{24}",msg["profile"])
            and type(msg["seq"]) is int and 0<msg["seq"]<2**53 and type(msg["at"]) is int
            and abs(now()-msg["at"])<60_000, "ROUTE","消息无效或已过期")
    with store.db(True) as c:
        key = "seq:"+msg["profile"]
        if msg["seq"]<=int(flag(c,key,"0")) or int(flag(c,"route_at","0"))>msg["at"]:
            return {"status":"stale"}
        set_flag(c,key,msg["seq"])
        set_flag(c,"route_at",msg["at"])
        if kind=="pair":
            ticket = msg["ticket"]
            require(type(ticket) is str and TICKET.fullmatch(ticket),"TICKET","格式错误")
            r = one(c,"SELECT * FROM receipts WHERE hash=? AND consumed=0 AND expires>?",digest(ticket),now())
            if not r:
                return {"status":"invalid"}
            c.execute("UPDATE receipts SET consumed=1 WHERE hash=?",(digest(ticket),))
            status = connect(c,route,r["work"])
            if status=="conflict":
                return {"status":status}
        else:
            status = "seen" if route else "clear"
        if flag(c,"route")!=route:
            set_flag(c,"route_tick",uid("tick"))
        set_flag(c,"route",route)
        set_flag(c,"browser_seen",now())
        return {"status":status}


def read_frame(stream):
    header = stream.read(4)
    if not header:
        return None
    require(len(header)==4,"FRAME","消息不完整")
    n = struct.unpack("<I",header)[0]
    require(0<n<=MAX_SIDEBAR,"FRAME","消息过长")
    data = stream.read(n)
    require(len(data)==n,"FRAME","消息不完整")
    msg=json.loads(data.decode("utf-8"))
    require(n<=MAX_FRAME or (type(msg) is dict and msg.get("type")=="sidebar"),"FRAME","消息过长")
    return msg


def encode_frame(data):
    payload = js(data).encode()
    return struct.pack("<I",len(payload))+payload


def main():
    if len(sys.argv)<2 or sys.argv[1]!=ORIGIN:
        return 2
    base = DATA
    if len(sys.argv)==4 and sys.argv[2]=="--test-data":
        base = Path(sys.argv[3]).resolve()
        if not (ROOT/"out").resolve() in base.parents:
            return 3
    try:
        msg = read_frame(sys.stdin.buffer)
        if msg is None:
            return 0
        # Quota-only installs have no reason to open the work database.
        if msg == {"type":"ping"}:
            answer = {"status":"ready"}
        elif type(msg) is dict and msg.get("type") in ("claim-refresh","finish-refresh"):
            from .quota_click import handle as click
            answer=click(base,msg)
        elif type(msg) is dict and msg.get("type") == "quota":
            from .quotas import receive
            answer = receive(base, msg)
        else:
            answer = handle(Store(base),msg)
    except Exception:
        answer = {"status":"invalid"}
    sys.stdout.buffer.write(encode_frame(answer))
    sys.stdout.buffer.flush()
    return 0


if __name__=="__main__":
    raise SystemExit(main())
