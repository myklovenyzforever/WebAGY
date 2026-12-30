"""Owner-presence gate for the optional single-user OAuth provider.
Administrative functions are accessible only over the desktop's process pipes.
"""
import json
import re
import secrets

from .guard import Fault, digest, read_regular, require
from .store import flag, now, one, set_flag

DAY=86_400_000
ABSOLUTE_DAYS=90
IDLE_DAYS=30

SCHEMA = """
CREATE TABLE IF NOT EXISTS oauth_clients (
 id TEXT PRIMARY KEY, protected BLOB NOT NULL, audience TEXT, expires INTEGER);
CREATE TABLE IF NOT EXISTS oauth_flows (
 hash TEXT PRIMARY KEY, audience TEXT, client TEXT REFERENCES oauth_clients ON DELETE CASCADE,
 params TEXT NOT NULL, expires INTEGER, stage TEXT);
CREATE TABLE IF NOT EXISTS oauth_grants (
 hash TEXT PRIMARY KEY, audience TEXT, client TEXT REFERENCES oauth_clients ON DELETE CASCADE,
 family TEXT NOT NULL, kind TEXT, expires INTEGER);
CREATE INDEX IF NOT EXISTS oauth_family ON oauth_grants(family);
"""


def setup(store):
    with store.db(setup=True) as c:
        c.executescript(SCHEMA)


def settings(store):
    path=store.base/"owner.json"
    require(path.is_file(), "UNCONFIGURED","未配置独立授权域名。网络入口保持关闭。")
    try:
        data=json.loads(read_regular(path,4095).decode("utf-8-sig"))
        return validate(data["origin"],data["redirect_uri"])
    except (KeyError,ValueError,TypeError):
        raise Fault("CONFIG","本机授权配置有误") from None


def audience(store,origin,callback):
    """Keep existing v1 registrations isolated from the unified resource."""
    return digest(origin+getattr(store,"prefix","")+"|"+callback)


def validate(origin,redirect_uri):
    require(isinstance(origin,str) and re.fullmatch(r"https://(?:[a-z0-9][a-z0-9-]{0,61}[a-z0-9]?\.)+[a-z]{2,63}",origin),
            "HOST","需要固定的 HTTPS 域名，不得带路径或端口")
    require(redirect_uri=="google-dcr" or google_redirect(redirect_uri),
            "CALLBACK","需要精确的 Google 正式回调地址或 Google 动态注册")
    return origin,redirect_uri


def google_redirect(uri,*,registration=False):
    # Check the original string before URL parsers can normalize ports, dots or escapes.
    relay=r"oauth-redirect(?:-sandbox|-test)?" if registration else "oauth-redirect"
    return (isinstance(uri,str) and len(uri)<1024 and bool(re.fullmatch(
            r"https://"+relay+r"\.googleusercontent\.com/[ra]/[A-Za-z0-9_~-][A-Za-z0-9._~-]{1,511}",uri)))


def description(store):
    try:
        origin,callback=settings(store)
    except (Fault,OSError):
        return {"configured":False}
    setup(store)
    with store.db() as c:
        target=audience(store,origin,callback)
        prepared=flag(c,"oauth_target")==target
        stages={r[0] for r in c.execute("SELECT DISTINCT stage FROM oauth_flows WHERE audience=? AND expires>?",(target,now()))}
        stage="exchange" if "code" in stages else "login" if "login" in stages else (
                "register" if prepared and int(flag(c,"oauth_register_until","0"))>now() else "closed")
        t=now()
        expiry=one(c,"""SELECT MIN(g.expires,cl.expires),cl.expires,COUNT(*) OVER()
                 FROM oauth_grants g JOIN oauth_clients cl ON cl.id=g.client
                 WHERE g.kind='refresh' AND g.audience=? AND cl.audience=g.audience
                 AND g.expires>? AND cl.expires>? ORDER BY 1 LIMIT 1""",target,t,t)
        return {"configured":True,"origin":origin,"url":origin+getattr(store,"prefix","")+"/mcp",
                "until":int(flag(c,"oauth_until","0")) if prepared else 0,
                "stage":stage,"expires":expiry[0] if expiry else None,
                "client_until":expiry[1] if expiry else None,"grants":expiry[2] if expiry else 0,
                "idle_days":IDLE_DAYS,"registration_days":ABSOLUTE_DAYS}


