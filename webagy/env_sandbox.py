"""Disposable ACLs, clean environment and process budgets for trusted launchers only."""
from contextlib import contextmanager
from pathlib import Path
import secrets
from .guard import DATA, ROOT, Fault, local_path, require, read_regular

# The preload belongs to this one disposable npm tree, never the user's environment.
CHILD_HELPER=Path(__file__).with_name("npm_child.cjs")


@contextmanager
def npm_desktop(sid):
    """Keep even nested console windows off the interactive desktop. Never switch desktops."""
    from .local_tests import api, C, W
    import win32security as security
    name=C.create_unicode_buffer("WebAGY-Build-"+secrets.token_hex(16))
    user=C.WinDLL("user32",use_last_error=True)
    create=api(user,"CreateDesktopW",W.HANDLE,W.LPCWSTR,W.LPCWSTR,C.c_void_p,W.DWORD,W.DWORD,C.c_void_p)
    close=api(user,"CloseDesktop",W.BOOL,W.HANDLE)
    # READ_CONTROL | WRITE_DAC | ENUMERATE | READOBJECTS | WRITEOBJECTS | CREATEWINDOW.
    # Neither request nor grant SWITCHDESKTOP, hook or screen capture permissions.
    desk=create(name,None,None,0,0x000600c3,None)
    if not desk:raise Fault("DESKTOP","无法建立独立构建桌面，已取消运行")
    try:
        flags=security.DACL_SECURITY_INFORMATION
        obj=security.SE_WINDOW_OBJECT
        acl=security.GetSecurityInfo(desk,obj,flags).GetSecurityDescriptorDacl()
        acl.AddAccessAllowedAceEx(2,0,0x0083,security.SID(sid))
        security.SetSecurityInfo(desk,obj,flags,None,None,acl,None)
        yield name,desk
    finally:
        require(close(desk),"DESKTOP","无法释放本轮构建桌面，已停止提交")


def prepare(stage,exe,profile):
    require(profile in ("python","pytest","node","npm") and stage.name.startswith("dev-") and
            local_path(stage)==stage and (stage.parent==DATA or ROOT/"out" in stage.parents) and
            local_path(exe)==exe and exe.parent==stage/"bin" and
            exe.name==("node.exe" if profile in ("node","npm") else "python.exe"),
            "SANDBOX","仅允许通过隔离运行时使用环境")
    (stage/"scratch").mkdir()
    if profile=="npm":
        (stage/"no-windows.cjs").write_bytes(read_regular(CHILD_HELPER,48*1024))
        for name in ("empty.npmrc","blank.npmrc"):
            (stage/name).write_bytes(b"")


def writable(stage,profile,sid):
    """Grant only the disposable SID modify access, never the original user tree."""
    import win32security as security
    for name in (("scratch","project") if profile in ("pytest","npm") else ("scratch",)):
        folder=stage/name
        require(local_path(folder)==folder,"SANDBOX","工作副本路径异常")
        acl=security.GetNamedSecurityInfo(str(folder),1,4).GetSecurityDescriptorDacl()
        acl.AddAccessAllowedAceEx(2,3,0x1301bf,security.SID(sid))
        security.SetNamedSecurityInfo(str(folder),1,4,None,None,acl,None)
        label=security.ConvertStringSecurityDescriptorToSecurityDescriptor(
            "S:(ML;OICI;NW;;;LW)",1).GetSecurityDescriptorSacl()
        security.SetNamedSecurityInfo(str(folder),1,0x10,None,None,None,label)


def variables(stage,profile,env):
    temp=str(stage/"scratch")
    env.update({k:temp for k in ("HOME","USERPROFILE","LOCALAPPDATA","APPDATA","TEMP","TMP")})
    env.update(CI="true",NO_COLOR="1",PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",PYTHONDONTWRITEBYTECODE="1",
               OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",NUMEXPR_MAX_THREADS="2",
               MPLBACKEND="Agg",MPLCONFIGDIR=temp,PATH=str(stage/"bin"))
    if (stage/"bin/Library/bin").is_dir():
        env["PATH"]+=";"+str(stage/"bin/Library/bin")
        env["CONDA_PREFIX"]=str(stage/"bin")
    if profile=="npm":
        system=Path(env["SystemRoot"])/"System32"
        preload=(stage/"no-windows.cjs").as_posix()
        env.update(COMSPEC=str(system/"cmd.exe"),PATH=str(stage/"bin")+";"+str(system),
                   NODE_OPTIONS='--preserve-symlinks --preserve-symlinks-main --require="'+preload+'"',
                   RAYON_NUM_THREADS="2",TOKIO_WORKER_THREADS="2",
                   npm_config_offline="true",npm_config_audit="false",npm_config_fund="false",
                   npm_config_cache=temp,npm_config_userconfig=str(stage/"empty.npmrc"),
                   npm_config_globalconfig=str(stage/"blank.npmrc"),npm_config_progress="false",
                   npm_config_update_notifier="false",npm_config_ignore_scripts="true",
                   npm_config_script_shell=str(system/"cmd.exe"),npm_config_yes="false",
                   NEXT_TELEMETRY_DISABLED="1",VITE_CJS_IGNORE_WARNING="true")
