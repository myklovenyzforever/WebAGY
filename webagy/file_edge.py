"""Serve immutable v1/v2/v3 contracts alongside v4 project environment tools."""
from contextlib import AsyncExitStack
from starlette.responses import Response
from .computer import FileStore, PREFIX,V2,V3
from .edge import Edge
from .gateway import META as ROOT_META
from .owner_oauth import OwnerGateway
from .store import now, one

AUTH_META="/.well-known/oauth-authorization-server"
DISCOVERY={ROOT_META,AUTH_META,"/mcp"}


def routes(prefix):
    result={prefix+p:p for p in ("/mcp","/authorize","/register","/consent","/token","/revoke",AUTH_META)}
    result.update({"/.well-known/oauth-protected-resource"+prefix+"/mcp":ROOT_META,AUTH_META+prefix:AUTH_META,
                   prefix+"/.well-known/oauth-protected-resource":ROOT_META,
                   prefix+"/mcp/.well-known/oauth-protected-resource":ROOT_META})
    return result


ROUTES={path:(version,sub) for version in (V2,V3,PREFIX) for path,sub in routes(version).items()}


class Services:
    def __init__(self,store,record=lambda *a:None,vault=None):
        self.primary=Edge(OwnerGateway(store,vault),record)
        self.files=FileStore(store)
        self.v2=FileStore(store,prefix=V2)
        self.v3=FileStore(store,prefix=V3)
        def build(files):
            return Edge(OwnerGateway(files,vault),
                        lambda path,status,info:record(files.prefix[1:]+path,status,info))
        self.secondary=build(self.files)
        self.versions={PREFIX:self.secondary,V2:build(self.v2),V3:build(self.v3)}

    def enabled(self,version=PREFIX):
        with self.files.db() as c:
            provider=self.versions[version].app.provider
            return (provider.linking(c)
                or bool(one(c,"SELECT 1 FROM oauth_grants WHERE audience=? AND kind='refresh' AND expires>?",provider.target,now()))
                or bool(one(c,"SELECT 1 FROM oauth_flows WHERE audience=? AND stage='code' AND expires>?",provider.target,now())))

    async def __call__(self,scope,receive,send):
        if scope["type"]=="lifespan":
            async with AsyncExitStack() as stack:
                for edge in self.versions.values():
                    gateway=edge.app.gateway
                    await stack.enter_async_context(gateway.router.lifespan_context(gateway.app))
                return await self.primary(scope,receive,send)
        path=scope.get("path","")
        if scope["type"]!="http" or path not in ROUTES:
            return await self.primary(scope,receive,send)
        version,relative=ROUTES[path]
        if scope.get("raw_path",path.encode())!=path.encode() or (
                relative not in DISCOVERY and not self.enabled(version)):
            return await Response(status_code=404,headers={"Cache-Control":"no-store"})(scope,receive,send)
        clean=dict(scope,path=relative,raw_path=relative.encode())
        return await self.versions[version](clean,receive,send)
