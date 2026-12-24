"""Go modules: each go.mod is a service or library, with its framework, port and required modules."""
from __future__ import annotations

import re
from pathlib import Path

from ..files import SKIP_PATH, grep


def _imports(path: str) -> str:
    return rf'^\s*(import\s+)?(\w+\s+)?"{re.escape(path)}(/v\d+)?"'


GO_FRAMEWORKS = [  # (pattern, label)
    (_imports("github.com/gin-gonic/gin"), "Gin"), (_imports("github.com/labstack/echo"), "Echo"), (_imports("github.com/gofiber/fiber"), "Fiber"),
    (_imports("github.com/go-chi/chi"), "chi"), (_imports("github.com/gorilla/mux"), "Gorilla"), (r"\bgrpc\.NewServer\(", "gRPC"),
]
_LISTEN = r"\b(ListenAndServe(TLS)?|Listen|Run|Start)\("
_REQUIRE = re.compile(r"^\s*(?:require\s+)?([\w.\-~]+(?:/[\w.\-~]+)*)\s+v\d\S*\s*(?://.*)?$")


def go_dirs(root: Path) -> list[str]:
    """Folders with a go.mod: the repo root, or up to two levels down."""
    out = []
    for pat in ("go.mod", "*/go.mod", "*/*/go.mod"):
        for f in sorted(root.glob(pat)):
            rel = str(f.parent.relative_to(root))
            if not rel.startswith(".") or rel == ".":
                if not SKIP_PATH.search(rel + "/"):
                    out.append(rel)
    return out


def read_go_module(root: Path, d: str, paths: list[str]) -> dict | None:
    """The module's path, required modules with the go.mod line of each, framework, port, and whether it serves."""
    rel = f"{d}/go.mod" if d != "." else "go.mod"
    lines = (root / rel).read_text(errors="ignore").splitlines()
    module, line, requires = None, 1, {}
    for i, l in enumerate(lines, 1):
        if m := re.match(r'module\s+"?([^\s"]+)', l):
            module, line = m.group(1), i
        elif m := _REQUIRE.match(l):
            requires[m.group(1)] = {"file": rel, "line": i, "text": l.strip()}
    if not module:
        return None
    # An import, not a requirement: go.mod also lists what dependencies need.
    frameworks = [(label, hit) for pat, label in GO_FRAMEWORKS if (hit := grep(root, pat, paths, 1))]
    listens = grep(root, _LISTEN + r"""[^"]*"[\w.]*:\d{2,5}\"""", paths, 1)
    port = int(re.search(r':(\d{2,5})"', listens[0]["text"]).group(1)) if listens else None
    serves = bool(listens or frameworks or grep(root, r"\bhttp\.(ListenAndServe|Server\{)", paths, 1))
    return {"module": module, "requires": requires, "port": port, "serves": serves,
            "framework": [f for f, _ in frameworks],
            "evidence": [{"file": rel, "line": line, "text": f"module {module}"}, *(h[0] for _, h in frameworks), *listens]}
