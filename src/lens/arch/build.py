"""Build the architecture map (arch.json): nodes for packages, infra and external APIs; edges with evidence."""
from __future__ import annotations

import re
import time
from pathlib import Path

from ..files import grep, line_of, scoped
from ..repo import git
from .compose import compose_files, read_compose
from .externals import EXTERNALS, sdk_use
from .packages import read_packages


def build(root: Path) -> dict:
    pkgs = read_packages(root)
    infra = read_compose(root, pkgs)
    for p in pkgs:
        fw, port = p.get("framework") or [], p.get("port")
        if port:
            p["kind"] = "app"
        p["sub"] = (" + ".join(fw[:2]) + (f" :{port}" if port else "")).strip() if (fw or port) else "library"
    nodes, edges = [], []
    by_pkg = {p["pkg"]: p for p in pkgs}
    for p in pkgs:
        nodes.append({k: p[k] for k in ("id", "label", "kind", "sub", "evidence")} | {"dir": p["dir"], "services": p.get("services", [])})
    for n in infra:
        nodes.append({k: n[k] for k in ("id", "label", "kind", "sub", "evidence")})

    def edge(a, b, label, kind, ev):
        if ev and a != b:
            edges.append({"from": a, "to": b, "label": label, "kind": kind, "evidence": ev})

    for p in pkgs:
        paths = scoped(p["dir"])
        # Workspace imports: an app or lib that depends on another package.
        for dep in sorted(p.get("workspace_deps", ())):
            q = by_pkg.get(dep)
            if q:
                pj = f"{p['dir']}/package.json"
                edge(p["id"], q["id"], "imports", "import", [{"file": pj, "line": line_of(root / pj, f'"{dep}"'), "text": f'"{dep}": "workspace:*"'}])
        # Infra: connection strings, env names, the compose service name as a host, or host:port.
        for n in infra:
            hosts = "|".join(re.escape(x) for x in n["names"])
            ports = "|".join(n["ports"])
            pat = n["hints"] + (f"|[/@](localhost|127\\.0\\.0\\.1|{hosts}):({ports})\\b" if ports else "")
            edge(p["id"], n["id"], n["scheme"], "infra", grep(root, pat, paths))
        # Other apps over HTTP: their port on localhost, or an API URL setting naming it.
        # A UI app (Next.js, Vite) is linked to, not called: its URL in CORS or redirect settings is no edge.
        for q in pkgs:
            if q is p or not q.get("port"):
                continue
            ui = bool(set(q.get("framework") or []) & {"Next.js", "Vite", "React", "Astro", "Nuxt", "Remix"})
            pat = rf"(localhost|127\.0\.0\.1):{q['port']}\b" + (r"[^'\"\s]*/api\b" if ui else "")
            edge(p["id"], q["id"], "HTTP", "http", grep(root, pat, paths))
        # External APIs, from SDK imports.
        for xid, label, pat in EXTERNALS:
            ev = [h for h in grep(root, pat, paths, 40) if sdk_use(h)][:2]
            if ev:
                if not any(n["id"] == xid for n in nodes):
                    nodes.append({"id": xid, "label": label, "kind": "external", "sub": "external API", "evidence": []})
                edge(p["id"], xid, "SDK", "external", ev)

    used = {e["from"] for e in edges} | {e["to"] for e in edges}
    kept = [n for n in nodes if n["id"] in used or n["kind"] in ("app",)]
    pkg_ids = {p["id"] for p in pkgs}
    if not any(n["id"] in pkg_ids for n in kept):
        # A repo of libraries with no edges (a single-package CLI) would draw nothing, and leave nothing to drill into.
        kept = [n for n in nodes if n["id"] in pkg_ids] + kept
    nodes = kept
    return {
        "version": 1, "repo": str(root), "name": root.name,
        "branch": git(root, "branch", "--show-current").strip() or "HEAD",
        "commit": git(root, "rev-parse", "--short", "HEAD").strip(),
        "built": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "sources": [str(p.relative_to(root)) for p in compose_files(root)],
        "nodes": nodes, "edges": edges,
    }
