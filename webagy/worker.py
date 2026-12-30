"""Fixed checks only. No import, compile-to-bytecode or eval of any supplied program."""
import ast
import io
import json
import math
import os
import sys


def memory_limit():
    if os.name == "nt":
        import ctypes as ct
        from ctypes import wintypes as wt
        dll = ct.WinDLL("kernel32", use_last_error=True)
        dll.CreateJobObjectW.restype = wt.HANDLE
        job = dll.CreateJobObjectW(None, None)
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on 64-bit Windows.
        if not job or ct.sizeof(ct.c_void_p) != 8:
            raise RuntimeError
        info = ct.create_string_buffer(144)
        ct.c_uint32.from_buffer(info, 16).value = 0x100
        ct.c_uint64.from_buffer(info, 112).value = 384 * 1024 * 1024
        if (not dll.SetInformationJobObject(wt.HANDLE(job), 9, ct.byref(info), len(info))
                or not dll.AssignProcessToJobObject(wt.HANDLE(job), wt.HANDLE(-1))):
            raise RuntimeError
    else:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (384*1024*1024, 384*1024*1024))


def arithmetic(node, var, value, depth=0):
    if depth > 10:
        raise ValueError
    if isinstance(node, ast.Name) and node.id == var:
        return value
    if isinstance(node, ast.Constant) and type(node.value) in (int, float) and abs(node.value) <= 1e12:
        return float(node.value)
    if isinstance(node, ast.BinOp):
        l = arithmetic(node.left, var, value, depth+1)
        r = arithmetic(node.right, var, value, depth+1)
        if isinstance(node.op, ast.Mult):
            return l*r
        if isinstance(node.op, ast.Div):
            return l/r
        if isinstance(node.op, ast.Add):
            return l+r
        if isinstance(node.op, ast.Sub):
            return l-r
    raise ValueError


def pressure(src):
    tree = ast.parse(src)
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "pa_to_bar"]
    if len(fns) != 1:
        raise ValueError
    f = fns[0]
    if (len(f.args.args) != 1 or len(f.body) != 1 or not isinstance(f.body[0], ast.Return)
            or f.decorator_list or f.args.defaults or f.args.kwonlyargs or f.args.posonlyargs
            or f.args.kwarg or f.args.vararg):
        raise ValueError
    rows = []
    for pa in (0, 1, 50, 1000, 100000, 303975, 1000000, 12500000):
        got = arithmetic(f.body[0].value, f.args.args[0].arg, float(pa))
        expected = pa / 1e5
        if not math.isfinite(got):
            raise ValueError
        rows.append({"Pa":pa,"expected_bar":expected,"actual_bar":got,
                     "pass":math.isclose(got, expected, rel_tol=1e-12, abs_tol=1e-14)})
    return {"total":len(rows), "passed":sum(r["pass"] for r in rows), "cases":rows,
            "scope":"仅验证 pa_to_bar 的单条四则运算返回式，不运行项目代码。"}


def main():
    memory_limit()
    data = sys.stdin.buffer.read(16*1024*1024+1)
    if sys.argv[1] == "pdf":
        import sysconfig
        sys.path.append(sysconfig.get_paths()["purelib"])
        from pypdf import PdfReader
        pdf = PdfReader(io.BytesIO(data), strict=False)
        if pdf.is_encrypted or not 0 < len(pdf.pages) <= 200:
            raise ValueError
        pages = []
        size = 0
        for i, page in enumerate(pdf.pages, 1):
            value = page.extract_text() or ""
            size += len(value)
            if size > 768 * 1024:
                raise ValueError
            pages.append(f"===== 第 {i} 页 =====\n{value}")
        if not size:
            raise ValueError
        return {"text":"\n\n".join(pages)}
    files = json.loads(data)
    if sys.argv[1] == "pressure":
        return pressure(next(iter(files.values())))
    if sys.argv[1] != "syntax":
        raise ValueError
    errors = []
    for name, src in files.items():
        try:
            ast.parse(src)
        except SyntaxError as e:
            errors.append({"path":name, "line":e.lineno,"column":e.offset,"message":e.msg[:160]})
    return {"total":len(files), "passed":len(files)-len(errors), "errors":errors[:24],
            "scope":"Python AST 语法检查，不执行导入或测试代码。"}


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except Exception:
        print('{"error":"invalid_or_limit"}')
