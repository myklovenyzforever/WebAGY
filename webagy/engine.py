"""One execution boundary shared by the offline UI and both MCP transports."""
from __future__ import annotations

import json
import re

from . import edits,loop,project,execution_guard
from .guard import Fault, MAX_REPLY, digest, label, relative, require, safe_text
from .research import analyze, run_worker
from .store import (Store, all_rows, authorized, begin, end, file_at, js, notice, now, one, paths, uid,
                    version, work)

READ = {"resume_work", "workspace_snapshot", "read_file", "batch_read", "search_code", "code_outline",
        "workspace_diff", "analyze_file", "job_status", "read_artifact"}
MUTATE = {"propose_patch", "save_report", "request_test", "pair_receipt", "save_checkpoint"} | project.TOOLS
KEY = re.compile(r"^[a-zA-Z0-9._-]{6,100}$")
SYMBOL = re.compile(r"^\s*(?:(?:async |export |public |private |protected |static |abstract |pub |unsafe |default )*"
                    r"(?:function|class|def|interface|struct|fn|enum|impl|type|trait|const|mod)\s+[\w$]+|#{1,5}\s+\S+)")


def page(text, offset, limit=MAX_REPLY):
    require(isinstance(offset, int) and 0 <= offset <= len(text), "OFFSET", "字符起点越界")
    return {"text":text[offset:offset+limit], "offset":offset, "total_chars":len(text),
            "next_offset":offset+limit if offset + limit < len(text) else None}


def file_page(text, start=1, count=140, column=0, budget=MAX_REPLY):
    lines = text.splitlines(keepends=True) or [""]
    require(1 <= start <= len(lines) and 1 <= count <= 500 and 0 <= column <= len(lines[start-1]),
            "LINES", "行号、行数或字符偏移超出范围")
    size, values = 0, []
    n, pos = start, column
    for n in range(start, min(start + count, len(lines)+1)):
        s = lines[n-1][pos:]
        part = s[:budget-size]
        values.append(part)
        size += len(part)
        if len(part) < len(s):
            pos += len(part)
            break
        n, pos = n+1, 0
        if size >= budget:
            break
    return {"total_lines":len(lines),"start_line":start, "column":column, "text":"".join(values),
            "next_line":n if n<=len(lines) else None, "next_column":pos, "sha256":digest(text)}


def validated_file(c, w, p):
    return file_at(c, w, relative(p))


def search(c, w, query, prefix="", offset=0):
    query = label(query, 160).casefold()
    if prefix:
        relative(prefix.rstrip("/"), folder=True)
    require(0 <= offset <= 5_000_000, "OFFSET", "搜索起点无效")
    hits, found, chars = [], 0, 0
    for name in paths(c, w):
        if not name.startswith(prefix):
            continue
        for i, line in enumerate(file_at(c, w, name).splitlines(), 1):
            where = line.casefold().find(query)
            if where < 0:
                continue
            if found >= offset:
                if len(hits) >= 48 or chars >= MAX_REPLY - 700:
                    return {"hits":hits, "next_offset":found}
                value = line[max(0,where-80):where+170]
                chars += len(value) + len(name)
                hits.append({"path":name, "line":i, "snippet":value})
            found += 1
    return {"hits":hits, "next_offset":None}


