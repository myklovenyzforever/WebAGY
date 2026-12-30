"""A wholly synthetic, deliberately faulty monorepo for same-folder concurrency checks.
Only write a *new* folder. No model answers, network, credentials or external services.
"""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from .compat_samples import typescript
from webagy.guard import ROOT,local_path

SOURCES={
"README.md":"""# CycleTwin / 合成双任务样例

三个子目录有独立的离线验证入口。项目根无可执行入口，所有数据仅供软件测试。
* shared/    原始进料与数据契约检查。pytest 中有 12 秒观测窗口，便于同时请求同一份检查。
* model/     乙烷穿透曲线积分。读取说明后在本目录用 pytest。只允许改 src/ 下的算法。
* web/       采样点 Pareto 筛选和结构化输出。本目录有 npm test / npm run build，
             TypeScript 已随本地样例准备好。只允许改 src/ 下的算法。
两方约定的收据文件为根目录 READY.txt，内容是唯一一行 TWIN-READY，无换行。
""",
"shared/feed.csv":"""material,feed_mmol_min,y_ethane,mass_g
CP-21,8,0.25,2.0
CP-37,10,0.20,2.5
CP-52,12,0.15,1.5
""",
"shared/test_feed.py":'''import csv
import time
from pathlib import Path

def feed():
    with Path("feed.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))

def test_distinct_samples():
    rows = feed()
    assert len({item["material"] for item in rows}) == len(rows) == 3

def test_input_domain():
    for item in feed():
        assert float(item["mass_g"]) > 0
        assert 0 < float(item["y_ethane"]) < 1

def test_ethane_flow():
    rates = [float(r["feed_mmol_min"])*float(r["y_ethane"]) for r in feed()]
    assert abs(sum(rates)-5.8) < 1e-12

def test_bounded_overlap_window():
    # Synthetic delay for measuring contention; no I/O during the delay.
    time.sleep(12)
    assert len(feed()) == 3
''',
"model/README.md":"""# CP-21 / 模拟乙烷穿透曲线

输入为（时间，出口乙烷浓度 / 入口乙烷浓度）。气量恒定，忽略死体积与气体滞留。
先换为 min。对无量纲缺口 (1 - C/C0) 沿严格递增的非均匀时间网格做分段线性梯形积分。
有效时间乘以总流量 (mmol/min) 和气相乙烷分率，再除以干基质量 (g)，
得到动态吸附量 (mmol/g)，数值等于 mol/kg。中途不要舍入。
异常单位、非法浓度、重复时间点必须报错。入口 src/breakthrough/pipeline.py。
""",
"model/pytest.ini":"[pytest]\ntestpaths = tests\npythonpath = src\n",
"model/data/cp21.csv":"""seconds,ratio
0,0
60,0
180,0.4
300,0.8
360,1
""",
"model/src/breakthrough/__init__.py":'"""Synthetic breakthrough model."""\n',
"model/src/breakthrough/clock.py":'''import math

MINUTES_PER_UNIT = {"s": 1 / 600, "min": 1, "h": 60}

def minutes(value, unit):
    scale = MINUTES_PER_UNIT[unit.strip().lower()]
    if not math.isfinite(value) or value < 0:
        raise ValueError("invalid timestamp")
    return value * scale
''',
"model/src/breakthrough/integration.py":'''from math import fsum, isfinite
from .clock import minutes

def retention(points, unit):
    series = [(minutes(t, unit), 1 - ratio) for t, ratio in points]
    if len(series) < 2 or not all(isfinite(v) and 0 <= v <= 1 for t, v in series):
        raise ValueError("invalid measurements")
    areas = []
    for (start, left), (end, right) in zip(series, series[1:]):
        if end <= start:
            raise ValueError("time must increase")
        areas.append((end - start) * (left + right))
    return fsum(areas)
''',
"model/src/breakthrough/pipeline.py":'''import csv
from .integration import retention

def capacity(path, flow, fraction, mass):
    if not 0 < fraction <= 1 or flow <= 0 or mass <= 0:
        raise ValueError("invalid feed")
    with open(path, encoding="utf-8", newline="") as handle:
        data = [(float(x["seconds"]), float(x["ratio"])) for x in csv.DictReader(handle)]
    effective = retention(data, "s")
    return {"minutes": effective, "mol_per_kg": effective * flow * fraction / mass}
''',
"model/tests/test_curve.py":'''import math
import pytest
from breakthrough.clock import minutes
from breakthrough.integration import retention
from breakthrough.pipeline import capacity

@pytest.mark.parametrize("x, unit, expected", [(60, "s", 1), (3, " min ", 3), (1.5, "H", 90), (15, "s", .25)])
def test_units(x, unit, expected):
    assert minutes(x, unit) == pytest.approx(expected)

@pytest.mark.parametrize("x", [-1, math.inf, math.nan])
def test_invalid_clock(x):
    with pytest.raises(ValueError):
        minutes(x, "min")

def test_unknown_unit():
    with pytest.raises(KeyError):
        minutes(2, "d")

@pytest.mark.parametrize("points,result", [
    ([(0, 0), (2, 1)], 1), ([(0, 1), (2, 1)], 0),
    ([(1, 0), (2, .2), (5, .6)], 2.7), ([(0, 0), (3, 0)], 3)
])
def test_nonuniform(points, result):
    assert retention(points, "min") == pytest.approx(result)

@pytest.mark.parametrize("bad", [[], [(0,0)], [(1,0),(1,.1)], [(2,0),(1,.2)], [(0,-.1),(1,.5)], [(0,0),(1,1.1)]])
def test_reject(bad):
    with pytest.raises(ValueError):
        retention(bad, "min")

def test_sample():
    result = capacity("data/cp21.csv", 8, .25, 2)
    assert result["minutes"] == pytest.approx(3.5)
    assert result["mol_per_kg"] == pytest.approx(3.5)

def test_rescale():
    assert capacity("data/cp21.csv", 10, .2, 2.5)["mol_per_kg"] == pytest.approx(2.8)
''',
"web/README.md":"""# 两指标筛选

src/front.mjs 负责计算。只保留回收率不低于 0.90 的有效候选，容量和回收率同时最大化。
若另一个点两维均不小于本点、且至少一维严格更大，则本点被支配。同分异名保留。
展示顺序按容量降序，再按编号升序。不要更改输入数组。
src/view.ts 只给 label 格式化两位小数，capacity 保留原数值。构建会做静态类型与输出核验。
""",
"web/package.json":json.dumps({"name":"twin-front","version":"1.0.0","private":True,"type":"module",
    "scripts":{"test":"node --test","build":"tsc && node scripts/check.mjs"},"devDependencies":{"typescript":"5.9.3"}},indent=2)+"\n",
"web/tsconfig.json":json.dumps({"compilerOptions":{"target":"ES2022","module":"NodeNext","moduleResolution":"NodeNext","rootDir":"src","outDir":"dist","types":[],"strict":True,"allowJs":True,"checkJs":True,"skipLibCheck":True,"noEmitOnError":True},"include":["src/front.mjs","src/view.ts"]},indent=2)+"\n",
"web/src/front.mjs":'''/** @typedef {{id:string, capacity:number, recovery:number}} Point */

/** @param {Point} a @param {Point} b */
function dominates(a,b) {
  return a.capacity > b.capacity && a.recovery > b.recovery;
}

/** @param {Point[]} points */
export function frontier(points) {
  const valid = points.filter(p => Number.isFinite(p.capacity) && p.capacity >= 0 &&
    Number.isFinite(p.recovery) && p.recovery >= .90 && p.recovery <= 1);
  return valid.filter(p => !valid.some(q => dominates(q,p)))
    .sort((a,b) => (b.capacity-a.capacity) || a.id.localeCompare(b.id));
}
''',
"web/src/view.ts":'''import {frontier} from "./front.mjs";

type Sample = {id:string, capacity:number, recovery:number};
type Row = {id:string, capacity:number, label:string};

export function rows(data: Sample[]): Row[] {
  return frontier(data).map(point => ({
    id: point.id,
    capacity: point.capacity.toFixed(2),
    label: point.id + " · " + point.capacity.toFixed(2)
  }));
}
''',
"web/tests/front.test.mjs":'''import test from "node:test";
import assert from "node:assert/strict";
import {frontier} from "../src/front.mjs";

const ids = points => frontier(points).map(p=>p.id);
const point = (id,capacity,recovery) => ({id,capacity,recovery});
const a = point("A",10,.92);
const b = point("B",8,.97);
const c = point("C",10,.91);
const d = point("D",7,.97);

test("empty",()=>assert.deepEqual(ids([]),[]));
test("tradeoff",()=>assert.deepEqual(ids([b,a]),["A","B"]));
test("same capacity",()=>assert.deepEqual(ids([c,a]),["A"]));
test("same recovery",()=>assert.deepEqual(ids([b,d]),["B"]));
test("both better",()=>assert.deepEqual(ids([a,point("J",5,.91)]),["A"]));
test("tied copies stay",()=>assert.deepEqual(ids([{...a,id:"Z"},a]),["A","Z"]));
test("threshold",()=>assert.deepEqual(ids([point("Y",1,.9),point("X",2,.899)]),["Y"]));
test("bad data",()=>assert.deepEqual(ids([point("E",-1,.98),point("H",NaN,.99),point("R",2,1.1)]),[]));
test("immutable",()=>{const data=[b,a,c,d];const before=JSON.stringify(data);frontier(data);assert.equal(JSON.stringify(data),before);});
test("combined frontier",()=>assert.deepEqual(ids([d,a,b,c]),["A","B"]));
''',
"web/scripts/check.mjs":'''import {rows} from "../dist/view.js";
import assert from "node:assert/strict";
const shortlist=rows([
  {id:"CP-21",capacity:3.507,recovery:.92},
  {id:"CP-37",capacity:2.80,recovery:.98},
  {id:"CP-52",capacity:2.80,recovery:.91},
  {id:"CP-44",capacity:3.507,recovery:.90}
]);
assert.deepEqual(shortlist.map(x=>x.id),["CP-21","CP-37"]);
assert.equal(shortlist[0].capacity,3.507);
assert.equal(shortlist[0].label,"CP-21 · 3.51");
console.log("TwinFront complete",shortlist.map(x=>x.label).join(" | "));
'''
}


def write(root):
    if root.exists():raise FileExistsError("A fresh sample folder is required")
    root.mkdir()
    for name,text in SOURCES.items():
        target=root/name
        target.parent.mkdir(exist_ok=True,parents=True)
        with target.open("x",encoding="utf-8",newline="\n") as stream:stream.write(text)
    with tempfile.TemporaryDirectory(dir=ROOT/"out",prefix="twin-ts-") as t:
        typescript(Path(t))
        shutil.copytree(Path(t)/"node_modules",root/"web/node_modules")
    return root


def manifest(root):
    files=[p for p in local_path(root).rglob("*") if p.is_file()]
    return {p.relative_to(root).as_posix(): hashlib.sha256(local_path(p).read_bytes()).hexdigest() for p in files}
