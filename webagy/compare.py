"""Local user-driven review of a newer directory; no source path is retained."""
from .guard import require
from .store import event, file_at, js, now, paths, uid, version, work


def inspect(store,wid,checkpoint,snapshot):
    changed=[]
    with store.db() as c:
        w=work(c,wid)
        require(version(c,wid,w["rev"])==checkpoint,"STALE","请刷新当前版本后重试")
        baseline=set(paths(c,w))
        for path in sorted(baseline & snapshot.files.keys()):
            body=snapshot.files[path]
            current=file_at(c,w,path)
            origin=file_at(c,w,path,base=True,missing=True)
            if current==body or path.casefold().endswith(".pdf.txt"):
                continue
            # A file edited in the conversation must never be silently replaced by a rescan.
            changed.append({"path":path, "conflict":current!=origin,
                            "size":len(body.encode("utf-8")), "same_as_import":body==origin})
        return {"changed":changed, "unseen":len(baseline-snapshot.files.keys()),
                "outside":len(snapshot.files.keys()-baseline), "matched":len(snapshot.files.keys()&baseline),
                "name":snapshot.name, "token":uid("preview"), "work":wid, "checkpoint":checkpoint}


def submit(store,meta,snapshot,selected):
    require(type(selected) is list and selected and len(selected)<=50 and len(selected)==len(set(selected)),
            "COUNT","每次可核对 1–50 个文件")
    allowed={f["path"] for f in meta["changed"]}
    require(set(selected)<=allowed,"SELECTION","所选内容超出这次比较范围")
    changes={k:snapshot.files[k] for k in selected}
    require(sum(len(v.encode()) for v in changes.values())<=1024*1024,"SIZE","本次提案累计超过 1 MiB，请分批核对")
    pid=uid("plan")
    with store.db(True) as c:
        w=work(c,meta["work"])
        require(version(c,w["id"],w["rev"])==meta["checkpoint"],"STALE","比较后副本已有更新，请重新比较")
        c.execute("INSERT INTO plans VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                  (pid,w["id"],w["rev"],now(),"与所选目录核对 · "+str(len(changes))+" 个文件",js(changes),
                   "pending",w["epoch"],"local"))
        event(c,w,"compare",str(len(changes))+" 个已授权文件发生变化","待本机审查")
    return pid