def read_op(c, w, op, a):
    wid, rev = w["id"], w["rev"]
    if op == "resume_work":
        reports = all_rows(c, "SELECT id,title,rev FROM artifacts WHERE work=? ORDER BY rowid DESC LIMIT 8", wid)
        pending = all_rows(c, """SELECT id,reason,rev FROM plans WHERE work=? AND state='pending'
                           AND (origin=? OR ?='local') ORDER BY rowid DESC LIMIT 10""", wid,a["_origin"],a["_origin"])
        jobs = all_rows(c, "SELECT id,kind,state,rev FROM jobs WHERE work=? ORDER BY rowid DESC LIMIT 8", wid)
        return {"project":one(c,"SELECT name FROM projects WHERE id=?",w["project"])[0],
                "title":w["title"], "summary":w["summary"], "reports":reports, "pending":pending,
                "jobs":jobs, "mode":w["mode"], "auto_left":w["auto_left"] if w["auto_until"]>now() else 0,
                **({"development":loop.describe(c,w)} if w["mode"]=="loop" else
                   {"development":project.describe(c,w)} if w["mode"]=="project" and a["_origin"]=="http" else {})}
    if op == "workspace_snapshot":
        prefix = a.get("prefix","")
        if prefix:
            relative(prefix.rstrip("/"), folder=True)
        names = [p for p in paths(c, w) if p.startswith(prefix)]
        pos = a.get("offset",0)
        require(0 <= pos <= len(names), "OFFSET", "文件起点越界")
        batch, chars = [], 0
        for name in names[pos:pos+150]:
            chars += len(name)+3
            if chars > MAX_REPLY:
                break
            batch.append(name)
        return {"file_count":len(names), "files":batch,
                "next_offset":pos+len(batch) if pos+len(batch)<len(names) else None}
    if op == "read_file":
        return {"path":a["path"], **file_page(validated_file(c,w,a["path"]), a.get("start_line",1),
                a.get("lines",140), a.get("column",0))}
    if op == "batch_read":
        slices=a.get("slices")
        require(type(slices) is list and 1<=len(slices)<=8,"BATCH","每次可读取 1–8 个片段")
        results=[]
        budget=MAX_REPLY//len(slices)
        for s in slices:
            path=relative(s["path"])
            text=validated_file(c,w,path)
            results.append({"path":path,**file_page(text,s.get("start_line",1),
                    s.get("lines",100),s.get("column",0),budget)})
        return {"slices":results}
    if op == "search_code":
        return search(c, w, a["query"], a.get("prefix",""), a.get("offset",0))
    if op == "code_outline":
        symbols = [{"line":i,"declaration":s.strip()[:160]}
                   for i,s in enumerate(validated_file(c,w,a["path"]).splitlines(),1)
                   if SYMBOL.match(s[:240])]
        offset = a.get("offset",0)
        require(0 <= offset <= len(symbols), "OFFSET", "符号起点越界")
        return {"heuristic":True,"symbols":symbols[offset:offset+60],
                "next_offset":offset+60 if offset+60<len(symbols) else None}
    if op == "workspace_diff":
        if a.get("plan_id") and a["_origin"]!="local":
            require(one(c,"SELECT 1 FROM plans WHERE work=? AND id=? AND origin=?",wid,a["plan_id"],a["_origin"]),
                    "PLAN","找不到当前入口的提案")
        changes = edits.diff_set(c, w, a.get("plan_id") or None)
        full = "".join(x["diff"] for x in changes)
        return {"file_count":len(changes), "base":"proposal" if a.get("plan_id") else "import",
                **page(full,a.get("offset",0))}
    if op == "analyze_file":
        return analyze(a["path"], validated_file(c,w,a["path"]), a["kind"], a.get("x",""), a.get("y",""))
    if op == "read_artifact":
        row = one(c,"SELECT * FROM artifacts WHERE work=? AND id=?",wid,a["artifact_id"])
        require(row,"ARTIFACT","找不到本对话的产物")
        return {"title":row["title"],"source_rev":row["rev"],**page(row["body"],a.get("offset",0))}
    if op == "job_status":
        row = one(c,"SELECT * FROM jobs WHERE work=? AND id=?",wid,a["job_id"])
        require(row,"JOB","找不到本对话的任务")
        return {"job_id":row["id"],"state":row["state"], "kind":row["kind"], "source_rev":row["rev"],
                **page(row["report"] or "", a.get("offset",0))}
    raise Fault("OP", "未知工具")


def report(c,w,title,body,kind):
    aid = uid("doc")
    c.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?)",
              (aid, w["id"], w["rev"], now(), label(title,100), safe_text(body,100_000), kind))
    return aid


