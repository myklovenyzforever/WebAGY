"""Synthetic desktop UI fixture. Never call this against the installed data directory."""
from webagy.guard import DATA,ROOT,require
from webagy import chat_mirror,computer
from webagy.store import now,uid


def populate(store):
    base=store.base.resolve()
    require(base!=DATA and base.parent==ROOT/"out"/"desktop-test" and base.name.startswith("ui-"),
            "TEST","只允许临时验收目录")
    computer.FileStore(store)
    t=now()
    root="R:/科研项目/吸附筛选台"
    checks=[
      ("inspect_project_environment",root,{}),
      ("read_file",root+"/README.md",{}),
      ("run_pytest",root,dict(total=17,passed=12,exit_code=1,state="failed")),
      ("run_npm_test",root,dict(total=9,passed=7,exit_code=1,state="failed")),
      ("run_npm_build",root,dict(exit_code=1,state="failed",log="TypeScript TS2322")),
      ("read_file",root+"/src/units.py",{}),
      ("read_file",root+"/web/view.ts",{}),
      ("apply_tested_patch",[root+"/src/units.py",root+"/src/metrics.py"],dict(state="written",suite="pytest",total=17,passed=17)),
      ("apply_tested_patch",root,dict(error="CHANGED")),
      ("apply_tested_patch",[root+"/web/view.ts",root+"/web/rank.mjs"],dict(state="written",suite="npm_test_build",total=9,passed=9)),
      ("run_pytest",root,dict(total=17,passed=17,exit_code=0,elapsed=1350,log="17 passed in 1.35s")),
      ("run_npm_test",root,dict(total=9,passed=9,exit_code=0,elapsed=2320,log="9 tests passed")),
      ("run_npm_build",root,dict(exit_code=0,elapsed=2154,log="tsc --noEmit\n✓ 构建校验通过 · 3 个临时文件",outputs=dict(files=3,bytes=1302)))
    ]
    ids=[]
    with store.db(True) as c:
        def add(op,paths,d,t):
            entry=uid("entry")
            state="blocked" if "error" in d else "done"
            payload=computer.protect(dict(names=paths if isinstance(paths,list) else [paths],**d))
            c.execute("INSERT INTO disk_ops(id,at,op,state,entry,amount) VALUES(?,?,?,?,?,?)",
                      (entry,t,op,state,payload,0 if state=="blocked" else 1230))
            return entry
        add("read_file","S:/光谱分析/结果.csv",{},t-86400000)
        for i,(op,paths,d) in enumerate(checks):
            entry=add(op,paths,d,t-300000+i*21000)
            if op.startswith("run_") or d.get("state")=="written":ids.append(entry)
    chat_mirror.receive(store,dict(type="sidebar",profile="f"*64,seq=1,at=t,
        items=[["a"*64,"修复吸附筛选与排名"],["b"*64,"力场误差分析"]],active="a"*64,receipts=ids,partial=False,turns=[list(range(5)),[5,6,7]],
        questions=["请先复现吸附筛选程序的测试失败，核对压力单位、选择性公式和前端排序，再分批修复。","请只从磁盘复测当前版本，依次运行 pytest、npm 测试和构建。不要改文件。"]))
    return True


def retry_example(store):
    """Two explicit, independent chains in one disposable response."""
    from webagy import turn_trace
    base=store.base.resolve()
    require(base!=DATA and base.parent==ROOT/"out"/"desktop-test" and base.name.startswith("ui-"),
            "TEST","只允许在临时验收目录中写入样本")
    t=now()-5000
    ids=[]
    for i,op in enumerate(("list_drives","list_drives","inspect_dev_environment","inspect_dev_environment")):
        box={}
        at=t+i*980
        if i%2==0:
            with store.db(True) as c:
                entry=uid("entry")
                c.execute("INSERT INTO disk_ops(id,at,op,state,entry,amount) VALUES(?,?,?,?,?,?)",
                          (entry,at,op,"done",computer.protect({"names":[]}),126))
                box["disk"]=entry
        result=turn_trace.record(store,"ui-probe",op,at,ids[i-2] if i>=2 else None,box,
                                 ("replay:different:"+("different" if i>=2 else "same")) if i%2 else "ok")
        ids.append(result["webagy_receipt"])
    route="e"*64
    chat_mirror.receive(store,dict(type="sidebar",profile="f"*64,seq=2,at=now(),items=[[route,"检查开发环境"]],
              active=route,receipts=ids[2:],partial=False,turns=[[0,1]],questions=["列出授权的磁盘，核对本机开发环境。不要读取文件或运行项目。"]))
    return "c"+route[:32]



