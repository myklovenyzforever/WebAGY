"""One-shot, user-initiated quota refresh from the desktop. No navigation targets over IPC."""
import secrets
import win32event
from .guard import DATA,digest,require
from .store import now
from .quotas import PROFILE,_snapshot

WAIT=10000
TIMEOUT=50000
DONE={"sampled","failed","ended","off","window","busy","ambiguous","unexpected",
      "cooldown","timeout","missing","check-source"}


def _event(base,profile):
    # One Windows logon session, one local usage source. No user name/Google ID.
    prefix="Local\\WebAGY.Quota." + ("live." if base==DATA else "smoke.")
    return win32event.OpenEvent(0x0002,False,prefix+profile)


def feedback(state,t):
    item=state.get("click")
    if not item:return None
    status,at=item["status"],item["at"]
    if status in ("waiting","loading") and not 0<=t-at<(WAIT if status=="waiting" else TIMEOUT):
        status="offline" if status=="waiting" else "timeout"
    return {"status":status,"at":at}


def start(base):
    with _snapshot(base,True) as (_,state):
        t=now()
        if state.get("blocked") or state.get("status")=="paused":return {"status":"off"}
        if "slot" not in state or not state.get("profile") or state.get("status") not in ("synced","unreadable"):
            return {"status":"check-source"}
        prior=feedback(state,t)
        if prior and prior["status"] in ("waiting","loading"):return prior
        if prior and 0<=t-prior["at"]<15000:return {"status":"cooldown"}
        try:handle=_event(base,state["profile"])
        except Exception:return {"status":"offline"}
        try:
            state["click"]={"status":"waiting","at":t,"key":secrets.token_hex(12)}
            win32event.SetEvent(handle)
        finally:handle.Close()
        return feedback(state,t)


def handle(base,msg):
    claim=msg["type"]=="claim-refresh"
    fields={"type","profile","slot"} if claim else {"type","profile","key","result"}
    require(set(msg)==fields and type(msg["profile"]) is str and PROFILE.fullmatch(msg["profile"]),
            "QUOTA","用量请求无效")
    if claim:
        require(type(msg["slot"]) is int and -1<=msg["slot"]<=999,"QUOTA","无效的用量来源")
    else:
        require(type(msg["key"]) is str and PROFILE.fullmatch(msg["key"]) and
                type(msg["result"]) is str and msg["result"] in DONE,"QUOTA","刷新回执无效")
    with _snapshot(base,True) as (_,state):
        item=state.get("click")
        if (not item or state.get("profile")!=digest("usage:"+msg["profile"])
            or state.get("blocked") or state.get("status") in ("paused","changed")):
            return {"status":"none"}
        status=feedback(state,now())["status"]
        if claim:
            if status!="waiting" or state.get("slot")!=msg["slot"]:return {"status":"none"}
            item["status"]="loading"
            item["seen"]=state.get("seq",0)
            return {"status":"claimed","key":item["key"]}
        if status!="loading" or not secrets.compare_digest(item["key"],msg["key"]):return {"status":"none"}
        if msg["result"]=="sampled" and not (state.get("status")=="synced" and state.get("seq",0)>item["seen"]
                                            and state.get("at",0)>=item["at"]):
            return {"status":"none"}
        item["status"]=msg["result"]
        return {"status":"accepted"}
