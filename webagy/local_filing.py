"""Optional desktop-only filing for historical records. Never certifies a browser match."""
from . import chat_mirror as mirror,history_bin
from .guard import require,digest
from .store import js,one


def _choices(c,rows,chatlist,rounds,manual):
    for chat in chatlist:
        key=chat["key"]
        if chat["restored"]:continue
        groups=rounds[key]
        prompts=mirror.questions(c,key,groups,rows)
        for n,g in enumerate(groups,1):
            ids=g-manual
            if not ids:continue
            first=min(ids,key=lambda i:(rows[i]["at"],i))
            anchor=rows[first]
            yield {"key":key,"title":chat["title"],"turn":n,"at":anchor["at"],
                   "seq":first,"question":prompts.get(n,"")[:96],"count":len(g)}


def handle(index,op,args):
    preview=op=="history-targets"
    detach=op=="history-unfile"
    expected={"refs"} if preview else ({"refs","confirm","key"} if detach else {"refs","confirm","target","check"})
    require(type(args) is dict and set(args)==expected and (preview or args["confirm"] is True),
            "CONFIRM","请在本机核对需要归档的调用")
    if detach:
        require(type(args["key"]) is str and len(args["key"])==33 and args["key"].startswith("c"),
                "FILTER","请选择原对话")
    refs=args["refs"]
    require(type(refs) is list and 1<=len(refs)<=320 and
            all(type(p) is list and len(p)==2 and all(type(i) is int and 0<i<2**53 for i in p) for p in refs)
            and len(mirror.pairs(refs))==len(refs),"FILTER","选择 1–320 条不同的调用记录")
    index.scan()
    require(not index.loading,"RELOAD","正在加载记录，请稍后重试")
    with index.store.db(not preview) as c:
        rev,data=mirror.load(c)
        require(data["profile"] and index.hidden==history_bin.hidden(c),"STALE","请重新核对 Chrome 对话和调用列表")
        rounds,manual={},set()
        status,links=mirror.snapshot(c,index.visible,rounds,manual)
        used=set().union(*links.values())
        from .task_paths import project
        blocked=mirror.pairs(project(c,data).get("blocked",[]))
        selected=mirror.pairs(refs)
        for seq,at in selected:
            r=index.visible.get(seq)
            require(r and r["at"]==at and (seq,at) not in blocked and
                    r["state"] not in ("running","pending","uncertain") and
                    (seq in manual and seq in links.get(args["key"],set()) if detach else seq not in used),
                    "STALE","记录已归属、存在冲突或尚未结束，未更改")
        choices=list(_choices(c,index.visible,status["chats"],rounds,manual))
        check=digest(js([data["profile"],sorted(selected),choices]))
        if preview:
            return dict(choices=sorted(choices,key=lambda a:a["at"],reverse=True),check=check)
        if not detach:
            require(check==args["check"] and type(args["target"]) is int,"STALE","对话轮次变化，请重新选择")
            match=next((x for x in choices if x["seq"]==args["target"]),None)
            require(match,"STALE","缺少已核对的原始回复")
        for chat in data["chats"]:
            local=[x for x in chat.get("local",[]) if tuple(x[:2]) not in selected]
            if not detach and "c"+chat["route"][:32]==match["key"]:
                local.extend([n,t,match["seq"],match["at"]] for n,t in sorted(selected))
                require(len(local)<=8192,"SIZE","这条对话的本机归档已满")
            if local or "local" in chat:chat["local"]=local
        mirror._save(c,rev,data)
    return True


def assign_task(index,args,*,preview):
    """Re-home just the unverified remainder of one shared path, on the local desktop.

    All calls backed by a visible receipt stay in their original reply. The user
    sees the exact count and range before filing. A fresh ledger or route change
    invalidates the preview. No change to the path grant or any project file.
    """
    from . import task_paths
    fields={"seq","at"} if preview else {"seq","at","check","target","confirm"}
    require(type(args) is dict and set(args)==fields and
            all(type(args[k]) is int and 0<args[k]<2**53 for k in ("seq","at")) and
            (preview or args["confirm"] is True and type(args["target"]) is str),
            "CONFIRM","请核对要拆分的任务")
    index.scan()
    require(not index.loading,"RELOAD","正在加载记录")
    with index.store.db(not preview) as c:
        rev,data=mirror.load(c)
        require(data["profile"] and index.hidden==history_bin.hidden(c),"STALE","对话或记录已变化")
        hit=(args["seq"],args["at"])
        options=[(tag,owner,refs) for tag,(owner,_,refs) in task_paths.groups(c).items() if hit in refs]
        require(len(options)==1,"TASK","这条记录没有可核对的任务路径")
        tag,owner,events=options[0]
        # Never peel off an explicit receipt, an ambiguous receipt, an already
        # filed entry, or a deleted row. A later browser receipt wins as usual.
        proven=set(mirror.pairs(data.get("blocked",[])))
        filed=set()
        choices=[]
        for chat in data["chats"]:
            proven.update(mirror.pairs(chat["refs"]))
            filed.update(tuple(row[:2]) for row in chat.get("local",[]))
            if not chat.get("restored"):
                choices.append({"key":"c"+chat["route"][:32],"title":chat["title"]})
        refs=events-proven-filed-index.hidden
        require(hit in refs and 0<len(refs)<=320,"STALE","任务已核对、已归档或记录过多")
        for n,t in refs:
            row=index.visible.get(n)
            require(row and row["at"]==t and row["state"] not in ("running","pending","uncertain"),
                    "STALE","任务仍在运行或数据有变化")
        require(choices,"STALE","请先从 Chrome 同步目标对话")
        saved=set(data.get("separated",[]))
        check=digest(js([data["profile"],tag,owner,sorted(refs),sorted(events),choices,tag in saved]))
        if preview:
            return dict(check=check,choices=choices,count=len(refs),verified=len(events&proven),
                        start=min(t for _,t in refs),end=max(t for _,t in refs))
        require(check==args["check"] and any(v["key"]==args["target"] for v in choices),
                "STALE","归属或任务记录有变化，请重新核对")
        dest=next(v for v in data["chats"] if "c"+v["route"][:32]==args["target"])
        batch=min(n for n,_ in refs)
        local=dest.setdefault("local",[])
        require(len(local)+len(refs)<=8192,"SIZE","此对话归档已满")
        local.extend([n,t,0,batch] for n,t in sorted(refs))
        data["separated"]=sorted(saved|{tag})
        mirror._save(c,rev,data)
        return True
