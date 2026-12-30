"""Observe only the private desktop actually used by WebAGY for each npm process."""
from __future__ import annotations
import ctypes as C
from ctypes import wintypes as W
from unittest.mock import patch
from contextlib import contextmanager
import subprocess
import threading
from pathlib import Path
import win32gui
from webagy import local_tests as rt,env_sandbox


@contextmanager
def check_npm_windows(*,with_python=False):
    user=C.WinDLL("user32",use_last_error=True)
    api=rt.api
    callback=C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
    enum=api(user,"EnumDesktopWindows",W.BOOL,W.HANDLE,callback,W.LPARAM)
    counts={"observations":0,"seen":0,"visible":0,"launched":0,"closed":0}
    def query(hwnd,unused):
        try:
            if win32gui.GetClassName(hwnd) in ("ConsoleWindowClass","CASCADIA_HOSTING_WINDOW_CLASS"):
                counts["seen"]+=1
                if win32gui.IsWindowVisible(hwnd):counts["visible"]+=1
        except win32gui.error:pass
        return True
    visit=callback(query)
    state=threading.local()
    def watch():
        current=vars(state)
        if not current:return
        counts["observations"]+=1
        C.set_last_error(0)
        if not enum(current["desk"],visit,0) and C.get_last_error()!=0:
            raise C.WinError(C.get_last_error())
    production_desktop=env_sandbox.npm_desktop
    @contextmanager
    def monitored(sid):
        current=vars(state)
        with production_desktop(sid) as (name,desk):
            assert name.value.startswith("WebAGY-Build-") and desk and not current
            current.update(name=name,desk=desk)
            try:yield name,desk
            finally:
                watch()
                current.clear()
    def instrument(dll,method,*types):
        fun=api(dll,method,*types)
        if method=="CloseDesktop":
            def close(desk):
                result=fun(desk)
                if result:counts["closed"]+=1
                return result
            return close
        if method!="CreateProcessW":return fun
        def launch(*args):
            # Fail before execution if a regression would launch on the user's desktop.
            start=C.cast(args[8],C.POINTER(rt.Startup)).contents
            current=vars(state)
            if with_python and Path(args[0]).name.lower()=="python.exe":
                assert args[5]&subprocess.DETACHED_PROCESS
                counts["python"]=counts.get("python",0)+1
                return fun(*args)
            if not current or start.desktop!=C.addressof(current["name"]):
                raise RuntimeError("npm must use a dedicated desktop")
            assert args[5]&subprocess.CREATE_NO_WINDOW and not args[5]&subprocess.DETACHED_PROCESS
            assert start.flags&1 and start.show==0
            counts["launched"]+=1
            return fun(*args)
        return launch
    execute=rt.execute
    def run(stage,exe,args,seconds,stop=None,**kwargs):
        def check():
            watch()
            if stop:stop()
        return execute(stage,exe,args,seconds,check,**kwargs)
    with patch.object(rt,"api",instrument),patch.object(rt,"execute",run),patch.object(env_sandbox,"npm_desktop",monitored):
        yield counts
    assert counts["observations"]>0 and counts["launched"]==counts["closed"]>0 and not counts["visible"],counts
