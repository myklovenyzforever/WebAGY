"""Compile the unsigned per-user installer and embed a verified payload."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
import subprocess
import zipfile

from webagy import __version__
from webagy.guard import ROOT


OUT=ROOT/"out"


def digest(data:bytes)->str:
    return hashlib.sha256(data).hexdigest()


def build(entries:list[tuple[str,Path]],dest:Path,work:Path|None=None,corrupt:bool=False)->dict:
    """Build one self-extracting EXE. The optional corrupt payload is test-only."""
    work=work or OUT
    work.mkdir(parents=True,exist_ok=True)
    csc=Path(__import__("os").environ.get("WINDIR",r"C:\Windows"))/"Microsoft.NET"/"Framework64"/"v4.0.30319"/"csc.exe"
    if not csc.is_file():
        raise RuntimeError("The .NET Framework x64 C# compiler is missing")
    version=work/"InstallerVersion.cs"
    version.write_text(f'[assembly: System.Reflection.AssemblyVersion("{__version__}.0")]\n',encoding="ascii")
    exe=work/(dest.stem+".compiled.exe")
    payload_file=work/(dest.stem+".payload")
    files=[]
    with zipfile.ZipFile(payload_file,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=8) as archive:
        for name,path in sorted(entries):
            data=path.read_bytes()
            archive.writestr(name,data)
            files.append({"name":name,"size":len(data),"sha256":digest(data)})
        manifest={"version":__version__,"files":files}
        if corrupt and files:
            manifest["files"][0]["sha256"]="0"*64
        archive.writestr("install-manifest.json",json.dumps(manifest,separators=(",",":")).encode())
    subprocess.run([str(csc),"/nologo","/platform:x64","/optimize+","/codepage:65001",
        "/target:winexe","/win32icon:"+str(ROOT/"assets"/"WebAGY.ico"),
        "/resource:"+str(payload_file)+",WebAGY.payload",
        "/r:System.Windows.Forms.dll","/r:System.Drawing.dll","/r:System.Web.Extensions.dll",
        "/r:System.IO.Compression.dll","/r:System.IO.Compression.FileSystem.dll",
        "/out:"+str(exe),str(ROOT/"desktop"/"Installer.cs"),str(version)],check=True,
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    shutil.move(str(exe),str(dest))
    payload_file.unlink(missing_ok=True)
    exe.unlink(missing_ok=True)
    return {"version":__version__,"files":len(files),"sha256":digest(dest.read_bytes()),
            "bytes":dest.stat().st_size,"signed":False}
