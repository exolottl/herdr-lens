"""Build one service's module graph (modules/<service>.json): folders as modules, import edges between them."""
from __future__ import annotations

import time
from pathlib import Path

from ..parse.functions import CODE_EXT, functions
from ..repo import git
from .imports import TsConfigs, imports, resolve_py, resolve_ts, service_package
from .layout import code_files, label, partition, read_source, service_dir

MAX_EVIDENCE = 3


def py_roots(sdir: str) -> list[str]:
    """Where absolute Python imports start: the service dir, its src/ layout, the repo root."""
    return list(dict.fromkeys([sdir if sdir != "." else "", "src" if sdir == "." else f"{sdir}/src", ""]))


def build_modules(root: Path, service: str | None = None, d: str | None = None) -> dict:
    sid, sdir = service_dir(root, service, d)
    files = code_files(root, sdir)
    mod_of = partition(files, sdir)
    fileset = set(files)
    configs, roots, pkg = TsConfigs(root), py_roots(sdir), service_package(root, sdir)
    mods: dict[str, dict] = {}
    for m in sorted(set(mod_of.values())):
        mods[m] = {"id": m, "label": label(sdir, m), "dir": m, "files": 0, "functions": 0, "classes": 0, "loc": 0}
    edges: dict[tuple, dict] = {}
    for f in files:
        lang = CODE_EXT[Path(f).suffix]
        src, tree = read_source(root, f)
        m = mods[mod_of[f]]
        m["files"] += 1
        m["loc"] += src.count(b"\n") + (1 if src and not src.endswith(b"\n") else 0)
        if tree is None:
            continue
        for fn in functions(src, lang, calls=False, classes=True, root=tree):
            m["classes" if fn["kind"] == "class" else "functions"] += 1
        for imp in imports(tree, lang):
            if lang == "py":
                targets = resolve_py(f, imp, fileset, roots)
            else:
                t = resolve_ts(f, imp["spec"], fileset, configs, pkg)
                targets = [t] if t else []
            for to in sorted({mod_of[t] for t in targets} - {m["id"]}):
                e = edges.setdefault((m["id"], to), {"from": m["id"], "to": to, "kind": "import", "count": 0, "evidence": []})
                e["count"] += 1
                if len(e["evidence"]) < MAX_EVIDENCE:
                    e["evidence"].append({"file": f, "line": imp["line"], "text": imp["text"]})
    return {
        "version": 1, "service": sid, "dir": sdir,
        "commit": git(root, "rev-parse", "--short", "HEAD").strip(),
        "built": time.strftime("%Y-%m-%dT%H:%M:%S"), "truncated": False,
        "modules": list(mods.values()), "edges": [edges[k] for k in sorted(edges)],
    }
