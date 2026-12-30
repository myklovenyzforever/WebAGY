"""Fixed CPython launchers for offline project tests. Identifiers and config never become code."""
from __future__ import annotations
import configparser
import fnmatch
import json
from pathlib import PurePosixPath
import re
from . import dev_runtime as runtime,env_python as python,local_tests as rt
from .guard import Fault,require

# Low-integrity files in this disposable directory must inherit the SID ACL.
# The parent process and installation ACLs are never changed.
START=r"""
import sys,os,tempfile
from pathlib import Path
_base=Path(sys.executable).parent
_tmp=str(_base.parent/"scratch")
for _var in ("TMP","TEMP","TMPDIR"):os.environ[_var]=_tmp
tempfile.tempdir=_tmp
_mkdir=os.mkdir
def _inherited_temp_dir(path,mode=0o777,*,dir_fd=None):
    if mode==0o700 and dir_fd is None:
        value=os.path.normcase(os.path.abspath(os.fsdecode(path)))
        if value.startswith(os.path.normcase(_tmp)+os.sep):mode=0o777
    return _mkdir(path,mode,dir_fd=dir_fd)
os.mkdir=_inherited_temp_dir
if (_base/"Library"/"bin").is_dir():_dll=os.add_dll_directory(str(_base/"Library"/"bin"))
if (_base.parent/"runner").is_dir():sys.path.append(str(_base.parent/"runner"))
sys.path.append(str(_base/"Lib"/"site-packages"))
if os.path.isdir("src"):sys.path.insert(0,os.path.abspath("src"))
"""
PYTEST=r"""
import json
import pytest
class Result:
    def __init__(self):
        self.status={}
        self.errors=0
        self.collected=0
    def pytest_collection_finish(self,session):
        self.collected=len(session.items)
    def pytest_collectreport(self,report):
        if report.failed:self.errors+=1
    def pytest_runtest_logreport(self,report):
        if report.failed:
            self.status[report.nodeid]="failed" if report.when=="call" else "errors"
        elif report.skipped:
            self.status.setdefault(report.nodeid,"expected_failures" if hasattr(report,"wasxfail") else "skipped")
        elif report.when=="call":
            self.status.setdefault(report.nodeid,"unexpected" if hasattr(report,"wasxfail") else "passed")
    def summary(self):
        counts={k:list(self.status.values()).count(k) for k in ("passed","failed","errors","skipped","expected_failures","unexpected")}
        counts["total"]=max(self.collected,len(self.status))
        counts["errors"]+=self.errors+max(0,self.collected-len(self.status))
        counts["version"]=pytest.__version__
        return counts
record=Result()
sys.path.insert(0,os.getcwd())
opts=["-q","--tb=short","--color=no","--disable-warnings","--maxfail=20","-p","no:cacheprovider",
      "-c","pytest.ini","--rootdir=."]
if sys.argv[1]:opts.extend(["--","./"+sys.argv[1]])
rc=pytest.main(opts,plugins=[record])
print("\n__WEBAGY_PYTEST__"+json.dumps(record.summary()),flush=True)
sys.exit(int(rc))
"""


def options(inputs):
    """Honor discovery settings. Never forward addopts, plugin lists or external paths."""
    raw=inputs.text("pytest.ini")
    if raw is None:raw=inputs.text(".pytest.ini")
    if raw is None:
        tool=python.project_toml(inputs).get("tool",{})
        section=tool.get("pytest",{}) if isinstance(tool,dict) else {}
        settings=section.get("ini_options",section) if isinstance(section,dict) else {}
    else:
        ini=configparser.ConfigParser(interpolation=None)
        try:ini.read_string(raw)
        except configparser.Error:raise Fault("PYTEST_CONFIG","pytest.ini 语法错误") from None
        settings=dict(ini["pytest"]) if "pytest" in ini else {}
    require(isinstance(settings,dict),"PYTEST_CONFIG","pytest 配置无效")
    projected=[]
    for key in ("testpaths","pythonpath","python_files","python_classes","python_functions"):
        if key not in settings:continue
        items=settings[key]
        if isinstance(items,str):items=items.split()
        require(isinstance(items,list) and 0<len(items)<=40,"PYTEST_CONFIG","测试发现规则应为简短的相对路径或名称")
        for value in items:
            require(type(value) is str and re.fullmatch(r"[\w.*/-]{1,150}",value)
                    and not value.startswith(("/","-")) and ".." not in PurePosixPath(value).parts
                    and not any(p.startswith(".") or p.lower() in {"node_modules","venv","env","conda"}
                                for p in PurePosixPath(value).parts),"PYTEST_CONFIG","测试发现规则仅接受项目内的路径或名称")
        projected.append(key+" = "+" ".join(items))
    return "[pytest]\n"+"\n".join(projected)+"\n"


def configure(inputs,stage,files):
    project=stage/"project"
    (project/"pytest.ini").write_text(options(inputs),encoding="utf8")
    dirs={p for name in files if name.endswith(".py") for p in PurePosixPath(name).parents}
    require(len(dirs)<650,"PYTEST_CONFIG","含有过多 Python 子目录，请缩小执行范围")
    support={}
    for folder in sorted(dirs):
        inputs.stop()
        name=(folder/"conftest.py").as_posix()
        text=inputs.text(name)
        if text is not None:
            require(len(support)<100,"PYTEST_CONFIG","测试夹具过多，请选择更小的目录")
            support[name]=text
            with (project/name).open("x",encoding="utf8") as f:f.write(text)
    return {**files,**support}


def locked_test(inputs,name):
    """Project-specific discovery can include spec_*.py or other non-default test names."""
    if not name.lower().endswith(".py"):return False
    value=options(inputs)
    for line in value.splitlines():
        if line.startswith("python_files = "):
            return any(fnmatch.fnmatchcase(PurePosixPath(name).name,pattern) or
                       fnmatch.fnmatchcase(name,pattern) for pattern in line.partition(" = ")[2].split())
    return False


def command(suite,entry,args,test):
    cmd=["-I","-B","-S","-u","-X","utf8","-c"]
    if entry:
        return [*cmd,START+rt.entry_args("python",entry)[-2],"./"+entry,*args]
    if suite=="pytest":return [*cmd,START+PYTEST,test]
    loader=runtime._python_tests(test).replace("\n","\n    ")
    unittest=rt.PYTHON.replace("tests=unittest.defaultTestLoader.discover('.',top_level_dir='.')",loader)
    return [*cmd,START+unittest,test]


def parse(code,text,stage):
    log,sep,line=text.rstrip().rpartition("__WEBAGY_PYTEST__")
    require(sep and len(line)<1000,"PYTEST","未收到 pytest 结束摘要")
    data=json.loads(line)
    counts={key:data[key] for key in ("total","passed","failed","errors","skipped","expected_failures","unexpected")}
    require(all(type(v) is int and 0<=v<=1000000 for v in counts.values())
            and re.fullmatch(r"[0-9A-Za-z.+_-]{1,40}",data["version"]),"PYTEST","pytest 摘要格式无效")
    ok=not code and counts["total"]>0 and counts["passed"]==counts["total"] and sum(counts.values())==2*counts["total"]
    return dict(**counts,state="ok" if ok else "failed",log=rt.sanitize(log.strip(),stage),
                pytest_version=data["version"])
