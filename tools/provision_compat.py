"""Owner-only installer for hash-checked archives. Never imported by a network tool."""
import argparse
import base64
import hashlib
import json
from urllib.parse import urlsplit
from urllib.request import urlopen
from webagy.env_runner_data import BASE,WHEELS
from .compat_vite import PACKAGES
from webagy.guard import ROOT,local_path,read_regular

FIXTURES=ROOT/"out"/"compat-archives"
SAMPLES={
    "python-3.11.14-h30ce641_1_cpython.conda":("https://conda.anaconda.org/conda-forge/win-64/",
        "a2e3daeccf06a6271d32d99e851a56fd938d913d2bc7a21eaa8f8219f20cd5a6"),
    "typescript-5.9.3.tgz":("https://registry.npmjs.org/typescript/-/",
        base64.b64decode("jl1vZzPDinLr9eUt3J/t7V6FgNEw9QjvBPdysz9KfQDD41fQrC2Y4vKQdiaUpFT4bXlb1RHhLpp8wtm6M5TgSw==").hex())
}
CONDA_DEPENDENCIES={
    "libexpat-2.11.0-h5461014_0.conda":"3821f2020adeeb3f9f43d25a160f97f062b75406cc66e651af62620eaeccd53b",
    "libffi-3.4.6-h537db12_1.conda":"d3b0b8812eab553d3464bbd68204f007f1ebadf96ce30eb0cbc5159f72e353f5",
    "libzlib-1.3.2-h6590445_4.conda":"49fabae8c6e54e79121eebd0e627f564c6680ae7b7c8bf8c49a604f3002a8a42",
    "bzip2-1.0.8-h0ad9c76_10.conda":"04767466ee9227c9c57ab2c6503e0149177d34111c7418d2f420297acb1eb229",
    "liblzma-5.8.5-h6590445_0.conda":"c8704a72b5f515d1d952fcc0b9ded8c1b525b67443dd3968c7b382aecede0345",
    "vc14_runtime-14.44.35211-hb23f87c_46.conda":"b30991eb5d5142bb97f062f9d56b737f4b0d024b0623c5ae117ca985943ba0ef",
    "libsqlite-3.55.0-h6990d8e_100.conda":"d54bb174f8366766280a1383561afb923c0053e9eb350d47ac72d670597fe66b",
    "openssl-3.5.10-hcddeb53_0.conda":"9573f874b2873e225e42fff83afa3c37dadab6d4cdf7b511385dbcaef3248d61"
}
SAMPLES.update({name:("https://conda.anaconda.org/conda-forge/win-64/",sha)
                for name,sha in CONDA_DEPENDENCIES.items()})


for library,(version,sha) in PACKAGES.items():
    filename=library.split("/")[-1]+"-"+version+".tgz"
    if filename in SAMPLES:raise RuntimeError("Duplicate sample filename")
    SAMPLES[filename]=("https://registry.npmjs.org/"+library+"/-/",base64.b64decode(sha,validate=True).hex())


def fetch(url,cap):
    with urlopen(url,timeout=55) as f:
        if urlsplit(f.url).scheme!="https":raise RuntimeError("HTTPS required")
        data=f.read(cap+1)
    if len(data)>cap:raise RuntimeError("Archive too large")
    return data


def provision(samples=False):
    dest=FIXTURES if samples else BASE
    if local_path(dest.parent)!=dest.parent:raise RuntimeError("Invalid parent")
    dest.mkdir(exist_ok=True)
    if local_path(dest)!=dest:raise RuntimeError("Invalid destination")
    for name in (SAMPLES if samples else WHEELS):
        target=dest/name
        expected=SAMPLES[name][1] if samples else WHEELS[name]
        cap=32*1024**2
        if target.exists():
            data=read_regular(target,cap)
        else:
            if samples:
                url=SAMPLES[name][0]+name
            else:
                pkg,version=name.split("-")[:2]
                info=json.loads(fetch(f"https://pypi.org/pypi/{pkg}/{version}/json",2*1024**2))
                url=next(r["url"] for r in info["urls"] if r["filename"]==name and r["digests"]["sha256"]==expected)
                if urlsplit(url).netloc!="files.pythonhosted.org" or not url.startswith("https:"):
                    raise RuntimeError("Invalid PyPI host")
            data=fetch(url,cap)
        if hashlib.new("sha256" if len(expected)==64 else "sha512",data).hexdigest()!=expected:
            raise RuntimeError("Checksum mismatch for "+name)
        if not target.exists():
            with target.open("xb") as f:f.write(data)
        print("Verified",name,len(data),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--samples",action="store_true",help="Offline integration fixture archives only")
    provision(p.parse_args().samples)
