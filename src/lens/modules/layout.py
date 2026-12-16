"""A service's code files and their split into modules (folders), and where level files are stored."""
from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path

from ..files import SKIP_PATH
from ..parse.functions import CODE_EXT
from ..repo import git, lens_dir

MAX_MODULES, MIN_FILES = 25, 3
# Served, copied or bundled as-is, not the service's own code (a vendored editor in public/, Next.js's ncc output
# in src/compiled/ are not modules).
STATIC = re.compile(r"(^|/)(public|static|third_party|compiled)/|\.d\.ts$")
MAX_BYTES = 300_000  # bigger code files are generated (seed data, bundles): skipped, as in parse/search.py


def slug(d: str) -> str:
    """The file name for a dir or service id; the mod computes the same."""
    return "_root" if d in (".", "") else d.replace("/", "--")


def out_dir(root: Path) -> Path:
    d = lens_dir(root) / "modules"
    d.mkdir(exist_ok=True)
    return d


def _clean(d: str) -> str:
    """A repo-relative dir; an absolute path or one that leaves the repo is refused."""
    raw = d.strip()
    d = posixpath.normpath(raw.rstrip("/") or ".")
    if raw.startswith("/") or d == ".." or d.startswith("../"):
        raise ValueError(f"not a folder inside the repo: {raw!r}")
    return d


def service_dir(root: Path, service: str | None, d: str | None = None, path: str | None = None) -> tuple[str, str]:
    """(service id, service dir). From --dir, else the map's node, else a folder of that name.
    With only a module path: the map node whose dir holds it, else the repo root."""
    if d is not None:
        d = _clean(d)
        return service or (Path(d).name if d != "." else root.name), d
    nodes = []
    f = lens_dir(root) / "arch.json"
    if f.exists():
        try:
            nodes = [n for n in json.loads(f.read_text()).get("nodes", []) if isinstance(n.get("dir"), str)]
        except ValueError:
            pass
    if service is not None:
        for n in nodes:
            if n["id"] == service:
                return service, _clean(n["dir"])
        if service == "." or (root / _clean(service)).is_dir():
            return service, _clean(service)
        raise ValueError(f"unknown service {service!r}: run `lens map` first, or pass --dir")
    best = None
    for n in nodes:
        nd = _clean(n["dir"])
        if (nd == "." or path == nd or path.startswith(nd + "/")) and (best is None or len(nd) > len(best[1])):
            best = (n["id"], nd)
    return best or (root.name, ".")


def code_files(root: Path, sdir: str) -> list[str]:
    """Tracked and untracked (not ignored) code files under sdir; tests, vendored and generated paths left out."""
    out = git(root, "ls-files", "-z", "-co", "--exclude-standard", "--", "." if sdir == "." else sdir)
    files = []
    for f in sorted(set(out.split("\0"))):
        if f and Path(f).suffix in CODE_EXT and not SKIP_PATH.search(f) and not STATIC.search(f):
            p = root / f
            try:
                if p.is_file() and p.stat().st_size <= MAX_BYTES:
                    files.append(f)
            except OSError:
                pass
    return files


def module_id(sdir: str, key: tuple) -> str:
    if not key:
        return sdir
    return "/".join(key) if sdir == "." else f"{sdir}/{'/'.join(key)}"


def partition(files: list[str], sdir: str) -> dict[str, str]:
    """file -> module id. Start from the top folders, then keep opening the biggest module into its subfolders while
    that keeps at most MAX_MODULES modules; folders with fewer than MIN_FILES code files then fold into their parent.
    Files directly in sdir are the module sdir itself."""
    parts = {}
    for f in files:
        rel = f if sdir == "." else f[len(sdir) + 1:]
        parts[f] = tuple(rel.split("/")[:-1])
    mods = {p[:1] for p in parts.values()}
    closed: set = set()

    def owner(p):
        while p not in mods:
            p = p[:-1]
        return p

    # A single wrapper folder (src/, app/) or one huge folder next to small ones gets opened too.
    while True:
        size: dict[tuple, int] = {}
        for p in parts.values():
            o = owner(p)
            size[o] = size.get(o, 0) + 1
        open_ = [m for m in sorted(size, key=lambda m: (-size[m], m)) if m not in closed]
        split = False
        for m in open_:
            kids = {p[:len(m) + 1] for p in parts.values() if owner(p) == m}
            if kids == {m}:  # only files, no subfolders
                closed.add(m)
                continue
            if len(mods) - 1 + len(kids) > MAX_MODULES:
                closed.add(m)
                continue
            mods = (mods - {m}) | kids
            split = True
            break
        if not split:
            break
    key = {f: owner(p) for f, p in parts.items()}
    changed = True
    while changed:
        changed = False
        count: dict[tuple, int] = {}
        for k in key.values():
            count[k] = count.get(k, 0) + 1
        small = [k for k, n in count.items() if k and n < MIN_FILES]
        if small:
            # The deepest small folders first, so a chain of thin folders folds one level at a time.
            top = max(len(k) for k in small)
            fold = {k for k in small if len(k) == top}
            for f, k in key.items():
                if k in fold:
                    key[f] = k[:-1]
            changed = True
    return {f: module_id(sdir, k) for f, k in key.items()}


def module_files(root: Path, path: str, service: str | None = None, d: str | None = None) -> tuple:
    """(service id, service dir, service files, file -> module, the module's files) for a module path.
    A path that isn't a module of the split takes every code file under it."""
    sid, sdir = service_dir(root, service, d, path)
    if not (sdir == "." or path == sdir or path.startswith(sdir + "/")):
        raise ValueError(f"{path!r} is not inside service {sid!r} ({sdir})")
    files = code_files(root, sdir)
    mod_of = partition(files, sdir)
    mine = [f for f in files if mod_of[f] == path]
    if not mine:
        mine = [f for f in files if path == "." or f.startswith(path + "/")]
        own = set(mine)
        mod_of = {f: (path if f in own else m) for f, m in mod_of.items()}
    return sid, sdir, files, mod_of, mine


def label(sdir: str, mid: str) -> str:
    if mid == sdir:
        return "(root)"
    return mid if sdir == "." else mid[len(sdir) + 1:]


MAX_JSON = 1_000_000  # the mod reads with readTextFile, capped at 1 MiB


def write(path: Path, data: dict, lists: tuple[str, ...]) -> None:
    """Write compact JSON; past MAX_JSON, halve the longest of the named lists and set truncated.
    Edges and outside entries whose ends were cut go too."""
    text = json.dumps(data, separators=(",", ":"))
    while len(text.encode()) > MAX_JSON:
        k = max(lists, key=lambda k: len(json.dumps(data[k])))
        if not data[k]:
            raise ValueError(f"{path.name}: over {MAX_JSON} bytes with nothing left to cut")
        data[k] = data[k][:len(data[k]) // 2]
        if k in ("nodes", "modules"):
            ids = {n["id"] for n in data[k]}
            data["edges"] = [e for e in data["edges"] if e["from"] in ids and e["to"] in ids]
            if "outside" in data:
                data["outside"] = [o for o in data["outside"] if o["from"] in ids]
        data["truncated"] = True
        text = json.dumps(data, separators=(",", ":"))
    path.write_text(text)


def read_source(root: Path, f: str):
    """(bytes, tree root node) for a code file, or (b"", None)."""
    from ..parse.functions import parser
    try:
        src = (root / f).read_bytes()
        return src, parser(CODE_EXT[Path(f).suffix]).parse(src).root_node
    except Exception:
        return b"", None
