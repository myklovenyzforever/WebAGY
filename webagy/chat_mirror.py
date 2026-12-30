"""A replace-only, local projection of the rendered Gemini sidebar.

A conversation is a display filter, never a permission or a tool argument.
Explicit receipts take precedence over reversible desktop-only hints.
"""
from __future__ import annotations
import re
from .computer import protect,unprotect
from .guard import DATA,Fault,require,label
from . import turn_trace,task_paths,observed as activity
from .store import now,one

ROUTE=re.compile("[a-f0-9]{64}")
OP=re.compile(r"entry_[a-zA-Z0-9_-]{24}")
LIMIT=160
RECEIPTS=320
FIELDS={"type","profile","seq","at","items","active","receipts"}
TABLE="""CREATE TABLE IF NOT EXISTS chat_mirror(
 id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, body BLOB NOT NULL)"""


def _valid(key):
    return type(key) is str and bool(ROUTE.fullmatch(key))


def load(c):
    if one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_mirror'"):
        row=one(c,"SELECT revision,body FROM chat_mirror WHERE id=1")
        if row:return row[0],unprotect(row[1])
    return 0,{"chats":[],"active":"","at":0,"seq":0,"profile":""}


def _save(c,rev,data):
    c.execute(TABLE)
    c.execute("INSERT OR REPLACE INTO chat_mirror VALUES(1,?,?)",(rev+1,protect(data)))


def clear(store):
    # Local UI only. Neither browser messages nor MCP can delete disk_ops or grant access.
    with store.db(True) as c:
        c.execute(TABLE)
        c.execute("DELETE FROM chat_mirror WHERE id=1")
        c.execute("DELETE FROM turn_questions")
        task_paths.clear(c)
        activity.clean(c,all_data=True)
        from . import history_bin
        if history_bin.exists(c):
            c.execute("DELETE FROM hidden_chats WHERE bin=''")
    return True


def _parse(msg):
    require(type(msg) is dict and set(msg)-{"observation"} in (FIELDS,FIELDS|{'turns','partial'},FIELDS|{'turns','partial','questions'}) and msg["type"]=="sidebar"
            and _valid(msg["profile"]) and type(msg["at"]) is int and abs(now()-msg["at"])<60_000
            and type(msg["seq"]) is int and 0<msg["seq"]<2**53,
            "MIRROR","无效的列表来源或已过期")
    a=msg["active"]
    if "observation" in msg:
        activity.validate(msg["observation"],msg["at"])
        require(bool(a) and "turns" in msg,"MIRROR","需已保存的对话")
    ids=msg["receipts"]
    require((a=="" or _valid(a)) and type(ids) is list and len(ids)<=RECEIPTS
            and all(type(i) is str and (OP.fullmatch(i) or turn_trace.TOKEN.fullmatch(i)
                    or "turns" in msg and task_paths.MARK.fullmatch(i)) for i in ids)
            and len(set(ids))==len(ids) and (not ids or a),"MIRROR","操作编号格式无效")
    if "turns" in msg:
        groups=msg["turns"]
        require(type(msg["partial"]) is bool and (not msg["partial"] or a)
                and type(groups) is list and len(groups)<=RECEIPTS,"MIRROR","轮次来源无效")
        seen=set()
        total=0
        for g in groups:
            require(type(g) is list and 0<len(g)<=RECEIPTS and
                    all(type(n) is int and 0<=n<len(ids) for n in g) and len(set(g))==len(g),
                    "MIRROR","轮次编号无效")
            seen.update(g)
            total+=len(g)
        require(len(seen)==len(ids) and total<=2*RECEIPTS,"MIRROR","轮次超出范围")
        if "observation" in msg:
            require(msg["observation"]["anchor"]<len(groups),"MIRROR","轮次来源不符")
        if "questions" in msg:
            questions=msg["questions"]
            require(type(questions) is list and len(questions)==len(groups) and
                    all(type(s) is str and len(s)<=1600 for s in questions) and
                    sum(len(s.encode("utf8","replace")) for s in questions)<=34000,
                    "MIRROR","发起问题数量或长度无效")
    items=msg["items"]
    if items is None:
        require(bool(a) and (bool(ids) or "observation" in msg),"MIRROR","缺少当前对话")
        return None
    require(type(items) is list and len(items)<=LIMIT,"MIRROR","侧栏条目数量无效")
    out={}
    for row in items:
        require(type(row) is list and len(row)==2 and _valid(row[0]) and row[0] not in out
                and type(row[1]) is str and 0<len(row[1])<=120,"MIRROR","侧栏条目无效")
        try:title=label(row[1],120)
        except Fault:title="已隐藏敏感标题"
        out[row[0]]=title
    require(not a or a in out,"MIRROR","当前页面与侧栏不一致")
    return out


