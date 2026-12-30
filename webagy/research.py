"""Reproducible numeric/text observations. No synthesis of missing physical units."""
from __future__ import annotations

import csv
import io
import json
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path

from .guard import Fault, MAX_BYTES, ROOT, digest, require, safe_text
from .simulation import series, parity

WORKER = (ROOT / "webagy" / "worker.py").resolve()


def run_worker(kind, payload: bytes, timeout=15):
    require(kind in ("pdf", "syntax", "pressure"), "CHECK", "检查类型未授权")
    try:
        # -I and -S: do not search the project, PYTHONPATH, the user site or .pth files.
        r = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(WORKER), kind],
                           cwd=WORKER.parent, input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        require(r.returncode == 0 and 0 < len(r.stdout) < 4*MAX_BYTES, "WORKER", "受限检查未完成")
        answer = json.loads(r.stdout)
        require(isinstance(answer, dict) and "error" not in answer, "EXTRACTION", "无法解析或资源超过限制")
        return answer
    except subprocess.TimeoutExpired:
        raise Fault("TIMEOUT", "检查超时，已结束子进程") from None
    except (OSError, ValueError):
        raise Fault("WORKER", "无法启动或读取检查结果") from None


def extract_pdf(payload):
    return safe_text(run_worker("pdf", payload, 25)["text"])


def _num(s):
    try:
        x = float(s)
        if math.isfinite(x) and abs(x) <= 1e140:
            return x
    except (ValueError, TypeError):
        pass
    return None


def table(text, *, tsv=False, x="", y=""):
    reader = csv.reader(io.StringIO(text, newline=""), delimiter="\t" if tsv else ",", strict=True)
    try:
        header = [s.strip() for s in next(reader)]
        require(0 < len(header) <= 80 and all(s and len(s) <= 100 for s in header)
                and len(set(header)) == len(header), "HEADER", "请检查列名、列数或分隔符")
        require((not x and not y) or (x in header and y in header and x != y), "COLUMN", "请指定两个不同的现有列名")
        values = [[] for _ in header]
        invalid = [0] * len(header)
        pairs = []
        n = wrong = 0
        xi, yi = (header.index(x), header.index(y)) if x else (0, 0)
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                wrong += 1
                continue
            n += 1
            nums = [_num(v) for v in row]
            for j, v in enumerate(nums):
                if v is not None:
                    values[j].append(v)
                else:
                    invalid[j] += 1
            if x and nums[xi] is not None and nums[yi] is not None:
                pairs.append([nums[xi], nums[yi]])
    except (StopIteration, csv.Error):
        raise Fault("FORMAT", "表格为空或格式不受支持") from None
    require(n, "EMPTY", "未读取到有效数据行")
    columns = []
    for i, a in enumerate(values):
        item = {"name": header[i], "numeric": len(a), "missing_or_nonnumeric": invalid[i]}
        if a:
            item.update(min=min(a), max=max(a), mean=statistics.fmean(a),
                        sample_sd=statistics.stdev(a) if len(a) > 1 else None)
        columns.append(item)
    result = {"rows": n, "ragged_rows_excluded": wrong, "columns": columns,
              "note": "按原始列名和单位；各列仅对有限数值计算，标准差分母为 n−1。"}
    if x:
        require(pairs, "EMPTY", "所选列没有可用数值对")
        idx = list(range(len(pairs))) if len(pairs) <= 80 else [round(i*(len(pairs)-1)/79) for i in range(80)]
        result["plot"] = {"x": x, "y": y, "paired": len(pairs), "points": [pairs[i] for i in idx],
                          "sampled": len(idx) < len(pairs)}
    return result


FLOAT = r"[-+]?(?:[0-9]*\.[0-9]+|[0-9]+\.?)(?:[Ee][+-]?[0-9]+)?"
LOAD = re.compile(r"average\s+loading\s+(absolute|excess)\s*\[([^\]]+)\]\s*[:=]?\s*("+FLOAT+r")(?:\s*(?:\+/-|±)\s*("+FLOAT+r"))?", re.I)
COND = re.compile(r"(?:external\s+)?(temperature|pressure)\s*(?:\[([^\]]+)\])?\s*[:=]\s*("+FLOAT+r")(?:\s*\[([^\]]+)\])?", re.I)
COMP = re.compile(r"\bcomponent\s+(\d+)\s*\[([^\]]+)\]", re.I)


def raspa(text):
    component = None
    conditions, loadings, warnings = [], [], []
    total = 0
    for line_no, s in enumerate(text.splitlines(), 1):
        if m := COMP.search(s):
            component = m[2][:80]
        if (m := COND.search(s)) and len(conditions) < 24:
            conditions.append({"line": line_no, "name": m[1], "value": _num(m[3]), "unit": m[2] or m[4] or None})
        if m := LOAD.search(s):
            total += 1
            if len(loadings) < 48:
                loadings.append({"line": line_no, "component": component, "quantity": m[1].lower(),
                                 "unit": m[2][:90], "value": _num(m[3]), "reported_plus_minus": _num(m[4])})
        elif "average loading" in s.lower() and len(warnings) < 12:
            warnings.append(line_no)
    require(total or conditions, "FORMAT", "未识别 RASPA 条件或平均吸附量，可改用逐行读取")
    return {"conditions": conditions, "loadings": loadings, "loading_matches": total,
            "unparsed_loading_lines": warnings, "note": "仅提取原文匹配值及行号。请核对组分分段、误差定义和单位，未推断选择性。"}


def analyze(path, text, kind, x="", y=""):
    if kind == "table":
        observations = table(text, tsv=path.lower().endswith(".tsv"), x=x, y=y)
    elif kind == "raspa":
        observations = raspa(text)
    elif kind in ("lammps","xvg"):
        observations = series(text,kind,x,y)
    elif kind == "errors":
        observations = parity(text,path.lower().endswith(".tsv"),x,y)
    elif kind == "paper":
        pages = [i for i, line in enumerate(text.splitlines(), 1) if re.fullmatch(r"===== 第 \d+ 页 =====", line)]
        sections = [{"line": n, "heading": s[:120]} for n, s in enumerate(text.splitlines(), 1)
                    if re.match(r"^(?:#{1,4}\s+|\d+(?:\.\d+)*[. ]\s*[A-Za-z一-龥]|Abstract\b|References\b|Conclusion|摘要|结论|参考文献)", s, re.I)][:32]
        dois = list(dict.fromkeys(v.rstrip(".;,") for v in re.findall(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]{2,160}", text, re.I)))
        observations = {"pages": len(pages) or None, "page_start_lines": pages[:200], "sections":sections,
                        "doi_candidates":dois[:20], "note":"仅按文本提取候选标题与 DOI，未联网校验。"}
    else:
        raise Fault("KIND", "未知分析类型")
    return {"path": path, "sha256": digest(text), "kind": kind, **observations}
