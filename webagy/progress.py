"""Local, temporary test output. Only completed lines are released to the desktop."""
from contextvars import ContextVar
import json
import time
from .store import one

_sink=ContextVar("test_output",default=None)
_starts=ContextVar("local_process_started",default=None)


def started():
    notify=_starts.get()
    if notify is not None:
        # Observability failure must not turn a started program into a retry.
        try:notify()
        except Exception:pass


def follow(store,call,fn,*args,**kwargs):
    last=0
    def publish(text):
        nonlocal last
        if time.monotonic()<last+.10:
            return
        last=time.monotonic()
        try:
            with store.db(True) as c:
                if one(c,"SELECT 1 FROM calls WHERE id=? AND state='running'",call):
                    c.execute("INSERT OR REPLACE INTO live_log VALUES(?,?)",(call,text[-7000:]))
        except Exception:
            pass  # progress reporting must not affect execution
    token=_sink.set(publish)
    try:
        publish("正在准备隔离环境…")
        last=0
        return fn(*args,**kwargs)
    finally:
        _sink.reset(token)


class Output:
    """Separate bounded JSON progress frames from a Python runner's final result."""
    def __init__(self,stage,framed):
        self.stage=stage
        self.framed=framed
        self.raw=bytearray()
        self.rest=b""
        self.buffer=""
        self.lines=""
        self.sink=_sink.get()

    def push(self,chunk):
        pieces=(self.rest+chunk).split(b"\n")
        self.rest=pieces.pop()
        for line in pieces:
            if self.framed and line.startswith(b"!"):
                try:
                    fragment=json.loads(line[1:])
                    if isinstance(fragment,str):
                        self.buffer+=fragment
                except (ValueError, RecursionError):
                    continue
            else:
                self.raw.extend(line+b"\n")
                if not self.framed:
                    self.buffer+=line.decode("utf8","replace")+"\n"
        if "\n" in self.buffer:
            complete,_,self.buffer=self.buffer.rpartition("\n")
            self.lines=(self.lines+complete+"\n")[-16000:]
            if self.sink:
                from .local_tests import sanitize
                try:
                    text=sanitize(self.lines,self.stage)
                except Exception:
                    text="输出包含受保护内容，已隐藏"
                self.sink(text)

    def result(self):
        return bytes(self.raw)+self.rest