def pairs(rows):
    return {tuple(v) for v in rows}


def safe_question(text):
    if not text:return ""
    from .drive_paths import protect_text
    try:
        body=protect_text(label(re.sub(r"(?i)\bWAG-[0-9a-f]{20}:/*","[任务路径]/",text),1600))
        if re.search(r"(?i)(?:\b(?:wa_[a-f0-9]{20}|entry_[a-z0-9_-]{24})\b|[?&](?:code|token|state|key)=)",body):
            return ""
        return body
    except Fault:return ""


def _save_questions(c,key,target,incoming,texts,blocked):
    """Only bind prompt text to a unique, confirmed reply. Never infer from order alone."""
    denied=blocked|pairs(target.get("unclear",[]))
    valid=set().union(*(pairs(g) for g in target.get("turns",[])))-denied
    for group,text in zip(incoming,texts):
        refs=group&valid
        if not refs or not text:continue
        body=safe_question(text)
        if not body:continue
        # First observation wins. An edited/stale browser document must never
        # silently replace the question associated with a previous operation.
        saved=protect(body)
        c.executemany("INSERT OR IGNORE INTO turn_questions VALUES(?,?,?,?)",((key,n,t,saved) for n,t in refs))


def questions(c,key,rounds,rows):
    """Local desktop only. No question is returned on a conflict or mismatched timestamp."""
    from .history_bin import label as scope
    if not rounds or not one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='turn_questions'"):return {}
    _,mirror=load(c)
    mirror=task_paths.project(c,mirror)
    chat=next((v for v in mirror["chats"] if "c"+v["route"][:32]==key),None)
    if not chat or not mirror["profile"]:return {}
    name=scope(mirror["profile"],chat["route"])
    slots={seq:i for i,group in enumerate(rounds,1) for seq in group}
    result=task_paths.question_map(c,name,{tag:slots[n] for n,tag in chat.get("task_refs",{}).items() if n in slots})
    cache={}
    for seq,at,data in c.execute("SELECT seq,at,body FROM turn_questions WHERE chat=?",(name,)):
        if seq not in slots or seq not in rows or rows[seq]["at"]!=at:continue
        if data not in cache:
            try:cache[data]=unprotect(data)
            except Exception:continue
        i=slots[seq]
        text=cache[data]
        if type(text) is str and len(text)<=1600:
            result[i]=text if result.get(i,text)==text else ""
    return {k:v for k,v in result.items() if v}


def _merge_rounds(chat,incoming):
    """The same rendered response may stream or be mounted again after a reload.
    Merge by shared, unambiguous receipts only. Never by title, order or time.
    """
    old=[pairs(g) for g in chat.get("turns",[])]
    unclear=pairs(chat.get("unclear",[]))
    seen=set()
    for g in incoming:
        unclear.update(seen & g)
        seen.update(g)
    clean=[g-unclear for g in incoming if g-unclear]
    # If one rendering joins two previously separate responses, or vice versa,
    # withhold their shared IDs from turn assignment instead of guessing.
    for first,other in ((old,clean),(clean,old)):
        for group in first:
            overlap=[g&group for g in other if g&group]
            if len(overlap)>1:
                for hit in overlap:unclear.update(hit)
    result=[g-unclear for g in old if g-unclear]
    for group in clean:
        group=group-unclear
        if not group:continue
        base=next((g for g in result if g&group),None)
        if base is None:result.append(group)
        else:base.update(group)
    allowed=pairs(chat["refs"])
    chat["turns"]=[sorted(g&allowed) for g in result if g&allowed]
    chat["unclear"]=sorted(unclear&allowed)


