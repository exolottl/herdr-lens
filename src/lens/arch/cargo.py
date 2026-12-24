"""Rust crates: each Cargo.toml package is a service or library, with its framework, port and in-repo crates."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

from ..files import SKIP_PATH, grep

_CODE = r"^(?!\s*//).*"  # not a comment: Rust docs are full of example servers
RUST_FRAMEWORKS = [  # (crate, label, how a server starts)
    ("axum", "Axum", r"\b(axum::serve|Server::bind|axum_server::bind\w*)\("), ("actix-web", "Actix", r"\bHttpServer::new\("),
    ("rocket", "Rocket", r"\brocket::(build|ignite|custom)\("), ("warp", "Warp", r"\bwarp::serve\("),
    ("poem", "Poem", r"\bServer::new\("), ("tonic", "gRPC", r"\bServer::builder\("),
]
_PORTS = [
    r'\w*(?:bind|listen|serve)\w*\(.*"[^"/]*:(\d{2,5})"',                               # bind("0.0.0.0:3000")
    r'\b(?:from|new|bind|run|serve)\(\(?(?:\[[\d, ]+\]|"[^"]+"),\s*(\d{2,5})\)',        # from(([0, 0, 0, 0], 3000))
    r'\baddr\w*\s*(?::[^=]+)?=\s*"[^"/]*:(\d{2,5})"',                                   # let addr = "[::1]:50051".parse()
]


def _manifest(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(errors="ignore"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def crate_dirs(root: Path) -> list[str]:
    """Folders with a crate: the repo root, up to two levels down, and the members of any workspace among those."""
    found: list[Path] = []
    for pat in ("Cargo.toml", "*/Cargo.toml", "*/*/Cargo.toml"):
        for f in sorted(root.glob(pat)):
            found.append(f.parent)
            ws = _manifest(f).get("workspace", {})
            for m in ws.get("members", []):
                found += [d for d in sorted(f.parent.glob(m)) if (d / "Cargo.toml").exists()]
    out = []
    for d in found:
        if not d.is_relative_to(root) or ".." in d.parts:
            continue
        rel = str(d.relative_to(root))
        skip = SKIP_PATH.search(rel + "/") or re.search(r"(^|/)(\.[^/]+|target|examples|benches|fuzz)/", rel + "/")
        if rel not in out and (rel == "." or not skip) and "package" in _manifest(d / "Cargo.toml"):
            out.append(rel)
    return out


def _dependency_lines(text: str) -> dict[str, tuple[int, str]]:
    """Dependency name -> its line in Cargo.toml, leaving out dev-dependencies."""
    out: dict = {}
    section = ""
    for i, l in enumerate(text.splitlines(), 1):
        if m := re.match(r"\s*\[([^\[\]]+)\]", l):
            section = m.group(1)
            name = re.search(r"(?<!dev-)dependencies\.([\w-]+)$", section)
        else:
            name = re.match(r'\s*"?([\w-]+)"?\s*[.=]', l) if re.search(r"(^|\.|build-)dependencies$", section) else None
        if name:
            out.setdefault(name.group(1), (i, l.strip()))
    return out


def read_crate(root: Path, d: str, paths: list[str]) -> dict | None:
    """The crate's name, the in-repo crates it depends on ({dir: Cargo.toml line}), framework, port, and whether it serves."""
    rel = f"{d}/Cargo.toml" if d != "." else "Cargo.toml"
    data = _manifest(root / rel)
    name = data.get("package", {}).get("name")
    if not name:
        return None
    text = (root / rel).read_text(errors="ignore")
    deps: dict = {}
    for table in (data, *data.get("target", {}).values()):
        deps |= table.get("build-dependencies", {}) | table.get("dependencies", {})
    # `dep.workspace = true` takes its path from the workspace's own Cargo.toml, somewhere above.
    base, shared = root / d, {}
    for up in [root / d, *(root / d).parents]:
        if not up.is_relative_to(root):
            break
        if "workspace" in (w := _manifest(up / "Cargo.toml")):
            base, shared = up, w["workspace"].get("dependencies", {})
            break
    lines, crates = _dependency_lines(text), {}
    for dep, spec in deps.items():
        at = root / d
        if isinstance(spec, dict) and spec.get("workspace"):
            at, spec = base, shared.get(dep)
        if isinstance(spec, dict) and "path" in spec and dep in lines:
            target = (at / spec["path"]).resolve()
            if target.is_relative_to(root.resolve()):
                n, line = lines[dep]
                crates[str(target.relative_to(root.resolve()))] = {"file": rel, "line": n, "text": line}
    code = [*paths, *(f":(exclude){d}/{x}" if d != "." else f":(exclude){x}" for x in ("examples", "benches"))]
    frameworks = [(label, hit) for dep, label, pat in RUST_FRAMEWORKS if dep in deps and (hit := grep(root, _CODE + pat, code, 1))]
    binary = "bin" in data or (root / d / "src/main.rs").exists() or (root / d / "src/bin").is_dir()
    port, listens = None, []
    # A library that binds a port does so in its tests.
    for pat in _PORTS if frameworks or binary else ():
        if listens := grep(root, _CODE + pat, code, 1):
            port = int(re.search(pat, listens[0]["text"]).group(1))
            break
    line = next((i for i, l in enumerate(text.splitlines(), 1) if re.match(r"\s*name\s*=", l)), 1)
    return {"name": name, "crates": crates, "port": port, "serves": bool(frameworks or port), "framework": [f for f, _ in frameworks],
            "evidence": [{"file": rel, "line": line, "text": f'name = "{name}"'}, *(h[0] for _, h in frameworks), *listens]}
