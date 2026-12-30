"""Project-local JS dependency copies and two fixed offline npm lifecycles."""
from __future__ import annotations
import json
import os
from pathlib import Path,PurePosixPath
import re
from .guard import Fault,require,local_path,linked
from .env_sources import directory,package_bytes,simple,DENY
from . import local_tests as rt,drive_paths as dp

BINS={"tsc":"typescript","vite":"vite","vitest":"vitest","jest":"jest","mocha":"mocha",
      "vue-tsc":"vue-tsc","rollup":"rollup","webpack":"webpack","tsup":"tsup","esbuild":"esbuild",
      "next":"next","react-scripts":"react-scripts","tsc-alias":"tsc-alias","eslint":"eslint",
      "prettier":"prettier","ts-node":"ts-node","tsx":"tsx","ava":"ava","parcel":"parcel"}
KNOWN_CONFIG=("tsconfig.json","tsconfig.app.json","tsconfig.node.json","tsconfig.build.json",
              "tsconfig.spec.json","tsconfig.base.json","tsconfig.test.json","jsconfig.json",
              *(f"{prefix}.config.{ext}" for prefix in ("vitest","vite","jest","rollup","webpack",
                 "postcss","tailwind","next","babel") for ext in ("js","mjs","ts","cjs","mts","cts")))
INVALID="仅支持已有 package.json 中的离线 test 或 build 脚本。脚本须使用本地 Node、测试或构建工具，不能安装依赖、联网、注入环境、执行任意 Shell 或启动常驻服务"
PACKAGE=re.compile(r"(?:@[a-zA-Z0-9][\w.-]*/)?[a-zA-Z0-9_][\w.-]{0,140}")
COMPONENT=re.compile(r"[a-zA-Z0-9_@\u0080-\uffff][\w@.=-]{0,159}")


def relative_cli(name):
    parts=name.removeprefix("./").split("/")
    return len(parts)<=14 and all(COMPONENT.fullmatch(x) and simple(x) for x in parts)


def npm_root():
    exe=rt.node_exe()
    require(exe,"NODE","未找到本机 Node.js")
    try:
        npm=local_path(exe.parent/"node_modules/npm")
        local_path(npm/"bin/npm-cli.js")
        version=json.loads(package_bytes(npm/"package.json"))["version"]
        require(re.fullmatch(r"(?:9|1[0-9])\.\d+\.\d+",version),"NPM","需要 Node.js 随附的 npm 9 或更高版本")
        return npm,version
    except (OSError,KeyError,TypeError,ValueError,Fault):
        raise Fault("NPM","未发现 Node.js 安装目录中的兼容 npm") from None


def parse_script(value):
    """No script text from the model. Validate the limited grammar before npm starts."""
    require(type(value) is str and 0<len(value)<=512 and not re.search(r'[^a-zA-Z0-9_ ./=@:+,*&-]',value)
            and not re.search(r'(?i)(?:https?:|file:|[a-z]:/|//|\.\.|(?:^|[ =])[/@]|%|[&]{3})',value),
            "SCRIPT_POLICY",INVALID)
    dp.protect_text(value)
    chain=value.split("&&")
    require(1<=len(chain)<=4 and all(x.strip() and "&" not in x for x in chain),"SCRIPT_POLICY",INVALID)
    selected=set()
    for command in chain:
        args=command.split()
        prog,*rest=args
        require(prog in BINS or prog=="node","SCRIPT_POLICY",INVALID)
        require(not any(x.startswith(("--inspect","--env-file","--require","--import","--experimental-loader",
                   "--eval","--print","--watch","--run=","--include","--node-options","--script-shell","--preview",
                   "--registry","--exec","--open","--serve","--shell","--config-loader","--init"))
                   or x in ("-e","--run","-p:","-r","-w","serve","dev","start","install","preview")
                   for x in rest),"SCRIPT_POLICY",INVALID)
        if prog=="node":
            require(rest and (rest[0]=="--test" or relative_cli(rest[0]) and
                       rest[0].lower().endswith((".js",".mjs",".cjs"))),"SCRIPT_POLICY",INVALID)
        else:
            if prog in {"vite","next"}:require(rest and rest[0]=="build","SCRIPT_POLICY",INVALID)
            if prog=="react-scripts":require(rest and rest[0] in ("test","build"),"SCRIPT_POLICY",INVALID)
            selected.add(prog)
    return selected


