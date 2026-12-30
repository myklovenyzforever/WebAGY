"""Desktop task-history deletion. The browser can only report a replacement sidebar.
No Google deletion, project file operation, permission change or backup deletion.
"""
from __future__ import annotations
from .computer import protect,unprotect
from .guard import digest,require
from .store import js,one,now,uid
from .turn_trace import RAISED,available as traced


def exists(c):
    return bool(one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='hidden_history'"))


def hidden(c):
    return set(map(tuple,c.execute("SELECT seq,at FROM hidden_history"))) if exists(c) else set()


def label(profile,route):
    return digest("local-bin:v1|"+profile+"|"+route)


def _add(c,title,refs,*,profile="",chat=None,manual=False,kind=""):
    ref=uid("bin")
    body={"title":title,"chat":chat,"profile":profile,"manual":manual,"kind":kind or ("chat" if chat else "folder")}
    c.execute("INSERT INTO history_bin VALUES(?,?,?)",(ref,now(),protect(body)))
    if chat:
        c.execute("INSERT OR REPLACE INTO hidden_chats VALUES(?,?,?)",(label(profile,chat["route"]),ref,int(manual)))
    c.executemany("INSERT OR IGNORE INTO hidden_history VALUES(?,?,?)",((n,t,ref) for n,t in refs))
    return ref


def _active_filing(chats):
    return {tuple(entry[:2]) for chat in chats for entry in chat.get("local",[])}


def _restored_chat(chat,active):
    # An older archived copy cannot reclaim a record that the user has
    # since filed elsewhere. Never drop independent reply identifiers here.
    if active and chat.get("local"):
        chat["local"]=[v for v in chat["local"] if tuple(v[:2]) not in active]
    return chat


def reconcile(c,profile,previous,items,active,partial,blocked,separated=()):
    """Retire only uniquely linked records. Partial reads have no deletion authority."""
    if not exists(c):return items,active
    from .chat_mirror import LIMIT
    items=dict(items)
    if not partial:
        from . import task_paths
        overlay=task_paths.project(c,{"chats":list(previous.values()),"profile":profile,"blocked":list(blocked),"separated":separated})
        auto={t["route"]:set(map(tuple,t["refs"])) for t in overlay["chats"]}
        disputed=set(map(tuple,overlay["blocked"]))
        pending=set()
        if one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='disk_ops'"):
            pending=set(map(tuple,c.execute("SELECT rowid,at FROM disk_ops WHERE state IN ('running','pending','uncertain')")))
        for route,chat in list(previous.items()):
            if route not in items:
                if chat.get("restored") and len(items)<LIMIT:
                    items[route]=chat["title"]
                    continue
                refs=auto[route]-disputed-pending
                _add(c,chat["title"],refs,profile=profile,chat=chat)
    retained=_active_filing(chat for route,chat in previous.items() if route in items)
    for route in list(items):
        row=one(c,"SELECT bin,manual FROM hidden_chats WHERE label=?",label(profile,route))
        if not row:continue
        if row["manual"]:
            items.pop(route)
            if route==active:active=""
        elif row["bin"]:
            # An automatically retired chat may simply have been scrolled out of view.
            state=one(c,"SELECT body FROM history_bin WHERE id=?",row["bin"])
            if state:
                previous[route]=_restored_chat(unprotect(state[0])["chat"],retained)
                _restore(c,row["bin"])
    return items,active


def listing(store):
    with store.db() as c:
        return _list(c)


def _list(c):
    rows=c.execute("""SELECT id,b.at,body,(SELECT count(*) FROM hidden_history h WHERE h.bin=b.id)
                        FROM history_bin b ORDER BY b.at DESC,b.rowid DESC""")
    result=[]
    for item,at,body,count in rows:
        d=unprotect(body)
        result.append(dict(id=item,at=at,count=count,title=d["title"],chat=bool(d["chat"]),manual=d["manual"],
                           kind=d.get("kind","chat" if d["chat"] else "folder")))
    return result


def _fingerprint(rows):
    return digest(js([[r["id"],r["at"],r["count"]] for r in rows]))


def overview(store):
    with store.db() as c:
        rows=_list(c)
        return {"rows":rows,"check":_fingerprint(rows)}


def empty(store,args):
    require(type(args) is dict and set(args)=={"check","confirm"} and args["confirm"] is True,
            "CONFIRM","请确认清空最近删除")
    with store.db(True) as c:
        rows=_list(c)
        require(rows and _fingerprint(rows)==args["check"],"STALE","最近删除已变化，请重新核对")
        _purge(c,[r["id"] for r in rows])
    return True


def _restore(c,key):
    c.execute("DELETE FROM hidden_history WHERE bin=?",(key,))
    c.execute("DELETE FROM hidden_chats WHERE bin=?",(key,))
    c.execute("DELETE FROM history_bin WHERE id=?",(key,))


def restore(store,args):
    from . import chat_mirror as mirror
    with store.db(True) as c:
        item=_check(c,args)
        state=unprotect(item["body"])
        chat=state["chat"]
        if chat:
            revision,m=mirror.load(c)
            # Only restore the sidebar identity for the same connected local source.
            # Otherwise only restore the operation log, never associate another profile.
            if state["profile"] and m["profile"]==state["profile"]:
                require(len(m["chats"])<mirror.LIMIT and
                        not any(x["route"]==chat["route"] for x in m["chats"]),"MIRROR","侧栏已改变，请重试")
                chat["restored"]=True
                m["chats"].append(_restored_chat(chat,_active_filing(m["chats"])))
                mirror._save(c,revision,m)
        _restore(c,item["id"])
    return True


def _check(c,args):
    require(type(args) is dict and set(args)=={"id","at","confirm"} and args["confirm"] is True
            and type(args["at"]) is int and type(args["id"]) is str,"CONFIRM","请先核对记录")
    row=one(c,"SELECT * FROM history_bin WHERE id=? AND at=?",args["id"],args["at"])
    require(row,"STALE","回收记录已变化，请刷新")
    return row


def purge(store,args):
    """Erase local titles, detailed logs and receipt links. Keep replay fences and recovery data."""
    from . import chat_mirror as mirror
    with store.db(True) as c:
        key=_check(c,args)["id"]
        _purge(c,[key])
    return True


def _purge(c,keys):
    from . import chat_mirror as mirror,task_paths
    refs=set()
    for key in keys:
        refs.update(map(tuple,c.execute("SELECT seq,at FROM hidden_history WHERE bin=?",(key,))))
        item=one(c,"SELECT body FROM history_bin WHERE id=?",key)
        if item:
            d=unprotect(item[0])
            if d.get("chat"):
                c.execute("DELETE FROM turn_questions WHERE chat=?",(label(d["profile"],d["chat"]["route"]),))
                task_paths.forget_chat(c,label(d["profile"],d["chat"]["route"]))
                from . import observed
                observed.clean(c,owner=label(d["profile"],d["chat"]["route"]))
    has_traces=traced(c)
    for seq,at in refs:
        c.execute("DELETE FROM turn_questions WHERE seq=? AND at=?",(seq,at))
        if has_traces:task_paths.purge_event(c,seq,at)
        if seq>=RAISED:
            c.execute("UPDATE execution_alias SET expires=0,serial=NULL WHERE serial=?",(seq-RAISED,))
            if has_traces:
                c.execute("UPDATE bridge_calls SET name='removed',outcome='removed',receipt=?,sealed=1,parent=NULL,scope='' WHERE serial=? AND at=?",
                          (uid("removed"),seq-RAISED,at))
            continue
        row=one(c,"SELECT id,state,recovery IS NOT NULL AS backup,entry FROM disk_ops WHERE rowid=? AND at=?",seq,at)
        if not row:continue
        require(row["state"] not in ("running","pending","uncertain"),"RUNNING","记录包含未结束或需核对的操作，暂时无法清除")
        if has_traces:
            c.execute("UPDATE bridge_calls SET name='removed',outcome='removed',receipt=?,sealed=1,parent=NULL,scope='' WHERE disk=?",
                      (uid("removed"),row["id"]))
        c.execute("UPDATE execution_alias SET expires=0 WHERE target=?",(row["id"],))
        c.execute("DELETE FROM dev_results WHERE id=?",(row["id"],))
        c.execute("DELETE FROM local_starts WHERE entry=?",(row["id"],))
        # A minimal tombstone keeps row identity monotonic. A retry with an old
        # write request key fails closed even after its original result is removed.
        safe={"names":unprotect(row["entry"]).get("names",[]) if row["backup"] else []}
        c.execute("""UPDATE disk_ops SET entry=?,amount=0,result=NULL,
                  op=CASE WHEN recovery IS NOT NULL THEN op WHEN op LIKE 'github_%' THEN 'github_removed'
                          ELSE 'removed' END WHERE id=?""",
                  (protect(safe),row["id"]))
    rev,m=mirror.load(c)
    if rev:
        def keep(group):
            return [x for x in group if tuple(x) not in refs]
        for chat in m["chats"]:
            chat["refs"]=keep(chat["refs"])
            if "local" in chat:chat["local"]=[v for v in chat["local"] if tuple(v[:2]) not in refs and tuple(v[2:]) not in refs]
            chat["unclear"]=keep(chat.get("unclear",[]))
            chat["turns"]=[v for g in chat.get("turns",[]) if (v:=keep(g))]
        m["blocked"]=keep(m.get("blocked",[]))
        mirror._save(c,rev,m)
    for key in keys:
        c.execute("UPDATE hidden_history SET bin='' WHERE bin=?",(key,))
        c.execute("DELETE FROM hidden_chats WHERE bin=? AND manual=0",(key,))
        c.execute("UPDATE hidden_chats SET bin='' WHERE bin=?",(key,))
        c.execute("DELETE FROM history_bin WHERE id=?",(key,))
    return True


def remove(index,args,preview=False,*,permanent=False):
    """A send-time fingerprint prevents new work from being swept into an old dialog."""
    from . import chat_mirror as mirror
    from .disk_history import ID
    fields={"group"} if preview else {"group","check","confirm"}
    require(type(args) is dict and set(args) in (fields,fields|{"kind","seq","at"}) and
            type(args["group"]) is str and ID.fullmatch(args["group"]),"FILTER","请选择一条对话或一组记录")
    key=args["group"]
    kind=args.get("kind")
    if "kind" in args:
        require(kind in ("call","turn") and all(type(args[k]) is int and 0<args[k]<2**53 for k in ("seq","at"))
                and (kind=="call" or key.startswith("c")),"FILTER","请选择单条调用或已核对的一轮")
    else:
        require(key not in ("all","unlinked"),"FILTER","不能整批删除全部或未归属的记录")
    index.scan()
    require(not index.loading,"RELOAD","正在加载历史记录，稍后再试")
    with index.store.db(not preview) as c:
        rev,m=mirror.load(c)
        require(index.hidden==hidden(c),"STALE","记录已变化，请重新核对")
        if index.head:
            live=tuple(c.execute("SELECT MAX(rowid),COUNT(*),COUNT(CASE WHEN state IN ('running','pending','undone') THEN 1 END) FROM disk_ops").fetchone())
            require(index.head[0]==live and (not traced(c) or not one(c,"SELECT 1 FROM bridge_calls WHERE disk IS NULL AND serial>?",index.extra_cursor)),
                    "STALE","有新操作，请重新核对")
        source=None
        turns={}
        if key.startswith("c"):
            source=next((x for x in m["chats"] if "c"+x["route"][:32]==key),None)
            require(source,"STALE","对话列表已变化")
            title=source["title"]
            _,links=mirror.snapshot(c,index.visible,turns)
            rows=[index.visible[n] for n in links[key]]
        elif key in ("all","unlinked"):
            _,links=mirror.snapshot(c,index.visible,observed={})
            deny=set().union(*links.values()) if key=="unlinked" else set()
            rows=[r for r in index.ordered if r["seq"] not in deny]
            title="未归属" if key=="unlinked" else "本机记录"
        else:
            folder=index.groups.get(key)
            require(folder,"STALE","目录已变化")
            title=folder["folder"] or folder["title"]
            rows=[r for r in index.ordered if r["group"]==key]
        if kind:
            hit=next((r for r in rows if r["seq"]==args["seq"] and r["at"]==args["at"]),None)
            require(hit,"STALE","调用归属已变化，请重新选择")
            source=None
            if kind=="turn":
                match=next(((n,g) for n,g in enumerate(turns[key],1) if hit["seq"] in g),None)
                require(match,"STALE","此条调用没有可核对的轮次")
                number,numbers=match
                title+=f" · 第 {number} 轮"
                rows=[r for r in rows if r["seq"] in numbers]
            else:
                title+=f" · {hit['op']}"
                rows=[hit]
        require(not any(r["state"] in ("running","pending","uncertain") for r in rows),"RUNNING","包含运行中或需核对的操作，暂时无法删除")
        refs=sorted((r["seq"],r["at"]) for r in rows)
        check=digest(js([key,kind,title,refs,m["profile"]]))
        if preview:return dict(title=title,count=len(rows),chat=bool(source),kind=kind,check=check)
        require(args["confirm"] is True and args["check"]==check,"STALE","记录已变化，请重新核对数量")
        if source:
            m["chats"].remove(source)
            if m["active"]==source["route"]:m["active"]=""
            mirror._save(c,rev,m)
        item=_add(c,title,refs,profile=m["profile"],chat=source,manual=True,kind=kind)
        if permanent:
            _purge(c,[item])
            return True
        return item