def receive(store,msg,*,bootstrap=False):
    items=_parse(msg)
    with store.db(True) as c:
        rev,old=load(c)
        if bootstrap:
            require(store.base.resolve()!=DATA and rev==0 and items is not None and len(items)==1,
                    "MIRROR","只允许临时验收库创建补录样本")
        if old["profile"] and old["profile"]!=msg["profile"]:return {"status":"other-profile"}
        if msg["seq"]<=old["seq"] or msg["at"]<old["at"]:return {"status":"stale"}
        # A browser snapshot cannot certify any previous manual import.
        previous={x["route"]:x for x in old["chats"]} if old["profile"] else {}
        active=msg["active"]
        partial=msg.get("partial",False) or items is None
        if items is None and active not in previous:
            # When navigation is collapsed, a verified task can supply its own
            # display placeholder. Never invent titles for unknown task paths.
            if (bootstrap or not msg.get("partial") or len(previous)>=LIMIT or
                    ("observation" not in msg and (not all(task_paths.MARK.fullmatch(k) for k in msg["receipts"]) or
                    not any(one(c,"SELECT 1 FROM task_paths WHERE tag=? AND conflict=0 AND (owner!='' OR (expires>? AND root IS NOT NULL))",
                                task_paths.tag_of(k),now()) for k in msg["receipts"])))):
                return {"status":"need-sidebar"}
            items={active:"WebAGY · 待同步标题" if "observation" in msg else "任务对话 · 待同步标题"}
        if partial:
            items={**(items or {}),**{k:x["title"] for k,x in previous.items() if k not in (items or {})}}
        from . import history_bin
        blocked=pairs(old.get("blocked",[]))
        ids=msg["receipts"]
        markers=[k for k in ids if task_paths.MARK.fullmatch(k)]
        if active and markers and not bootstrap:
            texts={ids[i]:text for g,text in zip(msg.get("turns",[]),msg.get("questions",[])) for i in g}
            task_paths.claim(c,history_bin.label(msg["profile"],active),markers,texts)
        matches=turn_trace.lookup(c,ids) if active and ids else {}
        # Detect collisions before retiring a missing chat, even if it disappears
        # in the exact snapshot where another conversation cites its receipt.
        cited=set().union(*matches.values())
        for key,other in previous.items():
            if key!=active:blocked.update(cited & pairs(other["refs"]))
        reported=set(k for k,_ in (msg["items"] or []))
        items,active=history_bin.reconcile(c,msg["profile"],previous,items,active,partial,blocked,old.get("separated",[]))
        chats={k:{**previous.get(k,{"refs":[]}),"route":k,"title":title}
               for k,title in list(items.items())[:LIMIT]}
        for key in reported:
            if key in chats:chats[key].pop("restored",None)
        incoming=[]
        if active and ids:
            unavailable=history_bin.hidden(c)
            matches={k:g-unavailable for k,g in matches.items()}
            found=set().union(*matches.values())
            target=chats[active]
            target["refs"]=sorted(pairs(target["refs"])|found,key=lambda x:(x[1],x[0]))[-8192:]
            if "turns" in msg:
                incoming=[set().union(*(matches.get(ids[i],set()) for i in g)) for g in msg["turns"]]
                _merge_rounds(target,incoming)
                if msg.get("questions") and not bootstrap:
                    _save_questions(c,history_bin.label(msg["profile"],active),target,incoming,msg["questions"],blocked)
        if active and "observation" in msg and not bootstrap:
            activity.accept(c,history_bin.label(msg["profile"],active),msg["observation"],incoming,msg["at"])
        # Persist the ambiguity without keeping any removed conversation title/route.
        seen=set()
        for chat in chats.values():
            refs=pairs(chat["refs"])
            blocked.update(seen&refs)
            seen.update(refs)
        if blocked:
            c.executemany("DELETE FROM turn_questions WHERE seq=? AND at=?",blocked)
        for chat in chats.values():
            if "local" in chat:
                # A later verified receipt supersedes local filing in any chat.
                chat["local"]=[v for v in chat["local"] if tuple(v[:2]) not in seen|blocked]
        data={"chats":list(chats.values()),"active":active,"at":msg["at"],
              "profile":"" if bootstrap else msg["profile"],"seq":0 if bootstrap else msg["seq"],
              "blocked":sorted(blocked),"partial":partial,"grouped":"turns" in msg}
        if old.get("separated"):data["separated"]=old["separated"]
        _save(c,rev,data)
    return {"status":"mirrored"}


def status(store,msg):
    """Popup handshake. Only a matching local source receives counts, never identifiers or titles."""
    require(set(msg)=={"type","profile"} and _valid(msg["profile"]),"MIRROR","无效的同步来源")
    from . import history_bin
    with store.db() as c:
        rev,data=load(c)
        data=task_paths.project(c,data)
        excluded=history_bin.hidden(c)
        has_obs=activity.available(c) and bool(one(c,"SELECT 1 FROM observed_turns WHERE body IS NOT NULL LIMIT 1"))
    if not rev or not data["profile"]:return {"status":"unconfirmed"}
    if data["profile"]!=msg["profile"]:return {"status":"other-profile"}
    blocked=pairs(data.get("blocked",[]))|excluded
    chats=[x for x in data["chats"] if not x.get("restored")]
    cur=next((x for x in chats if x["route"]==data["active"]),{})
    tasks=len(set(cur.get("task_refs",{}).get(n) for n,t in pairs(cur.get("refs",[]))-blocked
                  if n in cur.get("task_refs",{})))
    estimated=0
    if cur and has_obs:
        from .disk_history import Index
        idx=Index(store)
        state=idx.view({})
        estimated=next((ch.get("estimated",0) for ch in state["mirror"]["chats"] if ch["key"]=="c"+cur["route"][:32]),0)
    return {"status":"verified",**({"estimated":estimated} if estimated else {}),"at":data["at"],"seq":data["seq"],"partial":data.get("partial",False),
            **({"tasks":tasks} if tasks else {}),
            "count":len(chats),"calls":len(pairs(cur.get("refs",[]))-blocked),
            "turns":sum(bool(pairs(g)-blocked) for g in cur.get("turns",[]))}