def twin_example(store):
    """No web receipts. One local project, two distinct task path markers."""
    from webagy import turn_trace,task_paths
    base=store.base.resolve()
    require(base!=DATA and base.parent==ROOT/"out"/"desktop-test" and base.name.startswith("ui-"),
            "TEST","只允许在临时验收目录中写入样本")
    t=now()-135000
    left,right="1"*64,"2"*64
    markers=["wgt_"+n*20 for n in "12"]
    tags=list(map(task_paths.tag_of,markers))
    items=[[left,"穿透曲线积分与单位"],[right,"候选材料筛选与报告"],["e"*64,"检查开发环境"]]
    with store.db(True) as c:
        for tag in tags:c.execute("INSERT INTO task_paths(tag,scope,expires) VALUES(?,?,?)",(tag,"demo",t))
    data=[
      (0,"run_pytest","shared",dict(state="ok",total=4,passed=4,exit_code=0),1),
      (1,"run_pytest","shared",{},-1),
      (0,"read_file","model/src/breakthrough/clock.py",{},0),
      *((0,"read_file","model/"+f,{},0) for f in ["README.md","src/integration.py","src/units.py","data.csv"]),
      (0,"read_file","model/missing.txt",dict(error="NOT_FOUND"),0),
      (1,"read_file","web/src/view.ts",{},0),
      (0,"run_pytest","model",dict(state="failed",total=20,passed=13,exit_code=1),1),
      (1,"run_npm_build","web",dict(state="failed",exit_code=1),1),
      (0,"apply_tested_patch","model/src/breakthrough/clock.py",dict(state="written",suite="pytest",total=20,passed=20,exit_code=0),1),
      (1,"apply_tested_patch","web/src/view.ts",dict(state="written",suite="npm_test_build",total=10,passed=10,exit_code=0),2),
      (1,"run_npm_test","web",dict(state="ok",total=10,passed=10,exit_code=0),1),
      (1,"run_npm_build","web",dict(state="ok",exit_code=0),1)]
    for i,(which,op,path,details,starts) in enumerate(data):
        box={"task":tags[which]}
        stamp=t+i*8200
        if starts>=0:
            with store.db(True) as c:
                entry=uid("entry")
                c.execute("INSERT INTO disk_ops(id,at,op,state,entry,amount) VALUES(?,?,?,?,?,?)",
                          (entry,stamp,op,"done",computer.protect({"names":["S:/CycleTwin/"+path],**details}),180))
                if starts:c.execute("INSERT INTO local_starts VALUES(?,?,?,?)",(entry,starts,stamp,stamp+1000))
                box["disk"]=entry
        turn_trace.record(store,"ui-probe",op,stamp,None,box,"replay" if starts<0 else "ok")
    for i,route in enumerate((left,right)):
        chat_mirror.receive(store,dict(type="sidebar",profile="f"*64,seq=3+i,at=now(),items=items,active=route,
          receipts=[markers[i]],partial=False,turns=[[0]],questions=[("核对乙烷进料，修复积分和时间换算。先检查进料组成、出口摩尔分数、采样间隔与压力单位，确认表格里的气体体积使用的是标准状态还是实验温压。"
          "请在不改变原始采样点的前提下复现当前测试中的偏差，检查积分上下限和不等间隔数据的处理。用一个流量恒定、出口浓度线性增加的简单算例独立核对。"
          "再分别检查时间以秒和分钟给出的两份等价输入，确认换算后的吸附量相同。如果进料浓度是零或时间戳倒序，请明确报错，不能返回看似有效的数值。"
          "只修改计算模块，保留输入数据、筛选阈值和既有测试。先执行针对这两个函数的测试，再从磁盘复测，并列出修改了哪些文件、哪些边界条件仍有待验证。"
          if i==0 else
          "先校验同一批进料，再修复两指标筛选和前端报告。保留原始精度。")]))
    return "c"+right[:32]


def natural_example(store):
    """Normal prompts in two chats, one project, no user-side task marker."""
    from webagy import turn_trace
    base=store.base.resolve()
    require(base!=DATA and base.parent==ROOT/"out"/"desktop-test" and base.name.startswith("ui-"),
            "TEST","只允许在临时验收目录中写入样本")
    t=now()-42000
    a,b="3"*64,"4"*64
    items=[[a,"穿透曲线 · 单位核对"],[b,"筛选报告 · 有效数字"],
           ["1"*64,"穿透曲线积分与单位"],["2"*64,"候选材料筛选与报告"],["e"*64,"检查开发环境"]]
    for i,(sec,name,op,metrics) in enumerate([
        (1,"clock.py","file_info",{}),(2,"view.ts","file_info",{}),
        (3,"clock.py","read_file",{}),(5,"view.ts","read_file",{}),
        (13,"CycleTwin","run_pytest",dict(state="ok",total=20,passed=20,exit_code=0,elapsed=4260))]):
        stamp=t+sec*1000
        path="S:/CycleTwin" if sec==13 else "S:/CycleTwin/"+name
        entry=uid("entry")
        with store.db(True) as c:
            c.execute("INSERT INTO disk_ops(id,at,op,state,entry,amount) VALUES(?,?,?,?,?,?)",
                      (entry,stamp,op,"done",computer.protect({"names":[path],**metrics}),240))
            if sec==13:c.execute("INSERT INTO local_starts VALUES(?,?,?,?)",(entry,1,stamp,stamp+4260))
        turn_trace.record(store,"ui-ordinary",op,stamp,None,{"disk":entry},"ok")
    for j,(who,start,end,q) in enumerate([
            (a,0,7,"@WebAGY 看一下 clock.py，时间从秒换算成分钟的地方写对了吗？"),
            (b,0,8,"@WebAGY 查看 view.ts，报告中保留了几位小数？"),
            (a,12,19,"@WebAGY 再跑一次 pytest，核对不等间隔采样的测试结果。")]):
        packet=dict(nonce="%032x"%(j+1),start=t+start*1000,edge=t+end*1000,end=True,text=q,anchor=-1)
        chat_mirror.receive(store,dict(type="sidebar",profile="f"*64,seq=5+j,at=now(),items=items,
            active=who,receipts=[],partial=False,turns=[],observation=packet))
    return "c"+a[:32]
