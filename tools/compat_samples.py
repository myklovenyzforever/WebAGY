"""Extract allowlisted parts of the two official, pinned fixture archives. Nothing is installed."""
import hashlib
import io
import json
from pathlib import Path,PurePosixPath
import subprocess
import tarfile
import zipfile
import os
from webagy.guard import ROOT,local_path,read_regular,require
from .provision_compat import FIXTURES,SAMPLES,CONDA_DEPENDENCIES


def archive(ext):
    name=next(n for n in SAMPLES if n.endswith(ext))
    data=read_regular(local_path(FIXTURES/name),32*1024**2)
    expected=SAMPLES[name][1]
    if hashlib.new("sha256" if len(expected)==64 else "sha512",data).hexdigest()!=expected:
        raise ValueError("Invalid fixture archive")
    return data


def check(path):
    assert ROOT/"out" in local_path(path).parents


def typescript(root):
    check(root)
    target=root/"node_modules"/"typescript"
    with tarfile.open(fileobj=io.BytesIO(archive("typescript-5.9.3.tgz")),mode="r:gz") as t:
        for r in t:
            p=PurePosixPath(r.name)
            if not r.isfile() or p.parts[0]!="package":continue
            assert not p.is_absolute() and ".." not in p.parts and not set("\\:")&set(r.name)
            if r.name=="package/package.json" or p.parts[1] in ("bin","lib"):
                dst=target.joinpath(*p.parts[1:])
                dst.parent.mkdir(parents=True,exist_ok=True)
                with dst.open("xb") as out:out.write(t.extractfile(r).read())


def conda(root):
    check(root)
    env=root/".conda"
    env.mkdir()
    exe=Path(os.environ["SystemRoot"])/"System32"/"tar.exe"
    with zipfile.ZipFile(io.BytesIO(archive(".conda"))) as z:
        for kind in ("pkg","info"):
            data=z.read(next(f for f in z.namelist() if f.startswith(kind+"-") and f.endswith(".tar.zst")))
            def tar(*args):
                return subprocess.run([str(exe),*args],input=data,capture_output=True,cwd=env,
                                      creationflags=subprocess.CREATE_NO_WINDOW,timeout=45,check=True).stdout
            if kind=="pkg":
                listing=tar("-tf","-").decode().splitlines()
                assert all(not PurePosixPath(s).is_absolute() and ".." not in PurePosixPath(s).parts
                           and not set("\\:")&set(s) for s in listing)
                tar("-xf","-","python.exe","python3.dll","python311.dll","Lib/*","DLLs/*")
            else:
                info=json.loads(tar("-xOf","-","info/index.json"))
                assert info["name"]=="python" and info["version"]=="3.11.14"
                (env/"conda-meta").mkdir()
                (env/"conda-meta"/("python-"+info["version"]+"-"+info["build"]+".json")).write_text(json.dumps(info),encoding="utf8")
    (env/"Lib"/"site-packages").mkdir(exist_ok=True)
    for name in CONDA_DEPENDENCIES:
        with zipfile.ZipFile(io.BytesIO(archive(name))) as z:
            data=z.read(next(f for f in z.namelist() if f.startswith("pkg-") and f.endswith(".tar.zst")))
            wanted=[s for s in tar("-tf","-").decode().splitlines() if s.lower().endswith(".dll") and
                    len(PurePosixPath(s).parts)==3 and s.lower().startswith("library/bin/")]
            if wanted:tar("-xf","-",*wanted)
    return env