def snapshot(c,rows,rounds=None,manual=None,task_rows=None,observed=None,cache=None):
    try:
        rev,mirror=load(c)
        mirror=task_paths.project(c,mirror)
    except Exception:
        return {"error":True,"chats":[],"at":0,"active":""},{}
    if observed is not None:
        try:mirror=activity.project(c,mirror,rows,observed,cache)
        except Exception:
            # A damaged optional overlay must not hide the verified history.
            observed.clear()
            if cache is not None:cache.clear()
    counts={}
    filed={}
    for chat in mirror["chats"]:
        for seq,at,anchor,when in chat.get("local",[]):
            # Stand-alone confirmations use anchor 0. They require the same
            # collision check as manual annotations on verified replies.
            if seq in rows and rows[seq]["at"]==at and (not anchor or anchor in rows and rows[anchor]["at"]==when):
                filed[seq]=filed.get(seq,0)+1
        for seq,at in chat["refs"]:
            if seq in rows and rows[seq]["at"]==at:counts[seq]=counts.get(seq,0)+1
    blocked={n for n,t in mirror.get("blocked",[]) if n in rows and rows[n]["at"]==t}
    blocked.update(n for n,count in counts.items() if count>1)
    blocked.update(n for n,count in filed.items() if count>1 and n not in counts)
    listing=[]
    links={}
    active=""
    for chat in mirror["chats"]:
        key="c"+chat["route"][:32]
        if chat["route"]==mirror["active"]:active=key
        matched={n for n,at in chat["refs"] if counts.get(n)==1 and n not in blocked and rows[n]["at"]==at}
        routed=set(chat.get("task_refs",{}))&matched
        if task_rows is not None:task_rows.update(routed)
        groups=[{n for n,at in g if n in matched and rows[n]["at"]==at} for g in chat.get("turns",[])]
        groups=sorted([g for g in groups if g],key=lambda g:min((rows[n]["at"],n) for n in g))
        by_anchor={n:g for g in groups for n in g}
        extras=set()
        independent={}
        for n,t,anchor,when in chat.get("local",[]):
            # Anchor 0 is a desktop-confirmed, stand-alone task. The final
            # field is an opaque batch number, never a time-based match.
            if not anchor:
                if n in rows and rows[n]["at"]==t and n not in blocked and not counts.get(n):
                    independent.setdefault(when,set()).add(n)
                    extras.add(n)
                continue
            if (n not in rows or rows[n]["at"]!=t or n in blocked or counts.get(n)
                    or anchor not in by_anchor or rows[anchor]["at"]!=when):continue
            by_anchor[anchor].add(n)
            extras.add(n)
        groups.extend(independent.values())
        groups.sort(key=lambda g:min((rows[n]["at"],n) for n in g))
        matched.update(extras)
        if manual is not None:manual.update(extras)
        links[key]=matched
        if rounds is not None:rounds[key]=groups
        provisional=matched&set(observed or {})
        listing.append(dict(key=key,title=chat["title"],count=len(matched),turns=len(groups),restored=bool(chat.get("restored")),
                            **({"taskGroups":sum(bool(g&routed) for g in groups),"taskCalls":len(routed)} if routed else {}),
                            **({"estimated":len(provisional),"estimatedGroups":sum(g<=provisional for g in groups)} if provisional else {}),
                            **({"localGroups":len(independent)} if independent else {}),
                            local=len(extras),placed=sum(map(len,groups)),at=max((rows[n]["at"] for n in matched),default=0)))
    return dict(chats=listing,active=active,at=mirror["at"],imported=bool(rev and not mirror["profile"]),
                verified=bool(rev and mirror["profile"]),grouped=mirror.get("grouped",False),
                partial=mirror.get("partial",False),conflicts=len(blocked)),links
