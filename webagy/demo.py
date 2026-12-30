"""A real local demonstration with explicitly synthetic input and no faked timestamps."""
from .edits import decide
from .engine import Engine
from .guard import ROOT, scan
from .store import js, one, set_flag, flag


def example(store):
    with store.db() as c:
        row = one(c, "SELECT * FROM works WHERE id=?", flag(c,"demo"))
        if row:
            return row["id"]
    pid = store.publish_snapshot(scan(ROOT / "examples" / "MOF 吸附"))
    eng = Engine(store)
    other = store.new_work(pid, "吸附结果核对")
    data = eng.call("resume_work", other)
    eng.call("analyze_file", other, checkpoint_ref=data["checkpoint_ref"], path="raspa.output",kind="raspa")
    second = store.new_work(pid, "吸附曲线分析")
    data = eng.call("resume_work", second)
    eng.call("analyze_file",second,checkpoint_ref=data["checkpoint_ref"],path="isotherm.csv",
             kind="table",x="pressure_Pa",y="CH4_mol_kg")
    wid = store.new_work(pid, "压力单位校对")
    ck = eng.call("resume_work",wid)["checkpoint_ref"]
    eng.call("workspace_snapshot",wid,checkpoint_ref=ck)
    eng.call("search_code",wid,checkpoint_ref=ck,query="pa_to_bar")
    eng.call("read_file",wid,checkpoint_ref=ck,path="units.py")
    eng.call("run_check",wid,checkpoint_ref=ck,kind="pressure",path="units.py")
    patch = eng.call("propose_patch",wid,checkpoint_ref=ck,edits=[
        {"path":"units.py","old":"pressure_pa / 10000","new":"pressure_pa / 100000"}],
        reason="压力由 Pa 换算为 bar 时，除数应为 100 000",request_key="example-patch")
    # The built-in synthetic example only ever acts on its own newly created local copy.
    changed = decide(store,wid,patch["plan_id"],True)
    ck = changed["checkpoint_ref"]
    tested = eng.call("run_check",wid,checkpoint_ref=ck,kind="pressure",path="units.py")
    eng.call("run_check",wid,checkpoint_ref=ck,kind="syntax",path="")
    eng.call("save_checkpoint",wid,checkpoint_ref=ck,request_key="example-summary",
             summary=f"已在独立副本中修正 Pa → bar 的除数。换算表达式通过 {tested['passed']} / {tested['total']} 组校验。"
                     "可在「审查」核对前后差异，或切换到「吸附曲线分析」查看示例数据。")
    with store.db(True) as c:
        set_flag(c,"demo",wid)
        set_flag(c,"demo_project",pid)
    return wid
