"""Local-only connection summary and a read-only, paginated history projection."""
import sqlite3
from . import consent, live
from .guard import Fault, digest, require
from .store import all_rows, now, one, version, work


def bridge(store, wid=None):
    # Never return the configured hostname, the token family or registration details.
    status=live.status(store.base)
    result={k:bool(status.get(k)) for k in ("available","running","connected")}
    result.update(configured=False, grants=0, expires=None, bound=False, last_http=0)
    with store.db() as c:
        result["last_http"]=one(c,"SELECT COALESCE(MAX(start),0) FROM calls WHERE origin='http'")[0]
        try:
            host,callback=consent.settings(store)
        except (Fault,OSError):
            return result
        result["configured"]=True
        from .computer import PREFIX,V2,V3
        target=digest(host+"|"+callback)
        unified=digest(host+PREFIX+"|"+callback)
        t=now()
        try:
            row=one(c,"""SELECT COUNT(*),MIN(MIN(g.expires,cl.expires)),
                       COALESCE(MAX(CASE WHEN p.work IS NOT NULL AND p.epoch=w.epoch THEN 1 ELSE 0 END),0)
                       FROM oauth_grants g JOIN oauth_clients cl ON cl.id=g.client AND cl.audience=g.audience
                       LEFT JOIN project_grants p ON p.family=g.family AND p.work=?
                       LEFT JOIN works w ON w.id=p.work
                       WHERE g.audience IN (?,?,?,?) AND g.kind='refresh' AND g.expires>? AND cl.expires>?""",
                       wid,target,unified,digest(host+V2+"|"+callback),digest(host+V3+"|"+callback),t,t)
        except sqlite3.OperationalError as e:
            if "no such table" not in str(e):raise
            return result
        result.update(grants=row[0],expires=row[1],bound=bool(row[2]))
        return result


def preflight(store, args):
    wid=args.get("work")
    status=bridge(store,wid)
    with store.db() as c:
        w=work(c,wid)
        require(args.get("epoch")==w["epoch"] and args.get("checkpoint")==version(c,wid,w["rev"]),
                "STALE","版本或权限已变化，请核对当前对话后重新复制")
        brief={key:w[key] for key in ("id","rev","access","mode","expires","auto_until","auto_left")}
        brief["direct_closed"]=bool(one(c,"SELECT 1 FROM project_grants WHERE work=? AND closed=1",wid))
        return {"bridge":status,"work":brief}


def since(period):
    require(period in ("all","5h","24h","7d"),"PERIOD","未知的时间范围")
    return 0 if period=="all" else now()-{"5h":5,"24h":24,"7d":168}[period]*3600000


def ledger(store, a):
    """No replay payloads, input bodies, environment, credentials or output logs."""
    wid=a.get("work")
    scope,source,state=a.get("scope","work"),a.get("source","all"),a.get("state","all")
    query=a.get("query","")
    require(scope in ("work","project","all") and source in ("all","local","stdio","http")
            and state in ("all","ok","failed","running") and type(query) is str and len(query)<=120,
            "FILTER","未知的筛选条件")
    cursor=a.get("before")
    params=[since(a.get("period","all"))]
    clauses=["c.start>=?"]
    with store.db() as c:
        if scope!="all":
            w=work(c,wid)
            if scope=="project":
                clauses.append("w.project=?")
                params.append(w["project"])
            else:
                clauses.append("w.id=?")
                params.append(wid)
        if source!="all":
            clauses.append("c.origin=?")
            params.append(source)
        if state!="all":
            test_failed="EXISTS(SELECT 1 FROM jobs j WHERE j.call_id=c.id AND j.work=c.work AND j.state='failed')"
            if state=="failed":
                clauses.append("(c.state='failed' OR "+test_failed+")")
            elif state=="ok":
                clauses.append("(c.state='ok' AND NOT "+test_failed+")")
            else:
                clauses.append("c.state='running'")
        if query.strip():
            clauses.append("""instr(lower(c.op||' '||coalesce(c.detail,'')||' '||coalesce(c.outcome,'')||
                            ' '||p.name||' '||w.title),lower(?))>0""")
            params.append(query.strip())
        if cursor is not None:
            require(type(cursor) is list and len(cursor)==3 and type(cursor[0]) is int
                    and 0<cursor[0]<2**63 and type(cursor[1]) is str and len(cursor[1])<=100
                    and type(cursor[2]) is int and 0<cursor[2]<2**63,
                    "CURSOR","历史位置无效")
            clauses.append("(c.start,c.work,c.seq)<(?,?,?)")
            params.extend(cursor)
        rows=all_rows(c,"""SELECT c.id,c.seq,c.start,c.finish,c.op,c.origin,c.state,c.detail,c.outcome,c.rev,
               c.work,p.name project,w.title,s.chars,s.sent,s.received,
               (SELECT j.id FROM jobs j WHERE j.call_id=c.id AND j.work=c.work ORDER BY j.rowid DESC LIMIT 1) job,
               (SELECT j.state FROM jobs j WHERE j.call_id=c.id AND j.work=c.work ORDER BY j.rowid DESC LIMIT 1) test_state
               FROM calls c JOIN works w ON w.id=c.work JOIN projects p ON p.id=w.project
               LEFT JOIN tool_sizes s ON s.call=c.id WHERE """+" AND ".join(clauses)+
               " ORDER BY c.start DESC,c.work DESC,c.seq DESC LIMIT 51",*params)
    return dict(rows=rows[:50],before=[rows[49][k] for k in ("start","work","seq")] if len(rows)>50 else None)
