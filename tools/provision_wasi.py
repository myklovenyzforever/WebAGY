"""Explicit, project-local provisioning. No installer, registry, PATH or pip changes."""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import urllib.request
import zipfile

from webagy.guard import DATA, local_path, read_regular

DEST = DATA/"runtime"
RUNTIME = "wasmtime-v52.0.1-x86_64-windows-c-api"
ARCHIVES = (
    ("bytecodealliance/wasmtime","v52.0.1",RUNTIME+".zip",27797258,
     "18fea985003c81a45cbd63d705d0009f53ec01675dce560dc8701db0ff020c02"),
    ("brettcannon/cpython-wasi-build","v3.15.3","python-3.15.3-wasi_sdk-33.zip",15567881,
     "5c16423350e8ea3fc91d197ba17a3bff79e3ff17e4378c8e47f8f69be277ae09"))


def put(path, data):
    if path.exists():
        if read_regular(path,64*1024*1024)!=data:
            raise RuntimeError("Existing runtime file differs: "+path.name)
    else:
        with path.open("xb") as f:
            f.write(data)
    print(path.name, hashlib.sha256(data).hexdigest())


def provision(download=False):
    DEST.mkdir(parents=True,exist_ok=True)
    if local_path(DEST)!=DEST:
        raise RuntimeError("Invalid runtime location")
    for repo,tag,name,size,sha in ARCHIVES:
        path=DEST/name
        if not path.exists() and download:
            src=f"https://github.com/{repo}/releases/download/{tag}/{name}"
            with urllib.request.urlopen(src,timeout=90) as response:
                if not response.url.startswith("https://"):
                    raise RuntimeError("An HTTPS download is required")
                raw=response.read(size+1)
            if hashlib.sha256(raw).hexdigest()!=sha:
                raise RuntimeError("Download failed verification")
            put(path,raw)
        raw=read_regular(path,size)
        if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=sha:
            raise RuntimeError("Archive failed verification")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if name.startswith("wasmtime"):
                put(DEST/"wasmtime.dll",z.read(RUNTIME+"/lib/wasmtime.dll"))
                put(DEST/"LICENSE-wasmtime",z.read(RUNTIME+"/LICENSE"))
            else:
                put(DEST/"python.wasm",z.read("python.wasm"))
                put(DEST/"LICENSE-cpython",z.read("LICENSE"))
                # Deterministic uncompressed pure Python stdlib. No host site packages.
                data=io.BytesIO()
                start="lib/python3.15/"
                with zipfile.ZipFile(data,"w") as bundle:
                    for member in sorted(z.namelist()):
                        if member.startswith(start) and member.endswith(".py"):
                            entry=zipfile.ZipInfo(member[len(start):])
                            entry.create_system=0
                            bundle.writestr(entry,z.read(member))
                put(DEST/"python315.zip",data.getvalue())


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--download",action="store_true")
    provision(cli.parse_args().download)
