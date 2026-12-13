"""Build the change graph (diff.json): changed functions, their callers and callees, by service."""
from __future__ import annotations

import time
from pathlib import Path

from ..files import SKIP_PATH
from ..parse.functions import CODE_EXT, STOP, functions
from ..parse.search import find_files_with_words
from ..repo import find_base, git
from .hunks import changed_lines, code_for, hunks
from .services import service_for, services_of


def build_diff(root: Path, base: str | None) -> dict:
    base = find_base(root, base)
    mb = git(root, "merge-base", base, "HEAD").strip() or "HEAD"
    svcs = services_of(root)
    status = {}
    for line in git(root, "diff", mb, "--name-status", "--no-renames").splitlines():
        st, _, path = line.partition("\t")
        status[path] = st[:1]
    for line in git(root, "ls-files", "--others", "--exclude-standard").splitlines():
        status[line] = "A"
    stats = {}
    for line in git(root, "diff", mb, "--numstat", "--no-renames").splitlines():
        a, d, path = line.split("\t", 2)
        stats[path] = (int(a) if a.isdigit() else 0, int(d) if d.isdigit() else 0)

    nodes: dict[str, dict] = {}
    edges: set = set()
    files = []
    parsed: dict[str, list[dict]] = {}

    def funcs_at(path: str) -> list[dict]:
        if path not in parsed:
            lang = CODE_EXT.get(Path(path).suffix)
            try:
                parsed[path] = functions((root / path).read_bytes(), lang) if lang and (root / path).exists() else []
            except OSError:
                parsed[path] = []
        return parsed[path]

    def node(path, fn, st, role, code=None):
        nid = f"{path}#{fn['qual']}"
        n = nodes.get(nid)
        if n is None:
            n = nodes[nid] = {"id": nid, "name": fn["name"], "qual": fn["qual"], "file": path, "line": fn["start"], "end": fn["end"],
                              "service": service_for(path, svcs), "status": st, "role": role, "code": code or []}
        elif role == "changed":
            n.update(status=st, role=role, code=code or n["code"])
        return n

    changed_fns = []
    for path, st in sorted(status.items()):
        add, dele = stats.get(path, (0, 0))
        if st == "A" and not add and (root / path).exists():
            try:
                add = len((root / path).read_text(errors="ignore").splitlines())
            except OSError:
                pass
        lang = CODE_EXT.get(Path(path).suffix)
        files.append({"path": path, "status": st, "add": add, "del": dele, "service": service_for(path, svcs), "code": bool(lang)})
        if not lang or SKIP_PATH.search(path):
            continue
        new_fns = funcs_at(path) if st != "D" else []
        old_src = git(root, "show", f"{mb}:{path}") if st != "A" else ""
        old_fns = functions(old_src.encode(), lang) if old_src else []
        hs = hunks(git(root, "diff", mb, "-U3", "--no-color", "--", path)) if st not in ("A",) else []
        new_l, old_l = changed_lines(hs)
        old_q = {f["qual"]: f for f in old_fns}
        new_q = {f["qual"] for f in new_fns}
        for f in new_fns:
            if st == "A" or f["qual"] not in old_q:
                body = (root / path).read_text(errors="ignore").splitlines()[f["start"] - 1:f["end"]]
                n = node(path, f, "added", "changed", [f"@@ new {f['qual']} @@"] + [f"+{l}" for l in body[:400]])
            else:
                o = old_q[f["qual"]]
                if not (any(f["start"] <= l <= f["end"] for l in new_l) or any(o["start"] <= l <= o["end"] for l in old_l)):
                    continue
                n = node(path, f, "modified", "changed", code_for(hs, (f["start"], f["end"]), "new") or code_for(hs, (o["start"], o["end"]), "old"))
            changed_fns.append((n, f))
        for f in old_fns:
            if f["qual"] not in new_q:
                body = old_src.splitlines()[f["start"] - 1:f["end"]]
                n = node(path, f, "deleted", "changed", [f"@@ removed {f['qual']} @@"] + [f"-{l}" for l in body[:400]])
                changed_fns.append((n, f))

    # One hop out: who calls each changed function (a deleted one leaves those callers broken), and what it calls.
    # One repo search for all the names at once, then each candidate file is parsed once.
    MAX_CHANGED, MAX_FILES, MAX_LINKS = 250, 600, 10
    truncated = len(changed_fns) > MAX_CHANGED
    work = changed_fns[:MAX_CHANGED]
    names = {f["name"] for _, f in work if f["name"] not in STOP and len(f["name"]) > 2}
    callees = {c for n, f in work if n["status"] != "deleted" for c in f["calls"] if c not in STOP and len(c) > 2}
    wanted = sorted(names | callees)
    index: dict[str, list[tuple[str, dict]]] = {}   # function name -> definitions in candidate files
    callers_of: dict[str, list[tuple[str, dict]]] = {}
    if wanted:
        args = []
        for w in wanted[:2000]:
            args += ["-e", w]
        cand = find_files_with_words(root, wanted[:2000])
        cand = [c for c in cand if not SKIP_PATH.search(c)][:MAX_FILES]
        truncated = truncated or len(cand) >= MAX_FILES
        for cf in cand:
            for g in funcs_at(cf):
                index.setdefault(g["name"], []).append((cf, g))
                for c in g["calls"] & names:
                    callers_of.setdefault(c, []).append((cf, g))
    for n, f in work:
        for cf, g in callers_of.get(f["name"], [])[:MAX_LINKS]:
            if cf == n["file"] and g["qual"] == f["qual"]:
                continue
            c = node(cf, g, "context", "caller")
            edges.add((c["id"], n["id"]))
        if n["status"] == "deleted":
            continue
        count = 0
        for callee in sorted(f["calls"] & callees):
            if callee == f["name"]:
                continue
            same = [(n["file"], g) for g in funcs_at(n["file"]) if g["name"] == callee]
            ds = same or index.get(callee, [])
            if not ds or len(ds) > 3:  # unknown, or defined in too many places to say which
                continue
            for df, g in ds:
                c = node(df, g, "context", "callee")
                edges.add((n["id"], c["id"]))
            count += 1
            if count >= MAX_LINKS:
                break

    touched = sorted({n["service"] for n in nodes.values() if n["role"] == "changed"} | {f["service"] for f in files})
    return {
        "version": 1, "repo": str(root), "name": root.name,
        "branch": git(root, "branch", "--show-current").strip() or "HEAD",
        "base": base, "mergeBase": mb[:10], "head": git(root, "rev-parse", "--short", "HEAD").strip(),
        "built": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "files": files, "services": touched, "truncated": truncated,
        "nodes": list(nodes.values()), "edges": [{"from": a, "to": b} for a, b in sorted(edges)],
    }