def extend_legacy(store,expected_expiry):
    """One explicit local migration. Never called by HTTP, desktop startup or a token refresh."""
    origin,callback=settings(store)
    target=digest(origin+"|"+callback)
    with store.db(True) as c:
        t=now()
        candidates=c.execute("""SELECT g.rowid,g.expires,cl.expires FROM oauth_grants g
            JOIN oauth_clients cl ON cl.id=g.client AND cl.audience=g.audience
            WHERE g.kind='refresh' AND g.audience=? AND g.expires>? AND cl.expires>?""",
            (target,t,t)).fetchall()
        require(len(candidates)==1 and candidates[0][1]==expected_expiry,
                "CHANGED","当前授权已变化，拒绝自动延长")
        row,old,hard=candidates[0]
        limit=(hard//1000)*1000
        require(old<=t+DAY and old<limit<=t+IDLE_DAYS*DAY,"LIFETIME","仅支持活跃的旧版单日授权")
        c.execute("UPDATE oauth_grants SET expires=? WHERE rowid=? AND kind='refresh'",(limit,row))
        return limit


def arm(store):
    origin,callback=settings(store)
    setup(store)
    phrase="".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(12))
    with store.db(True) as c:
        require(not one(c,"SELECT 1 FROM oauth_flows WHERE stage='code' AND expires>?",now()),
                "EXCHANGE","正在完成连接，请先返回 Gemini 核对结果")
        if int(flag(c,"oauth_until","0"))>now() or callback!="google-dcr":
            c.execute("DELETE FROM oauth_flows WHERE stage='login'")
        if callback=="google-dcr":
            set_flag(c,"oauth_register_until",now()+900_000)
        set_flag(c,"oauth_until",now()+300_000)
        set_flag(c,"oauth_approval",digest(phrase))
        set_flag(c,"oauth_target",audience(store,origin,callback))
        set_flag(c,"oauth_attempts",0)
    return {"code":phrase,"origin":origin}


def prepare_registration(store):
    """Permit discovery/registration only. No proof is generated or exposed here."""
    origin,callback=settings(store)
    require(callback=="google-dcr","CALLBACK","仅用于已配置 Google 动态注册的本机")
    setup(store)
    with store.db(True) as c:
        target=audience(store,origin,callback)
        require(flag(c,"oauth_target")==target or int(flag(c,"oauth_until","0"))<=now(),
                "PENDING","另一个版本的连接码仍有效，请等待它过期")
        set_flag(c,"oauth_target",target)
        set_flag(c,"oauth_register_until",now()+900_000)


def cancel_registration(store):
    target=audience(store,*settings(store))
    with store.db(True) as c:
        require(not one(c,"SELECT 1 FROM oauth_flows WHERE stage='code' AND audience=? AND expires>?",target,now()),
                "EXCHANGE","正在完成连接，请先返回 Gemini 核对结果")
        c.execute("DELETE FROM oauth_flows WHERE audience=?",(target,))
        if flag(c,"oauth_target")==target:
            c.execute("DELETE FROM flags WHERE key LIKE 'oauth_%'")


def revoke_all(store):
    setup(store)
    with store.db(True) as c:
        for table in ("oauth_grants","oauth_flows","oauth_clients"):
            c.execute("DELETE FROM "+table)
        c.execute("DELETE FROM flags WHERE key LIKE 'oauth_%'")
        if one(c,"SELECT 1 FROM sqlite_master WHERE type='table' AND name='disk_gate'"):
            from .computer import disable
            disable(c)
        unshare_http(c)


def unshare_http(c):
    # Never transfer an older connection's working permissions to a new identity.
    c.execute("UPDATE works SET epoch=epoch+1,access='local',mode='read',expires=0,auto_until=0,auto_left=0 WHERE access='http'")
    c.execute("UPDATE plans SET state='expired' WHERE origin='http' AND state='pending'")
    c.execute("UPDATE jobs SET state='expired' WHERE origin='http' AND state='pending'")
    c.execute("DELETE FROM receipts WHERE work IN (SELECT id FROM works WHERE access='local')")