def write_op(c,w,op,origin,a,call,*,tested=False):
    wid = w["id"]
    if op == "propose_patch":
        return edits.propose(c,w,origin,a["edits"],a["reason"],a.get("_inspection"),tested=tested)
    if op == "save_report":
        return {"artifact_id":report(c,w,a["title"],a["body"],"report")}
    if op == "save_checkpoint":
        note = safe_text(a["summary"],5000).strip()
        require(note, "EMPTY", "进度不能为空")
        c.execute("UPDATE works SET summary=? WHERE id=?", (note, wid))
        return {"saved": True}
    if op == "pair_receipt":
        ticket = uid("pair")
        c.execute("DELETE FROM receipts WHERE expires<=? OR work=?", (now(),wid))
        c.execute("INSERT INTO receipts VALUES(?,?,?,0)", (digest(ticket),wid,now()+300_000))
        # This is an inert URI, never a resource URL and never a bearer credential.
        return {"receipt_link":"https://pair.webagy.invalid/#"+ticket,
                "expires_in_seconds":300, "purpose":"仅用于用户右键关联此对话，禁止打开链接或自动操作网页。"}
    if op == "request_test":
        from .jobs import queue
        return queue(c,w,a,call,origin)
    raise Fault("OP","未知工具")


def describe(op, a):
    if op in ("propose_patch",project.PATCH):
        return label(a.get("reason",""),200)
    if op == "save_report":
        return label(a["title"],100)
    if "path" in a and a["path"]:
        return relative(a["path"])
    if op == "search_code":
        return "项目内搜索"
    return ""


def outcome(op, d):
    if op == "workspace_snapshot":
        return f"{d['file_count']} 个文件"
    if op == "read_file":
        return f"从第 {d['start_line']} 行开始 · 共 {d['total_lines']} 行"
    if op == "batch_read":
        return f"{len(d['slices'])} 个片段"
    if op == "search_code":
        return f"本页 {len(d['hits'])} 处匹配"
    if op == "code_outline":
        return f"{len(d['symbols'])} 条声明"
    if op == "propose_patch":
        if "tests" in d:
            test=d["tests"]
            return f'已修改副本 v{d["rev"]} · 隔离测试 {test["passed"]}/{test["total"]} 通过'
        if d.get("state")=="syntax_failed":
            return "未应用 · 语法错误，请修复后重新提交"
        return ("已应用" if d["state"]=="applied" else "待审查") + f" · {len(d['paths'])} 个文件"
    if op == "analyze_file":
        return {"table":f"{d.get('rows',0)} 条数据", "paper":"文献索引", "raspa":"吸附量与工况",
                "errors":f"{d.get('paired',0)} 组预测","xvg":"XVG 序列","lammps":"热力学输出"}[d["kind"]]
    if op == "run_check":
        return f"{d['passed']} / {d['total']} 通过"
    return {"resume_work":"已核对工作版本", "workspace_diff":f"{d.get('file_count',0)} 个文件",
            "save_report":"已保存到产物", "save_checkpoint":"进度已更新", "request_test":"待本机审批",
            "job_status":"状态已返回", "read_artifact":"已读取", "pair_receipt":"五分钟内有效"}.get(op,"已完成")


