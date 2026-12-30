"""Create public source, portable and installer artifacts from an allowlist."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import re
import zipfile
from pathlib import Path
from datetime import datetime,timezone
from webagy import __version__
from webagy.guard import ROOT,linked


OUT=ROOT/"out"
DIRS={
    "docs/images":{".png"},
    "webagy":{".py",".cjs"},"tests":{".mjs",".py"},"desktop":{".cs"},"tools":{".py",".ps1",".mjs"},
    "ui":{".html",".mjs",".css",".svg"},"companion":{".js",".png",".json",".mjs",".html",".css"},
    "examples/MOF 吸附":{".py",".md",".output",".csv"},
    "examples/吸附筛选":{".py",".md",".csv"},
}
PUBLIC=["README.md",".gitignore","requirements.txt","SECURITY.md","CHANGELOG.md","docs/从源码构建.md","WebAGY.exe","WebAGY.Native.exe","local.webagy.companion.json","assets/WebAGY.ico","docs/连续开发与测试.md",
        "docs/这台电脑.md","docs/免导入开发.md","docs/Development-tools.json","docs/MCP-v2-tools.json","docs/Files-tools.json",
        "docs/接入与权限.md","docs/日常连接与停用.md","docs/架构与风险.md","docs/验收.md","docs/接口与参考.md","docs/MCP-tools.json",
        "docs/MCP-v3-tools.json","docs/本机项目环境.md","docs/对话与轮次.md",
        "docs/安装与首次使用.md","docs/cloudflared-LICENSE.txt","tools/setup-lock.json","runtime/THIRD-PARTY.json"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runtime_entries():
    root=ROOT/"runtime"
    assert root.is_dir() and not linked(root.lstat())
    result={}
    for path in sorted(root.rglob("*")):
        # Compiled caches, pip launchers and direct_url metadata carry build paths.
        if "__pycache__" in path.parts or path.name=="direct_url.json" or path.suffix in (".pyc",".pyo"):continue
        if (root/"python"/"Scripts") in path.parents:continue
        if path.is_file():
            rel=path.relative_to(ROOT).as_posix()
            assert not linked(path.lstat()) and path.stat().st_nlink==1
            assert not any(part in ("__pycache__",) for part in path.relative_to(root).parts)
            result[rel]=path
    return result


def check_public(entries):
    private=[str(ROOT),ROOT.as_posix(),str(Path.home()),Path.home().as_uri()]
    needles=[s.lower().encode(enc) for s in private for enc in ("utf8","utf-16le")]
    secrets=re.compile(rb"(?:github_pat_[a-z0-9_]{30,}|gh[pousr]_[a-z0-9]{32,}|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|AIza[A-Za-z0-9_-]{34,})")
    for name,path in entries.items():
        parts=tuple(p.lower() for p in path.relative_to(ROOT).parts)
        if any(k in parts for k in ("local",".git","__pycache__","node_modules")) or path.name in (".env","tunnel.dpapi","owner.json","online.json") or path.suffix in (".sqlite3",".db",".log",".dpapi",".pfx",".key"):
            raise RuntimeError("Unexpected private file: "+name)
        raw=path.read_bytes()
        lower=raw.lower()
        if any(x in lower for x in needles) or (not name.startswith("runtime/") and secrets.search(raw)):
            raise RuntimeError("Potential private material in "+name)


def build_installer(entries):
    from tools.build_installer import build
    destination=OUT/("WebAGY-Setup-"+__version__+".exe")
    result=build(sorted(entries.items()),destination)
    result["name"]=destination.name
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verified-wasi",action="store_true")
    args=parser.parse_args()
    p=json.loads((OUT/"python-checks.json").read_text(encoding="utf-8"))
    js=(OUT/"companion-checks.txt").read_text(encoding="utf-8-sig")
    desktop=json.loads((OUT/"desktop-test"/"result.json").read_text(encoding="utf-8-sig"))
    reference=json.loads((OUT/"desktop-test"/"reference.json").read_text(encoding="utf-8-sig"))
    assert reference["ok"] and len(reference["passed"])>=328
    passed=int(re.search(r"pass (\d+)",js).group(1))
    assert p["tests"]>=325 and not p["skipped"] and passed>=55 and "fail 0" in js
    assert sum(".test_setup." in t for t in p["passed"])>=12
    assert sum(".test_observed." in t for t in p["passed"])>=16
    assert sum(".test_task_paths." in t for t in p["passed"])>=16
    assert sum(".test_history_14." in t for t in p["passed"])>=7
    assert sum(".test_execution_guard." in t for t in p["passed"])>=18
    assert sum(".test_turn_trace." in t for t in p["passed"])>=8
    assert sum(".test_history_bin." in t for t in p["passed"])>=11
    assert sum(".test_quota_click." in t for t in p["passed"])>=2
    assert sum(".test_disk_history." in t for t in p["passed"])>=12
    assert sum(".test_environments." in t for t in p["passed"])>=31
    assert any(t.endswith(".test_74_concurrent_same_name_calls_without_reply_ids_bind_only_to_their_sent_path") for t in p["passed"])
    assert any(t.endswith(".test_busy_node_image_cleanup_keeps_timeout_and_runs_once") for t in p["passed"])
    assert len(set(p["tools"]))==48 and len(p["file_tools"])==13 and set(p["file_tools"])<set(p["tools"])
    assert sum(".test_devtools." in t for t in p["passed"])>=28
    assert len(p["development_tools"])==17 and set(p["development_tools"])<set(p["tools"])
    assert sum(".test_computer." in t for t in p["passed"])>=30
    assert sum(".test_computer.HttpFiles.test_unified_" in t for t in p["passed"])>=7
    assert desktop["ok"] and len(desktop["passed"])>=(434 if args.verified_wasi else 409)
    for r in (desktop,reference):
        assert {"确认后才创建并展示 v4 地址","首次使用五步与八项环境检查","预览不创建且清空输入框","生成连接码后立即显示"} <= set(r["passed"])
    usage=json.loads((OUT/"usage-dom-check.json").read_text(encoding="utf8"))
    assert usage["ok"] and len(usage["checks"])>=152
    assert {"Only the sent alias is reported without any prompt text or model marker",
        "User message alone can bind a task before a response exists","Task-only switch needs no further origin or prompt preview"} <= set(usage["checks"])
    assert {"Popup opt-in needs no additional origin","Turning off questions preserves the mirror",
            "Toggling off removes question but keeps receipt stream active","Active prompt opt-in sends only the matching question"}.issubset(usage["checks"])
    assert {"Visible sidebar titles and strict model operation receipts only",
            "Removing a sidebar item replaces the local list with the remaining title",
            "Collapsed sidebar never supplies an empty list","Disabling mirror releases all observers",
            "Retention requires explicit opt-in","Background switch can create and bind a page from a different tab"}.issubset(usage["checks"])
    assert {"Reader refuses chat path before inspecting any DOM","Hidden page suspends all DOM reads",
            "Closing usage page stops observations and sends no new reading",
            "Pinned hidden page delivers both changed cards before reactivation",
            "A confirmed absolute reset update does not count as a percentage change",
            "Pinned reader fully detaches on departure",
            "Reopened usage page supplies a fresh pair","Visible page resumes changed card",
            "Revoked permission before reading","Popup revoke clears switch"}.issubset(usage["checks"])
    core={"未指定读写盘时不能执行项目源码","免导入开发需明确确认所有对话和读写盘",
          "开发已开启时 GitHub 仍默认关闭","本机终端日志与测试结果按纯文本展示",
          "收回开发能力保留磁盘访问","关闭仓库查询保留本机开发",
          "区分全部和当前工作次数","用量页移除估算与平铺记录","顶栏和用量设置都有后台刷新按钮","合成点击不触发后台刷新","移除聊天输入，保留两档网页限额","中文两档额度快照","编辑保存到本地检查点",
          "统一连接默认关闭磁盘权限","模型与这台电脑提供同一版本化 MCP 地址","关联前可以本机核对磁盘但不能授权",
          "统一连接码与模型设置同步","取消注册立即作废统一连接码","升级提示区分移除和断开",
          "识别到新连接后自动核对两盘，默认不开放","全部读写只改变候选范围","调整盘权限后必须按新范围确认",
          "逐盘保存访问范围无需第二次关联","授权后显示每盘实际权限和只列盘验证","暂停磁盘保留项目和统一连接",
          "免工作引用的跨对话访问须单独开启","文件工作引用与撤销入口可见，外来路径仅作为文本",
          "复制地址仅准备注册，不会授权任何文件","模型连接设置可直接进入这台电脑",
          "用量悬浮层提供官方入口快捷键","合成点击不触发外部打开或切页",
          "跨对话历史文件在所属窗格打开，不替换主对话",
          "工作状态识别仅本机权限","调用历史内联核对当次测试输出","多文件保存只生成一个新版本",
          "同批保存实现和回归用例","全部保存不会提交另一条对话的缓冲区","标明关闭用量页后不再获取新百分比",
          "只收回 HTTP 工作权限并保持本机内容","无权限时不会复制无效的工作任务",
          "另一对话源码独立","重建分屏后找回编辑内容与光标","恢复编辑现场不自动写入",
          "顶栏双环与重置倒计时","顶栏显示两档剩余额度且旧消息不覆盖","切换账号位置时隐藏旧数",
          "单档到点隐藏旧数，另一档保持","本机注册撤销后隐藏读数","点击顶栏直达用量设置"}
    core.update({"本机环境默认关闭且依赖读写授权","勾选本机环境一次联动免导入开发与所有对话",
                 "撤回免导入开发同步取消环境权限并重置确认","本机环境范围保存后可核对且不溢出",
                 "区分项目测试计数、构建退出码与临时产物"})
    core.update({"侧栏区分真实对话标题与目录调用","网页对话只包含有编号的操作",
                 "目录时间线包含全部直接调用","对话显示最新三项独立复测","按需展开直接调用日志",
                 "后退恢复网页对话","用量汇总包含免导入开发","本机列表具备清除入口"})
    core.update({"按同一网页对话的两轮回复默认折叠","两轮分别核对五次与三次调用",
                 "对话右键提供本机删除且不混入项目菜单","删除对话同时移走关联记录并保留未归属",
                 "恢复后逐轮归属不变","目录右键只操作对应记录","删除目录记录不删除对话标题","彻底删除需再次核对"})
    core.update({"删除一轮保留同一对话其余轮次","移走一条调用保留其余七条"})
    core.update({"同目录区分本对话次数与目录全部次数","折叠时每轮仍标明项目目录"})
    core.update({"直接调用顶栏去掉两项并保留首尾导航","每轮显示对应的发起问题","网页对话右键有彻底删除",
                 "最近删除可一键清空","一键到底到达末行","一键到顶回到标题","可单独撤销本机归档",
                 "彻底删除一轮不进回收站","本机归档只提供可核对的轮次并显示提问"})
    core.update({"四次请求区分两条本机操作和两次复用","复用记录可查看不含原始编号的请求诊断",
                 "仅筛选复用时不把原始操作重复计数","完成归档自动退出选择模式"})
    core.update({"同目录双对话任务路径分组且不冒充网页轮次","任务路径区分进程启动次数并隔离另一对话的文件",
                 "对话侧栏提供复制与停用任务路径","停用全部路径需要确认"})
    core.update({"默认允许本机开发只预选既有读写范围，不把只读盘改为读写","明确区分本机自动放行与网页确认",
                 "提问靠右且位于折叠区之外，执行摘要靠左","本机摘要区分改动前的检查与写回验证",
                 "点构建结果展开到真实日志","右键复制本轮发起问题后菜单收起","点文件名定位到写回操作",
                 "无变化刷新保留展开的记录和键盘焦点","圆点导航将键盘焦点移到选定轮",
                 "跨对话拆分前核对任务数且不预选目的对话","长问题可无裁切地展开","连续成功读取合并，异常和测试独立显示"})
    core.update({"确认任务拆分后原处不再重复显示","手工拆分与自动任务分组独立计数",
                 "搜索归档组仅显示匹配的操作，不借用其他任务的问题或回执"})
    core.update({"普通提问按轮次展示并标明自动匹配，同项目另一条对话不混入",
        "展开调用可查看本机自动匹配的依据","自动推断不提供连带删除原始调用的入口",
        "取消整轮自动匹配后原始调用退回未归属"})
    assert {"The running reader submits a prompt even with no reply identifier",
            "Completed observation carries the same nonce and no answer text",
            "Visible WebAGY tool chip identifies a follow-up without a mention or receipt",
            "Returning after a hidden tab finished does not claim the entire hidden interval"} <= set(usage["checks"])
    assert "Collapsed navigation can bind only a visible task path and cannot prune or cite a reply" in usage["checks"]
    assert all(core.issubset(run["passed"]) for run in (desktop,reference))
    assert "只读工作续接不要求写入" in desktop["passed"]
    if args.verified_wasi:
        assert "结束前收到真实 WASI stdout" in desktop["passed"]
    restart=json.loads((OUT/"restart-check.json").read_text(encoding="utf8"))
    assert restart["ok"] and restart["process_starts"]==2 and len(restart["checks"])==5
    native=json.loads((OUT/"project-development-check.json").read_text(encoding="utf8"))
    assert native["unified_single_oauth"] and native["static_tools"]==48 and native["disk_write_undo"]
    assert native["project_protected_from_disk_write"] and native["project_runs_after_disk_pause"]
    assert native["desktop_retest_staged_python"] and native["desktop_retest_node_entry"] and native["desktop_retest_closed_denied"]
    assert native["metered_before_retest"]==4 and native["replayed"]==2
    assert native["editor_batch_staged_written_undo"] and native["ledger_metered_http"]==4
    assert native["undo_byte_exact"] and native["closed"] and native["entry_failed_with_tests_green_blocked"]
    assert native["node_writes_one_grant"]==14 and native["written"]==4
    assert [(r["passed"],r["total"]) for r in native["tests"]]==[(3,14),(10,14),(15,15),(15,15)]
    direct=json.loads((OUT/"direct-development-check.json").read_text(encoding="utf8"))
    assert direct["tools"]==48 and direct["python"]==[1,1,3] and direct["node"]==[0,1]
    assert direct["explicit_project_imports"]==direct["manual_work_references"]==0
    assert direct["nested_tests_block_publication"] and direct["selected_package_import"]
    assert len(direct["gh_help"])==4 and not direct["github_authenticated"] and not direct["real_google"]
    assert all(direct[k] for k in ("exact_retry","traceback","appcontainer","git_status","git_diff","batch_undo",
                                    "entry_and_single_file","live_output_before_exit","revoke_interrupts","disk_survives","stable_schema"))
    env=json.loads((OUT/"environments-check.json").read_text(encoding="utf8"))
    trials=env["duplicate_checks"]
    assert [(v["tool"],v["state"]) for v in trials]==[("run_pytest","ok"),("run_python_file","ok"),
        ("run_npm_test","ok"),("run_npm_build","failed"),("run_npm_build","ok")]
    assert all(v["requests"]==3 and v["starts"]==1 and v["private_handles"] for v in trials)
    assert env["venv"]==[1,1,2,2] and env["conda"]=="3.11.14" and env["automatic_science"]==2
    assert env["environment_grants"]==1 and env["manually_imported_projects"]==env["work_refs"]==0
    assert env["npm_test"]==[2,2] and env["outputs"]["files"]==1 and not env["outputs"]["retained"]
    assert env["vitest_passed"]==1 and env["frontend_output"]["files"]==2
    assert all(env[k] for k in ("polled","conda_dlls","conda_hardlinks","conftest","pytest_layout","protected_pth",
           "prefer_existing_pytest","replay","clean_build","blocked_build","host_files_protected","hooks_ignored"))
    for name,count in (("npm_windows",7),("vite_windows",2)):
        assert env[name]["observations"]>0 and not env[name]["visible"] and env[name]["launched"]==env[name]["closed"]==count
    children=env["children"]
    assert children["nested_streams"] and children["child_errors"] and children["timeout_clean"]
    window=children["windows"]
    assert window["launched"]==window["closed"]==2 and window["observations"] and not window["visible"]
    twin=json.loads((OUT/"twin-check.json").read_text(encoding="utf8"))
    assert twin["version"]==__version__ and twin["real_google"] is False and twin["polled"]
    assert twin["shared_physical_root"] and twin["printed_receipts"]==twin["intersection"]==twin["unassigned"]==0
    assert twin["left"]>0 and twin["right"]>0 and twin["replay_count"]==4
    assert twin["before"]==[[13,20,1],[7,10,1],[None,None,1]] and twin["after"]==[[20,20,0],[10,10,0],[None,None,0]]
    assert twin["windows"]["visible"]==0 and twin["windows"]["launched"]==twin["windows"]["closed"]==6
    assert twin["windows"]["python"]==4 and len(twin["changed"])==5
    natural=json.loads((OUT/"natural-check.json").read_text(encoding="utf8"))
    assert natural["version"]==__version__ and natural["real_google"] is False and natural["polled"]
    assert natural["shared_physical_root"] and natural["printed_receipts"]==natural["task_paths"]==0
    assert natural["left"]>=6 and natural["right"]>=7 and natural["replays"]==4
    assert natural["correct"]==natural["left"]+natural["right"] and natural["wrong"]==natural["intersection"]==0
    assert natural["total"]==natural["correct"]+natural["ambiguous"] and natural["ambiguous"]>=4
    assert natural["before"]==twin["before"] and natural["after"]==twin["after"] and natural["changed"]==twin["changed"]
    assert natural["windows"]["visible"]==0 and natural["windows"]["launched"]==natural["windows"]["closed"]==6
    assert natural["windows"]["python"]==4 and natural["shared_creations"]==1
    assert natural["launches"]=={"run_pytest":3,"run_npm_test":2,"run_npm_build":2,"apply_tested_patch":3}
    wasi=None
    if args.verified_wasi:
        result=json.loads((OUT/"development-loop-check.json").read_text(encoding="utf8"))
        counts=[[r["passed"],r["total"]] for r in result["tests"]]
        assert counts==[[3,14],[10,14],[15,15]] and result["independent"]["passed"]==12
        assert result["revoke_blocks_read"] and result["source_unchanged"] and result["rollback_new_revision"]==3
        wasi={"scope":result["scope"],"counts":counts,"independent":result["independent"],"time":result["time_utc"]}
    files=[ROOT/f for f in PUBLIC]
    for directory,suffixes in DIRS.items():
        folder=ROOT/directory
        assert not linked(folder.lstat())
        files.extend(f for f in folder.rglob("*") if f.is_file() and f.suffix in suffixes and f.name!="service-icon.mjs"
                     and not any(part in ("local","out","__pycache__",".git") for part in f.relative_to(ROOT).parts))
    files=sorted(files)
    for file in files:
        assert ROOT in file.resolve().parents and not linked(file.lstat()) and file.stat().st_nlink==1
        assert not any(p in ("local","out","design","__pycache__",".git") for p in file.relative_to(ROOT).parts)
        assert file.suffix not in (".db",".sqlite3",".pem",".key",".pfx",".log")
    assert (ROOT/"runtime/python/python.exe").is_file() and (ROOT/"runtime/wasi/wasmtime.dll").is_file()
    assert (ROOT/"runtime/bin/cloudflared-2026.12.2.exe").is_file()
    entries={f.relative_to(ROOT).as_posix():f for f in files}
    entries.update(runtime_entries())
    check_public(entries)
    manifest={name:sha(path) for name,path in entries.items()}
    summary={"version":__version__,"verified_at_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python":p,"companion":{"passed":passed,"scenarios":[l.split(" (")[0] for l in js.splitlines() if "✔" in l]},
        "desktop":{"assertions":len(desktop["passed"]),"checks":desktop["passed"]},
        "desktop_150_percent":{"assertions":len(reference["passed"]),"checks":reference["passed"]},
        "scope":"Offline only. No live Google / Cloudflare, browser extension installation, open port or Docker run.",
        "natural":natural,"twin":twin,"wasi":wasi,"project":native,"direct_development":direct,"environments":env,"restart":restart,"usage_dom":usage,"sha256":manifest}
    evidence=OUT/"evidence.json"
    evidence.write_text(json.dumps(summary,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    check_public({"docs/evidence.json":evidence})
    dest=OUT/("WebAGY-"+__version__+"-windows-x64.zip")
    with zipfile.ZipFile(dest,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=8) as z:
        for name,path in entries.items():
            z.write(path,"WebAGY/"+name)
        z.write(evidence,"WebAGY/docs/evidence.json")
    with zipfile.ZipFile(dest) as z:
        assert z.testzip() is None
        assert len(z.namelist())==len(entries)+1
        for name,h in manifest.items():
            assert hashlib.sha256(z.read("WebAGY/"+name)).hexdigest()==h
    installer=build_installer(entries)
    assert installer["version"]==__version__ and installer["files"]==len(entries)
    from tools.verify_installer import main as verify_installer
    verify_installer()
    verification=json.loads((OUT/"installer-check.json").read_text(encoding="utf8"))
    assert verification["ok"] and verification["sha256"]==installer["sha256"] and len(verification["checks"])>=10
    checksums=[sha(dest)+"  "+dest.name,sha(OUT/installer["name"])+"  "+installer["name"]]
    (OUT/"SHA256SUMS.txt").write_text("\n".join(checksums)+"\n",encoding="ascii")
    print(f"Verified {len(entries)+1} entries in {dest.name} ({dest.stat().st_size} bytes)")
    print(f"Built unsigned installer WebAGY-Setup-{__version__}.exe")


if __name__=="__main__":
    main()
