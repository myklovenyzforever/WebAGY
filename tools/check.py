"""Run offline tests on disposable fixtures and export the public tool contract."""
from __future__ import annotations
import asyncio
import importlib.metadata
import io
import json
import logging
import platform
import tempfile
import unittest

from webagy.guard import ROOT
from webagy.mcp_server import server
from webagy.computer import FileStore,V2,V3
from webagy.store import Store

OUT=ROOT/"out"


class Result(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.passed=[]

    def addSuccess(self,test):
        self.passed.append(test.id())
        super().addSuccess(test)


def schema():
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        owner=Store(tmp)
        def export(declared,filename):
            values=[t.model_dump(by_alias=True,exclude_none=True,mode="json") for t in declared]
            (ROOT/"docs"/filename).write_text(json.dumps(values,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            return [t.name for t in declared]
        combined=asyncio.run(server(owner,"http",site="https://test.webagy.invalid",files=FileStore(owner)).list_tools())
        v2=asyncio.run(server(owner,"http",site="https://test.webagy.invalid",files=FileStore(owner,prefix=V2)).list_tools())
        archived=json.loads((ROOT/"docs"/"MCP-v2-tools.json").read_text(encoding="utf8"))
        assert archived==[t.model_dump(by_alias=True,exclude_none=True,mode="json") for t in v2]
        # v4 has one optional, display-only receipt field. Require every other bit of
        # the older 31 schemas to remain identical, including all annotations.
        base=[t.model_copy(deep=True) for t in combined]
        from webagy.traced_server import FIELD
        for t in base:
            assert t.input_schema["properties"].pop("after_receipt")==FIELD
            assert "after_receipt" not in t.input_schema.get("required",[])
        assert base[:len(v2)]==v2
        v3=asyncio.run(server(owner,"http",site="https://test.webagy.invalid",files=FileStore(owner,prefix=V3)).list_tools())
        archived=json.loads((ROOT/"docs"/"MCP-v3-tools.json").read_text(encoding="utf8"))
        assert archived==[t.model_dump(by_alias=True,exclude_none=True,mode="json") for t in v3]
        assert len(v3)==44 and len(combined)==48 and set(t.name for t in v3)<set(t.name for t in combined)
        legacy=asyncio.run(server(owner,"http").list_tools())
        old={t.name:t for t in legacy}
        assert all(t==old[t.name] for t in base if t.name in old)
        return (export(combined,"MCP-tools.json"),
                export([t for t in v2 if t.name not in old],"Files-tools.json"),
                export(combined[len(v2):],"Development-tools.json"))


def main():
    OUT.mkdir(exist_ok=True)
    logging.getLogger("asyncio").setLevel(logging.ERROR)
    stream=io.StringIO()
    suite=unittest.defaultTestLoader.discover(str(ROOT/"tests"),top_level_dir=str(ROOT))
    result=unittest.TextTestRunner(stream=stream,resultclass=Result,verbosity=1).run(suite)
    print(stream.getvalue().strip())
    if not result.wasSuccessful() or result.skipped or result.testsRun<60:
        return 1
    primary,files,dev=schema()
    data={"passed":result.passed,"tests":result.testsRun,"skipped":len(result.skipped),
          "python":platform.python_version(),"tools":primary,"file_tools":files,"development_tools":dev,
          "packages":{p:importlib.metadata.version(p) for p in (
              "packaging","mcp","pydantic","starlette","uvicorn","httpx2","PyJWT","cryptography","pypdf","python-multipart","pywin32")}}
    (OUT/"python-checks.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
