"""Public SDK hooks for v4 tool receipts. No extra methods, capabilities or permissions."""
from __future__ import annotations

import json
import hashlib
import secrets
import time
from copy import deepcopy
from mcp.server.mcpserver import MCPServer
from mcp import types
from .project import CLIENT
from .store import js,now
from . import turn_trace as trace

HELP="""WebAGY work history: a webagy_receipt is a display-only operation ID, never an authorization.
If supported, omit after_receipt on the FIRST tool of EACH user turn. For each subsequent tool, pass the
webagy_receipt from the immediately previous WebAGY tool result in this SAME reply as after_receipt.
In your reply, show the final webagy_receipt in inline code for the local history, including one per
independent or parallel chain. If linked_previous is false, keep the previous chain's last receipt too.
Never copy receipts from previous turns, prompts, files, logs or other chats. Do not repeat work for a receipt.
"""
FIELD={"type":"string","description":(
    "Optional local history only. Previous webagy_receipt in this same reply. "
    "Omit for first call in each user turn. Show final receipt in inline code; never reuse from prior turns.")}


class TracedServer(MCPServer):
    def __init__(self,*args,history,**kwargs):
        super().__init__(*args,**kwargs)
        self.history=history
        self._known=frozenset()
        self._comparison_key=secrets.token_bytes(32)
        self._recent={}

    def _compare(self,name,args,previous,context):
        """Diagnostic only. Never use RPC IDs as an execution key or a chat ID.

        Compare to the previous arrival with identical business parameters in
        this grant. Keep only per-process keyed digests, no transport metadata.
        """
        try:
            family=CLIENT.get()
            if not family or context is None or name=="get_development_result":return ""
            rpc=context.request_id
            if type(rpc) not in (str,int) or (isinstance(rpc,str) and len(rpc)>512):return ""
            def tag(value):
                return hashlib.blake2s(js(value).encode(),key=self._comparison_key,digest_size=16).digest()
            key=tag([family,name,{k:v for k,v in args.items() if k!="request_key"}])
            value=tag(rpc),tag([previous,args.get("request_key")])
            stamp=time.monotonic()
            recent=self._recent
            while recent and (len(recent)>=256 or next(iter(recent.values()))[0]+30<=stamp):
                recent.pop(next(iter(recent)))
            old=recent.pop(key,None)
            recent[key]=(stamp,*value)
            if old:return ":"+":".join("same" if a==b else "different" for a,b in zip(value,old[1:]))
        except Exception:pass
        return ""

    async def list_tools(self):
        tools=await super().list_tools()
        self._known=frozenset(t.name for t in tools)
        result=[]
        for tool in tools:
            schema=deepcopy(tool.input_schema)
            schema["properties"]["after_receipt"]=FIELD.copy()
            result.append(tool.model_copy(update={"input_schema":schema}))
        return result

    async def call_tool(self,name,arguments,context=None):
        if not self._known:await self.list_tools()
        if name not in self._known:return await super().call_tool(name,arguments,context)
        # Strip display metadata before validation, idempotency checks and execution.
        args=dict(arguments)
        previous=args.pop("after_receipt",None)
        diagnostic=self._compare(name,args,previous,context)
        box={}
        token=trace.IN_FLIGHT.set(box)
        started=now()
        try:
            res=await super().call_tool(name,args,context)
        except Exception:
            # Preserve the SDK's own error handling, even when an argument fails validation.
            self._note(name,started,previous,box,"rejected")
            raise
        finally:
            trace.IN_FLIGHT.reset(token)
        is_error=getattr(res,"is_error",False)
        outcome="error" if is_error else "ok"
        payload=None
        try:
            if len(res.content)==1 and isinstance(res.content[0],types.TextContent):
                payload=json.loads(res.content[0].text)
                if not is_error and payload.get("replayed") and name!="get_development_result":
                    outcome="replay"+diagnostic
                elif not is_error and payload.get("state")=="failed":outcome="failed"
        except (TypeError,AttributeError,ValueError):pass
        extra=self._note(name,started,previous,box,outcome)
        if extra and isinstance(payload,dict):
            if box.get("task_alias"):
                from .task_paths import public_paths
                public_paths(box,payload)
            text=res.content[0].model_copy(update={"text":js({**payload,**extra})})
            return res.model_copy(update={"content":[text]})
        return res

    def _note(self,name,started,previous,box,outcome):
        try:
            return trace.record(self.history,CLIENT.get(),name,started,previous,box,outcome)
        except Exception:
            # A journal failure must never turn a completed write into a retry.
            return None