def normalize(script,modules=None):
    # Node on restricted Windows volumes cannot spawn its usual nested test worker.
    # Run the same suite in one Node process, with machine-readable TAP.
    parts=[]
    for action in script.split("&&"):
        argv=action.split()
        if argv[:2]==["node","--test"]:
            require(not any(x.startswith(("--test-reporter","--test-isolation")) for x in argv[2:]),
                    "SCRIPT_POLICY","Node 测试由隔离运行器指定单进程和 TAP 输出")
            argv[2:2]=["--test-isolation=none","--test-reporter=tap"]
        if argv[0]=="vitest":
            if len(argv)==1 or argv[1].startswith("-"):argv.insert(1,"run")
            require(argv[1]=="run" and not any(x.startswith(("--pool","--maxWorkers","--max-workers",
                    "--minWorkers","--min-workers","--fileParallelism")) for x in argv),
                    "SCRIPT_POLICY","Vitest 仅支持离线 run，工作线程数由隔离环境设定")
            argv.extend(["--pool=threads","--maxWorkers=1","--no-file-parallelism"])
        if argv[0]=="jest" and not set(argv)&{"--runInBand","-i"}:
            require(not any(x.startswith(("--maxWorkers","-w")) for x in argv),
                    "SCRIPT_POLICY","Jest 仅支持离线单进程")
            argv.append("--runInBand")
        if modules is not None and argv[:2]==["vite","build"]:
            # This is a unique, temporary tree. Vite 8's duplicate-process check
            # tries to launch PowerShell on Windows. Opt out of that check only
            # in the private copy, and only if the installed CLI supports it.
            cli=modules/"vite/dist/node/cli.js"
            if (cli.is_file() and cli.stat().st_size<2*1024**2 and b"--bypass-lock" in cli.read_bytes()
                    and "--bypass-lock" not in argv):
                argv.append("--bypass-lock")
        parts.append(" ".join(argv))
    return " && ".join(parts)


def manifest(inputs):
    text=inputs.text("package.json")
    if text is None:return {}
    try:
        data=json.loads(text)
        require(isinstance(data,dict) and isinstance(data.get("scripts",{}),dict),"PACKAGE","package.json 结构无效")
        return data
    except (ValueError,RecursionError):
        raise Fault("PACKAGE","请先修复 package.json 的 JSON 语法") from None


def describe(inputs):
    data=manifest(inputs)
    result={}
    for key in ("test","build"):
        if key not in data.get("scripts",{}):
            result[key]="missing"
            continue
        try:
            parse_script(data["scripts"][key])
            normalize(data["scripts"][key])
        except Fault:result[key]="restricted"
        else:result[key]="available"
    try:_,ver=npm_root()
    except Fault:ver=None
    modules=inputs.root/"node_modules"
    status="missing"
    if os.path.lexists(modules):
        try:
            local_path(modules)
            status="present" if modules.is_dir() else "invalid"
        except (Fault,OSError):status="linked"
    return {**result,"node_modules":status,"npm":ver,"package_json":bool(data),"offline":True,
            "lifecycle_hooks":False,"build_output":"temporary"}


