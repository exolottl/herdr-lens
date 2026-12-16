"""Build one module's insides (modules/<slug>.module.json): its classes and functions, the calls between them,
and its calls out to other modules of the same service. Same node and edge shape as diff.json."""
from __future__ import annotations

import time
from pathlib import Path

from ..parse.functions import CODE_EXT, STOP, functions
from ..parse.search import find_files_with_words
from ..repo import git
from .layout import _clean, module_files, read_source

MAX_NODES, MAX_DEFS = 2000, 3


def _wanted(name: str) -> bool:
    return name not in STOP and len(name) > 2


def build_module(root: Path, path: str, service: str | None = None, d: str | None = None) -> dict:
    path = _clean(path)
    sid, sdir, files, mod_of, mine = module_files(root, path, service, d)
    byid: dict[str, tuple[dict, dict]] = {}
    lines: dict[str, list[str]] = {}
    for f in mine:
        if len(byid) > MAX_NODES:  # past the cap the rest is dropped anyway: don't spend time parsing it
            break
        src, tree = read_source(root, f)
        if tree is None:
            continue
        lines[f] = src.decode(errors="ignore").splitlines()
        for fn in functions(src, CODE_EXT[Path(f).suffix], calls=True, classes=True, root=tree):
            nid = f"{f}#{fn['qual']}"
            if nid in byid:
                # Same id twice (a @property getter and its setter, TS overloads): one node, calls merged.
                first = byid[nid][1]
                first["calls"] |= fn["calls"]
                for k, v in fn["callsites"].items():
                    first["callsites"][k] = first["callsites"].get(k, 0) + v
                for k, v in fn["calllines"].items():
                    first["calllines"].setdefault(k, v)
                continue
            n = {"id": nid, "name": fn["name"], "qual": fn["qual"], "kind": fn["kind"], "file": f,
                 "line": fn["start"], "end": fn["end"], "group": f, "exported": fn["exported"]}
            byid[nid] = (n, fn)
    fns = list(byid.values())
    truncated = len(fns) > MAX_NODES
    fns = fns[:MAX_NODES]
    nodes = [n for n, _ in fns]

    def evidence(n: dict, fn: dict, name: str) -> list[dict]:
        line = fn["calllines"].get(name, fn["start"])
        text = lines[n["file"]][line - 1].strip()[:200] if line <= len(lines[n["file"]]) else ""
        return [{"file": n["file"], "line": line, "text": text}]

    index: dict[str, list[dict]] = {}
    for n, _ in fns:
        index.setdefault(n["name"], []).append(n)
    edges: dict[tuple, list] = {}
    unresolved: set = set()
    for n, fn in fns:
        for name in fn["calls"]:
            if not _wanted(name):
                continue
            ds = index.get(name)
            if not ds:
                unresolved.add(name)
                continue
            same = [x for x in ds if x["file"] == n["file"]]
            ds = same or ds
            if len(ds) > MAX_DEFS:  # defined in too many places to say which (as in lens diff)
                continue
            for x in ds:
                if x["id"] != n["id"]:
                    edges.setdefault((n["id"], x["id"]), evidence(n, fn, name))

    # Calls out: names this module calls but doesn't define, found defined in another module of the service.
    outside = []
    if unresolved:
        own, svc = set(mine), set(files)
        defs: dict[str, list[str]] = {}
        names = sorted(unresolved)[:2000]
        for f in find_files_with_words(root, names, sdir):
            if f in own or f not in svc:
                continue
            src, tree = read_source(root, f)
            if tree is None:
                continue
            for fn in functions(src, CODE_EXT[Path(f).suffix], calls=False, classes=True, root=tree):
                if fn["name"] in unresolved:
                    defs.setdefault(fn["name"], []).append(mod_of[f])
        for n, fn in fns:
            for name, count in sorted(fn["callsites"].items()):
                ms = defs.get(name)
                if not ms or len(ms) > MAX_DEFS:
                    continue
                for m in sorted(set(ms)):
                    outside.append({"from": n["id"], "module": m, "name": name, "count": count, "evidence": evidence(n, fn, name)})

    return {
        "version": 1, "path": path, "service": sid,
        "commit": git(root, "rev-parse", "--short", "HEAD").strip(),
        "built": time.strftime("%Y-%m-%dT%H:%M:%S"), "truncated": truncated,
        "nodes": nodes, "edges": [{"from": a, "to": b, "kind": "call", "evidence": edges[(a, b)]} for a, b in sorted(edges)], "outside": outside,
    }
