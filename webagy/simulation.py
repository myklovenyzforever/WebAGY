"""Small, deterministic extractors. No force field, simulator, network or inference service."""
import csv
import io
import math
import re
import statistics

from .guard import Fault, require


def number(s):
    try:
        f=float(s)
    except (ValueError, TypeError):
        return None
    return f if math.isfinite(f) and abs(f)<=1e140 else None


def parity(text,tsv,actual,pred):
    """Two named columns, in the same units, supplied by the user."""
    try:
        r=csv.reader(io.StringIO(text,newline=""),delimiter="\t" if tsv else ",",strict=True)
        names=[v.strip() for v in next(r)]
        require(actual and pred and actual!=pred and names.count(actual)==1 and names.count(pred)==1,
                "COLUMN","请提供不同且唯一的参考列名和预测列名，先核对两列单位一致")
        ai,pi=names.index(actual),names.index(pred)
        good=[]; excluded=0
        for lineno,row in enumerate(r,2):
            if len(row)!=len(names):
                excluded+=1
                continue
            a,p=number(row[ai]),number(row[pi])
            if a is None or p is None:
                excluded+=1
                continue
            good.append((a,p,p-a,lineno))
    except (csv.Error, StopIteration):
        raise Fault("FORMAT","表格为空或格式异常") from None
    require(good,"EMPTY","没有有效的成对数值")
    err=[v[2] for v in good]
    mean=statistics.fmean(x[0] for x in good)
    sst=math.fsum((x[0]-mean)**2 for x in good)
    sse=math.fsum(e*e for e in err)
    worst=max(good,key=lambda x:abs(x[2]))
    r2=1-sse/sst if sst>0 else None
    return {"reference":actual, "prediction":pred, "paired":len(err),"excluded":excluded,
        "mae":statistics.fmean(map(abs,err)), "rmse":math.sqrt(sse/len(err)), "bias":statistics.fmean(err),
        "r2":r2 if r2 is not None and math.isfinite(r2) else None,
        "max_abs":abs(worst[2]), "worst_record":worst[3],
        "plot":sample([(v[0],v[1]) for v in good],actual,pred),
        "note":"残差等于预测减参考，指标按所选标量列统计。假定两列单位相同，未做逐原子归一化或向量合成。参考无变化时 R² 未定义。"}


def sample(points,x,y):
    length=len(points)
    indices=range(length) if length<=80 else [round(i*(length-1)/79) for i in range(80)]
    return {"x":x,"y":y,"paired":length,"sampled":length>80,"points":[list(points[i]) for i in indices]}


def series(text,kind,x="",y=""):
    """Select exactly one thermo block or XVG dataset; never join restarts by row number."""
    lammps=kind=="lammps"
    blocks=[]
    names=None
    rows=[]
    labels={}
    warnings=[]
    total=0

    def close():
        nonlocal rows,names
        if names and rows:
            blocks.append((names,rows))
        names=None;rows=[]

    for n,raw in enumerate(text.splitlines(),1):
        line=raw.strip()
        if not line or line.startswith("#"):continue
        if lammps:
            if line.startswith("Step ") or line.startswith("Step\t"):
                close();names=line.split();continue
            if line.startswith(("WARNING","ERROR")) and len(warnings)<10:
                warnings.append(n)
            if names is None:continue
            if line.startswith(("Loop time","Total wall time","ERROR")):
                close();continue
        else:
            if line.startswith("&"):
                close();continue
            if line.startswith("@"):
                if m:=re.match(r'@\s*(xaxis|yaxis|s[0-9]+)\s+(?:label|legend)\s+"([^"]{1,100})"',line):
                    labels[m[1]]=m[2]
                continue
        cells=line.split()
        if not lammps and names is None:
            names=[labels.get("xaxis","x")]+[labels.get("s"+str(i),labels.get("yaxis","y") if len(cells)==2 else "s"+str(i))
                   for i in range(len(cells)-1)]
        if len(cells)!=len(names) or len(names)<2:
            if len(warnings)<10 and n not in warnings:warnings.append(n)
            continue
        require(len(names)<=60 and all(len(x)<=120 for x in names), "COLUMNS","数据列过多或列名过长")
        cells=[number(v) for v in cells]
        if cells[0] is None:
            if len(warnings)<10 and n not in warnings:warnings.append(n)
            continue
        rows.append((n,cells));total+=1
        require(total<=100000,"SIZE","记录太多，请缩小范围")
    close()
    require(blocks,"FORMAT","未识别到含数据行的 Step 表头或 XVG 数据集")
    names,rows=blocks[-1]
    x=x or names[0];y=y or names[1]
    require(x!=y and names.count(x)==1 and names.count(y)==1,"COLUMN","请核对选取的两列是否唯一且存在")
    a,b=names.index(x),names.index(y)
    pairs=[(v[a],v[b]) for _,v in rows if v[a] is not None and v[b] is not None]
    require(pairs,"EMPTY","选定列没有完整数值对")
    vals=[v[1] for v in pairs]
    return {"blocks":len(blocks),"columns":names,"first_line":rows[0][0],"last_line":rows[-1][0],
            "rows":len(rows),"excluded_pairs":len(rows)-len(vals),"warning_lines":warnings,
            "x_monotonic":all(pairs[i][0]>=pairs[i-1][0] for i in range(1,len(pairs))),
            "min":min(vals),"max":max(vals),"mean":statistics.fmean(vals),"last":vals[-1],
            "plot":sample(pairs,x,y),
            "note":"仅统计最后一个有数据的区段，不拼接重启或不同数据集。保留原始列名，未推断单位、平衡区间或收敛性。"}
