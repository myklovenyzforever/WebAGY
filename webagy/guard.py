"""The only way project bytes can enter the store. Never execute project code."""
from __future__ import annotations

import hashlib
import os
import re
import stat
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "local"
MAX_BYTES = 768 * 1024
MAX_TOTAL = 64 * 1024 * 1024
MAX_FILES = 10_000
MAX_NODES = 60_000
MAX_REPLY = 12_000
EXTENSIONS = frozenset("""
py pyi pyw ipynb js jsx mjs cjs ts tsx css scss less html htm vue svelte astro
c cc cpp h hpp hxx cs fs java kt rs go rb php dart lua r scala jl f f90 f95 cu
sh bash ps1 cmd bat sql graphql proto xml json jsonl yaml yml toml ini cfg md mdx
rst txt tex bib ris csv tsv cif mol mol2 pdb xyz gro top itp mdp lmp lammps in log out
input output dat data xvg table patch diff svg gradle cmake v asp gms gnu gp
""".split()) - {"ipynb"}
# Directories and basenames are compared case-insensitively, regardless of host OS.
DENIED = frozenset("""
node_modules __pycache__ __pypackages__ site-packages venv env vendor target dist build
out coverage appdata localappdata programdata windows $recycle.bin system32 system
credentials config.local secrets keys passwords tokens cookies auth.json secret.json
credentials.json id_rsa id_ed25519 ntuser.dat known_hosts authorized_keys
""".split()) - {"out"}
SPECIAL = {"makefile", "cmakelists.txt", "dockerfile", "license", "readme", "cargo.lock"}
BAD_PART = re.compile(r'[\x00-\x1f\x7f\\:*?"<>|\u202a-\u202e\u2066-\u2069]')
BAD_NAME = re.compile(r"(?:^|[_.-])(?:passw(?:or)?d[s]?|cookies?|secrets?|credentials?|tokens?|api[-_]?keys?|private[-_]?keys?|keyring|oauth2?|keystore|netrc|kubeconfig|client_secret|service_account)(?:$|[_.-])", re.I)
SECRET = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_)[\w-]{20,}|"
    r"AKIA[A-Z0-9]{16}|AIza[\w-]{30,}|(?:sk|rk|pk)-(?:proj-)?[\w-]{20,}|"
    r"\beyJ[A-Za-z0-9_-]{8,}\.[\w-]{10,}\.[\w-]{8,}|"
    r"(?i:https?://[^\s/:]+:[^\s/@]+@|(?:authorization\s*:\s*)?bearer\s+[\w.~-]{10,}|"
    r"""(?:["']?(?:password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|auth[_-]?token|private[_-]?key|cookie|secret[_-]?key)["']?\s*[:=]\s*["']?)[^ \r\n"';,}{]{4,})"""
)
RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])(?:\..*)?$", re.I)


class Fault(Exception):
    """Only fixed, non-sensitive diagnostics may cross the MCP boundary."""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def require(ok, code: str, message: str):
    if not ok:
        raise Fault(code, message)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def safe_text(s: str, limit: int = MAX_BYTES) -> str:
    require(isinstance(s, str) and len(s) <= limit, "SIZE", "文本超过允许长度")
    try:
        length = len(s.encode("utf-8"))
    except UnicodeError:
        raise Fault("ENCODING", "字符编码不受支持") from None
    require(length <= limit and "\x00" not in s and "\x1b" not in s, "BINARY", "二进制或超出文本上限")
    require(not SECRET.search(s), "SENSITIVE", "疑似含有凭据，已阻止")
    return s