class Engine:
    def __init__(self, store: Store, origin="local"):
        require(origin in ("local","http","stdio"), "ORIGIN","未知调用来源")
        self.store, self.origin = store,origin

    def reserve(self, op, wid, a):
        require(op in READ | MUTATE | {"run_check"}, "OP", "未知工具")
        require(isinstance(wid,str) and len(wid)<=100, "WORK", "工作引用无效")
        is_write = op in MUTATE
        key = a.get("request_key") if is_write else None
        if is_write:
            require(isinstance(key,str) and KEY.fullmatch(key), "KEY","需要 6–100 位、同一操作重试时保持不变的请求编号")
        if key:
            key=digest(safe_text(key))
        with self.store.db(True) as c:
            w = work(c,wid)
            authorized(w, self.origin, write=(is_write and op != "pair_receipt") or op=="run_check")
            if op in project.TOOLS:
                require(self.origin=="http" and w["mode"]=="project","SCOPE","当前工作未获真实目录开发授权")
            if w["mode"]=="project" and self.origin!="local":
                require(self.origin=="http" and op in READ|project.TOOLS,"SCOPE","项目模式只允许读取及专用项目工具")
                project.check(c,w)
            if self.origin!="local" and w["mode"]=="loop":
                require(op in READ or op=="propose_patch","LOOP_SCOPE",
                        "连续开发只允许读取和自带隔离测试的 propose_patch，未执行其他写操作")
            fp = digest(js([op,self.origin,w["epoch"] if self.origin!="local" else 0,a])) if key else None
            if key:
                old = one(c, "SELECT * FROM calls WHERE work=? AND request_key=?", wid, key)
                if old:
                    require(old["fingerprint"] == fp, "KEY_CONFLICT","请求编号被不同操作占用，未重复执行")
                    require(old["replay"], "UNCERTAIN","请求已记录，结果尚不明确，请先核对工作状态")
                    return {"cached":{**json.loads(old["replay"]), "replayed":True}}
            ck = version(c,wid,w["rev"])
            if op!="resume_work" and a.get("checkpoint_ref")!=ck:
                # A mismatch could be a different conversation. Never put its arguments,
                # request key or failure in the selected work's history.
                raise Fault("STALE","检查点不匹配，请先核对 resume_work 的版本")
            intent=None
            if self.origin=="http" and op in (project.TOOLS|{"propose_patch","request_test","run_check"}):
                intent=execution_guard.intent([wid,w["epoch"]],op,a,ck)

            detail = describe(op, a)
            if op in project.TOOLS:
                project.check(c,w,True)
                require(not one(c,"SELECT 1 FROM calls WHERE work=? AND state='running' AND op IN (?,?,?,?)",
                        wid,project.PATCH,project.TEST,"editor_save","project_retest"),"BUSY","本工作仍在测试或写入，请等待结果")
            if self.origin!="local" and w["mode"]=="loop" and op=="propose_patch":
                loop.reserve(c,w)
            if intent:require(not execution_guard.owner(c,intent),"DUPLICATE",
                              "当前检查点的相同任务已登记，未重新执行。请核对本机记录。")
            record = begin(c,w,op,self.origin,detail,key,fp)
            if intent:execution_guard.reserve(c,intent,record)
            return {"record":record,"w":w,"ck":ck}

    def call(self, op, work_ref, **a):
        try:
            ticket = self.reserve(op,work_ref,a)
        except Fault as exc:
            if exc.code in ("WORK","ACCESS","STALE"):
                with self.store.db(True) as c:
                    notice(c,"调用缺少有效工作引用、检查点或授权，未执行")
                if exc.code=="STALE":
                    raise
                raise Fault("ACCESS","工作引用或授权无效，请从正确对话复制续接语") from None
            raise
        if "cached" in ticket:
            return ticket["cached"]
        w,ck,record = ticket["w"],ticket["ck"],ticket["record"]
        wid = w["id"]
        development=self.origin!="local" and w["mode"]=="loop" and op=="propose_patch"
        test_result=None
        try:
            if op in project.TOOLS:
                return project.execute(self.store,w,op,a,record)
            if op in READ:
                with self.store.db() as c:
                    d = read_op(c,w,op,{**a,"_origin":self.origin})
            if op == "run_check":
                d = self.check(w, a)
            if op=="propose_patch":
                # Do not hold a write lock while the separate parser process is running.
                with self.store.db() as c:
                    changed=edits.prepare(c,w,a["edits"])
                    if development:
                        bundle=loop.sources(c,w,changed)
                py={k:v for k,v in changed.items() if k.lower().endswith(".py")}
                a["_inspection"]=None
                if py:
                    try:
                        a["_inspection"]=run_worker("syntax",js(py).encode())
                    except Fault:
                        a["_inspection"]={"total":len(py),"passed":0,"errors":[],"scope":"预检未完成，需人工核对"}
                if development and a["_inspection"] and a["_inspection"]["total"]==a["_inspection"]["passed"]:
                    with self.store.db() as c:
                        check=work(c,wid)
                        authorized(check,self.origin,write=True)
                        require((check["rev"],check["epoch"])==(w["rev"],w["epoch"]),"STALE","版本或授权已改变")
                    started=now()
                    test_result=loop.progress.follow(self.store,record,loop.run,self.store,bundle)
            with self.store.db(True) as c:
                current = work(c,wid)
                require(one(c,"SELECT state FROM calls WHERE id=?",record)[0]=="running",
                        "UNCERTAIN","请求已超时，请在本机核对工作版本")
                authorized(current,self.origin,write=op in MUTATE and op!="pair_receipt")
                if current["mode"]=="project" and self.origin=="http":
                    project.check(c,current)
                require(self.origin=="local" or w["epoch"]==current["epoch"], "REVOKED","工作授权已改变")
                state = "ok"
                if op in MUTATE:
                    require(current["rev"]==w["rev"], "STALE","副本已更新，请重新核对版本")
                    if development and test_result is None:
                        d={"state":"syntax_failed","syntax":a["_inspection"],"remaining":current["auto_left"],
                           "info":"No change was applied. Fix the syntax and retry with a new request_key."}
                        state="failed"
                    else:
                        d = write_op(c,current,op,self.origin,a,record,tested=test_result is not None)
                    if development and test_result is not None:
                        changed=work(c,wid)
                        d["tests"]=loop.record(c,changed,test_result,record,self.origin,started)
                        d["remaining"]=changed["auto_left"]
                        d["next"]="Review the diff" if test_result["state"]=="ok" else \
                            "Tests failed. Inspect the log, use this new checkpoint_ref and fix the copy."
                    if op=="propose_patch" and a.get("_inspection"):
                        d["syntax"]=a["_inspection"]
                        if "plan_id" in d:
                            c.execute("INSERT INTO plan_checks VALUES(?,?)",
                                      (d["plan_id"],safe_text(js(a["_inspection"]),64_000)))
                if op == "run_check":
                    d["job_id"] = uid("job")
                    matched = d["total"]==d["passed"]
                    state = "ok" if matched else "failed"
                    c.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                              (d["job_id"],wid,w["rev"],now(),a["kind"],state,js(d),record,w["epoch"],self.origin,now()))
                if op == "run_check" or (op=="analyze_file" and self.origin=="local"):
                    title = {"raspa":"RASPA 吸附量", "paper":"论文索引", "table":"数据统计",
                             "errors":"预测误差", "xvg":"GROMACS XVG", "lammps":"LAMMPS 热力学输出",
                             "syntax":"Python 语法检查", "pressure":"Pa → bar 换算检查"}[a["kind"]]
                    d["artifact_id"] = report(c,w,title+" · v"+str(w["rev"]),js(d),a["kind"])
                result = {"work_ref":wid,"checkpoint_ref":ck,"rev":w["rev"],"call_id":record,**d}
                end(c,record,outcome(op,d),state,result if op in MUTATE and op!="pair_receipt" else None)
                return result
        except Exception as e:
            exc = e if isinstance(e, Fault) else Fault("INTERNAL","处理失败，操作未提交，请核对输入和版本")
            with self.store.db(True) as c:
                end(c,record,exc.message,"failed")
            raise exc from (None if isinstance(e,Fault) else e)

    def check(self,w,a):
        kind = a["kind"]
        require(kind in ("syntax", "pressure"),"KIND","仅支持语法和压力换算检查")
        with self.store.db() as c:
            if a.get("path"):
                names = [relative(a["path"])]
            else:
                names = [x for x in paths(c,w) if x.lower().endswith(".py")]
            require(names and all(k.lower().endswith(".py") for k in names) and len(names)<=500 and
                    (kind!="pressure" or len(names)==1), "SELECTION","请选择 Python 文件，压力检查限单文件")
            files = {n:file_at(c,w,n) for n in names}
        payload = js(files).encode()
        require(len(payload) <= 8*1024*1024, "SIZE","待检查代码总量超过 8 MiB")
        return {**run_worker(kind,payload),"kind":kind,"paths":names[:24]}