def write_meta(inputs,stage,actions):
    project=stage/"project"
    data=manifest(inputs)
    selected=set()
    scripts={}
    for action in actions:
        require(action in {"test","build"},"SCRIPT_POLICY",INVALID)
        value=data.get("scripts",{}).get(action)
        require(value,"NPM_SCRIPT","package.json 未定义所需的 "+action+" 脚本")
        selected.update(parse_script(value))
        scripts[action]=normalize(value,project/"node_modules")
    if data:
        staged={k:v for k,v in data.items() if k in ("name","version","type","main","module","exports",
                 "imports","private","browser","types","engines","sideEffects","browserslist")}
        for k in ("dependencies","devDependencies","peerDependencies","optionalDependencies"):
            table=data.get(k)
            if type(table) is dict:
                staged[k]={n:v for n,v in table.items() if PACKAGE.fullmatch(n) and
                     isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9~>=^*.| +<-]{1,150}",v)}
        staged["scripts"]=scripts
        (project/"package.json").write_text(json.dumps(staged,ensure_ascii=False),encoding="utf8")
    for config in KNOWN_CONFIG:
        raw=inputs.text(config)
        if raw is None:continue
        output=project/config
        if output.exists():require(output.read_text(encoding="utf8")==raw,"CHANGED","配置已改变")
        else:output.write_text(raw,encoding="utf8")
    return selected


def library(p,folder):
    if folder:return p.name.casefold() not in {"coverage","docs","examples","__tests__","benchmarks"}
    return p.suffix.lower() in {"",".js",".json",".mjs",".cjs",".ts",".mts",".cts",".jsx",".tsx",
            ".d.ts",".css",".scss",".sass",".vue",".html",".node",".wasm",".svg",".woff",".woff2",
            ".less",".txt",".xml",".yaml",".yml",".dat",".md",".ttf",".map",".png",".jpg",".gif",".webp"}


def shim(modules,tool):
    package=BINS[tool]
    root=modules/package
    require((root/"package.json").is_file(),"NODE_MODULES",f"缺少本地工具 {tool}，未安装或联网查找依赖")
    try:
        manifest=json.loads(readable(root/"package.json"))
        target=manifest["bin"]
        if type(target) is dict:target=target.get(tool)
        require(type(target) is str and relative_cli(target) and
                (root/target).is_file(),"NODE_MODULES","本地工具的 JavaScript 入口无效")
        require(target.isascii(),"NODE_MODULES","仅支持 ASCII 工具入口")
        target=target.removeprefix("./").replace("/","\\")
    except (KeyError,TypeError,ValueError,OSError):
        raise Fault("NODE_MODULES","无法解析已安装工具入口") from None
    # Recreate the one required npm shim. Never run .bin/*.cmd from the project.
    bin_dir=modules/".bin"
    bin_dir.mkdir(exist_ok=True)
    cmd='@node -- "%~dp0..\\'+package+'\\'+target+'" %*\r\n'
    (bin_dir/(tool+".cmd")).write_text(cmd,encoding="ascii",newline="")


def readable(path):
    return path.read_text(encoding="utf-8-sig")


def prepare(inputs,stage,actions):
    exe,args=rt.prepare(stage,"node")
    for key in actions:
        value=manifest(inputs).get("scripts",{}).get(key)
        require(value,"NPM_SCRIPT","package.json 未定义所需的 "+key+" 脚本")
        parse_script(value)
        normalize(value)
    src=inputs.root/"node_modules"
    modules=stage/"project"/"node_modules"
    if inputs.presence(src):
        require(local_path(src)==src and src.is_dir(),"NODE_MODULES",DENY)
        inputs.copy_tree(src,modules,library,strict=True)
    selected=write_meta(inputs,stage,actions)
    for tool in selected:shim(modules,tool)
    version=None
    if actions:
        npm,version=npm_root()
        inputs.copy_tree(npm,stage/"npm",library)
        args=["--preserve-symlinks","--preserve-symlinks-main",str(stage/"npm"/"bin"/"npm-cli.js")]
    return exe,args,version


def npm_args(base,action):
    require(action in {"test","build"},"SCRIPT_POLICY",INVALID)
    return [*base,*(["test"] if action=="test" else ["run","build"]),
            "--ignore-scripts","--offline","--no-audit","--no-fund","--loglevel=error"]