def label(s, size=160):
    text = safe_text(s, size * 4).strip()
    require(0 < len(text) <= size and not re.search(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", text),
            "LABEL", "名称为空、过长或含有控制字符")
    return text


def part_ok(p: str) -> bool:
    return bool(p and len(p) <= 160 and not p.startswith((".", "~", " ")) and p[-1] not in ". "
                and p.casefold() not in DENIED and not BAD_PART.search(p) and not RESERVED.match(p)
                and not BAD_NAME.search(p) and not SECRET.search(p))


def relative(name: str, *, folder=False) -> str:
    require(isinstance(name, str) and 0 < len(name) <= 420 and all(part_ok(p) for p in name.split("/")),
            "PATH", "只允许项目内的相对路径，路径含有保留或敏感名称")
    p = PurePosixPath(name)
    if not folder:
        require(p.suffix[1:].lower() in EXTENSIONS or p.name.lower() in SPECIAL,
                "TYPE", "未授权该文件类型")
    return name


def linked(st) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def local_path(path: str | Path) -> Path:
    raw = os.fspath(path)
    require(not raw.startswith(("\\\\", "//")) and "\x00" not in raw and Path(raw).is_absolute()
            and ".." not in Path(raw).parts, "LOCAL", "需选择本机绝对路径")
    p = Path(raw)
    if os.name == "nt":
        import ctypes
        require(ctypes.windll.kernel32.GetDriveTypeW(str(p.anchor)) == 3 and ":" not in raw[2:],
                "DRIVE", "仅支持本机固定磁盘")
    for parent in (*reversed(p.parents), p):
        require(not linked(parent.lstat()), "LINK", "不允许符号链接或重解析点")
    return p.resolve(strict=True)


def source_root(path: Path) -> Path:
    p = local_path(path)
    home = Path.home().resolve()
    protected = [DATA.resolve(), (ROOT / "out").resolve(), home / "AppData"]
    if os.name == "nt":
        protected += [Path(base) for base in ("C:/Windows", "C:/ProgramData", "C:/Program Files", "C:/Program Files (x86)")]
    require(p.is_dir() and p != Path(p.anchor) and p != home and p not in home.parents
            and p != ROOT and p not in ROOT.parents and not any(p == x or x in p.parents for x in protected)
            and not any(q.startswith(".") or q.casefold() in DENIED or BAD_NAME.search(q) for q in p.parts[1:]),
            "ROOT", "请选择具体的独立项目目录，不能导入系统、用户根目录或 WebAGY 运行数据")
    return p


def read_regular(path: Path, limit=MAX_BYTES) -> bytes:
    before = path.lstat()
    require(not linked(before) and stat.S_ISREG(before.st_mode) and before.st_nlink == 1,
            "LINK", "不允许链接或特殊文件")
    require(before.st_size <= limit, "SIZE", "文件超出上限")
    with path.open("rb") as f:
        opened = os.fstat(f.fileno())
        require(os.path.samestat(opened, before) and opened.st_nlink == 1, "CHANGED", "文件在读取前改变")
        data = f.read(limit + 1)
        final = os.fstat(f.fileno())
    require(len(data) <= limit and (before.st_mtime_ns, before.st_size) == (final.st_mtime_ns, len(data)),
            "CHANGED", "文件在导入过程中改变")
    return data


@dataclass
class Snapshot:
    name: str
    files: dict[str, str]
    excluded: Counter
    size: int


def scan(path: Path, *, include_pdf=False, allow_test_root=False) -> Snapshot:
    root = local_path(path) if allow_test_root else source_root(path)
    files, folded, excluded = {}, set(), Counter()
    total = 0
    todo = [root]
    visited = 0
    while todo:
        d = todo.pop()
        try:
            if local_path(d) != d:
                raise Fault("LINK", "目录已变更")
            with os.scandir(d) as it:
                for entry in it:
                    visited += 1
                    require(visited <= MAX_NODES, "NODES", "项目目录项过多，请缩小导入范围")
                    file = Path(entry.path)
                    name = file.relative_to(root).as_posix()
                    try:
                        st = entry.stat(follow_symlinks=False)
                        require(not linked(st), "LINK", "跳过链接")
                        require(not (getattr(st,"st_file_attributes",0) & (0x1000|0x40000|0x400000)),
                                "OFFLINE","不载入按需下载的云端文件")
                        if stat.S_ISDIR(st.st_mode):
                            relative(name, folder=True)
                            todo.append(file)
                            continue
                        is_pdf = include_pdf and file.suffix.casefold() == ".pdf"
                        relative(name + ".txt" if is_pdf else name)
                        require(local_path(file) == file, "LINK", "路径已改变")
                        if is_pdf:
                            from .research import extract_pdf
                            name += ".txt"
                            content = extract_pdf(read_regular(file, 16 * 1024 * 1024))
                        else:
                            content = read_regular(file).decode("utf-8-sig")
                        safe_text(content)
                        require(name.casefold() not in folded, "DUPLICATE", "重名")
                    except Fault as e:
                        excluded[e.code] += 1
                        continue
                    except (UnicodeError, OSError):
                        excluded["UNREADABLE"] += 1
                        continue
                    total += len(content.encode("utf-8"))
                    require(total <= MAX_TOTAL and len(files) < MAX_FILES, "CAPACITY", "项目过大，请选择更具体的目录")
                    files[name] = content
                    folded.add(name.casefold())
        except OSError:
            excluded["UNREADABLE"] += 1
    require(files, "EMPTY", "没有找到可导入的 UTF-8 项目文本，请检查范围或类型")
    return Snapshot(label(root.name), dict(sorted(files.items())), excluded, total)
