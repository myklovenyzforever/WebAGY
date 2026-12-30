"""Current-user registration of the one packaged Chrome Native Messaging host."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from .guard import DATA, ROOT, Fault, local_path, read_regular, require
from .native import ORIGIN

NAME = "local.webagy.companion"
KEY = "Software\\Google\\Chrome\\NativeMessagingHosts\\" + NAME
MANIFEST = ROOT / (NAME + ".json")


def verify():
    for path in (MANIFEST, ROOT/"WebAGY.Native.exe", ROOT/"companion"/"manifest.json"):
        require(local_path(path) == path and path.is_file() and path.stat().st_nlink == 1,
                "HOST", "本机宿主文件路径异常")
    settings = json.loads(read_regular(MANIFEST, 4096))
    require(settings.get("name") == NAME and settings.get("path") == "WebAGY.Native.exe"
            and settings.get("type") == "stdio" and settings.get("allowed_origins") == [ORIGIN],
            "HOST", "宿主清单或许可来源不匹配")
    extension = json.loads(read_regular(ROOT/"companion"/"manifest.json", 8192))
    ident = hashlib.sha256(base64.b64decode(extension["key"], validate=True)).hexdigest()[:32]
    ident = "".join(chr(ord("a") + int(ch,16)) for ch in ident)
    require(ORIGIN == "chrome-extension://" + ident + "/", "HOST", "Chrome 扩展标识不匹配")


def status(base=DATA):
    if base != DATA or os.name != "nt":
        return "isolated"
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_READ) as key:
            try:
                value, kind = winreg.QueryValueEx(key, "")
            except FileNotFoundError:
                return "conflict"
            return "registered" if kind == winreg.REG_SZ and value == str(MANIFEST) else "conflict"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unavailable"


def configure(base, action):
    require(base == DATA and os.name == "nt" and action in ("register", "unregister"),
            "HOST", "此环境不允许更改宿主注册")
    import winreg
    state = status(base)
    if action == "register":
        verify()
        require(state in ("registered", "missing"), "HOST", "已存在其他注册，未覆盖")
        if state == "missing":
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                require(winreg.QueryInfoKey(k)[:2] == (0,0), "HOST", "注册已变化，请重试")
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(MANIFEST))
        require(status() == "registered", "HOST", "无法确认 Chrome 宿主注册")
    else:
        require(state == "registered", "HOST", "未找到指向当前安装的注册，未改动")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_READ) as k:
            require(winreg.QueryInfoKey(k)[:2] == (0,1) and
                    winreg.QueryValueEx(k, "") == (str(MANIFEST), winreg.REG_SZ),
                    "HOST", "注册包含其他值，已保留")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
        require(status() == "missing", "HOST", "请核对本机注册状态")
    return status()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("status","register","unregister"))
    args = parser.parse_args()
    print(status() if args.action == "status" else configure(DATA, args.action))
