"""Pinned offline pytest tools. No install or network access in the service."""
import hashlib
import io
from pathlib import PurePosixPath
import zipfile
from .guard import DATA,ROOT,local_path,read_regular,require

BASE=(ROOT/"runtime" if (ROOT/"runtime/test-runner").is_dir() else DATA)/"test-runner"
WHEELS={
    "pytest-9.2.0-py3-none-any.whl":"07acdcf88ec174f907dc01af70bf52d49b014bbab03faeeade31c96b18c2e588",
    "pluggy-1.7.0-py3-none-any.whl":"7dd7b0d8832ba3cb632c306926ded123429211b83641b35dc5c41ad2d34f9bec",
    "iniconfig-2.3.1-py3-none-any.whl":"9121e2c1fdb355232495be3194c8dfe87ccc2d5dee45947b78e68f499790d7a7",
    "colorama-0.4.6-py2.py3-none-any.whl":"4f1d9991f5acc0ca119f9d443620b77f9d6b33703e51011c16baf57afb285fc6",
    "packaging-26.4-py3-none-any.whl":"81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2",
    "pygments-2.21.0-py3-none-any.whl":"2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9",
    "exceptiongroup-1.3.1-py3-none-any.whl":"a7a39a3bd276781e98394987d3a5701d0c4edffb633bb7a5144577f82c773598",
    "tomli-2.3.0-py3-none-any.whl":"e95b1af3c5b07d9e643909b5abbec77cd9f1217e6d0bca72b0234736b9fb1f1b",
    "typing_extensions-4.15.0-py3-none-any.whl":"f0fa19c6845758ab08074a0cfa8b7aecb71c999ca73d62883bc25cc018c4e548",
}
PY39={
    "pytest-8.4.2-py3-none-any.whl":"872f880de3fc3a5bdc88a11b39c9710c3497a547cfa9320bc3c5e62fbf272e79",
    "pluggy-1.6.0-py3-none-any.whl":"e920276dd6813095e9377c0bc5566d94c932c33b27a3e3945d8389c374dd4746",
    "iniconfig-2.1.0-py3-none-any.whl":"9deba5723312380e77435581c6bf4935c94cbfab9b1ed33ef8d238ea168eb760",
    "packaging-25.0-py3-none-any.whl":"29572ef2b1f17581046b3a2227d5c611fb25ec70ca1ba8554b24b0e69331a484",
}
WHEELS.update(PY39)


def expected(minor):
    if minor==9:
        return [k for k in WHEELS if k in PY39 or not k.startswith(("pytest-","pluggy-","iniconfig-","packaging-"))]
    return [k for k in WHEELS if k not in PY39 and
            (minor==10 or not k.startswith(("exceptiongroup-","tomli-","typing_extensions-")))]


def available(minor):
    return 9<=minor<=14 and all((BASE/name).is_file() for name in expected(minor))


def unpack(stage,minor,stop):
    require(available(minor),"PYTEST","所选环境没有 pytest，或适配 CPython 3.9–3.14 的离线备用运行器缺失")
    folder=stage/"runner"
    folder.mkdir()
    for name in expected(minor):
        stop()
        data=read_regular(local_path(BASE/name),8*1024*1024)
        require(hashlib.sha256(data).hexdigest()==WHEELS[name],"PYTEST","离线 pytest 运行库校验失败")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                p=PurePosixPath(info.filename)
                if info.is_dir():continue
                require(not p.is_absolute() and ".." not in p.parts and not set("\\:")&set(info.filename),
                        "PYTEST","运行库包含不支持的路径")
                dest=folder/p
                dest.parent.mkdir(parents=True,exist_ok=True)
                with dest.open("xb") as f:f.write(z.read(info))
