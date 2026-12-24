"""Workspace packages (npm/pnpm workspaces, pyproject, go.mod, Cargo.toml): services and libraries, their framework and port."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from ..files import SKIP_PATH, grep, line_of, scoped
from .cargo import crate_dirs, read_crate
from .gomod import go_dirs, read_go_module

FRAMEWORKS = [  # (dependency, label, is_server)
    ("next", "Next.js", True), ("@nestjs/core", "NestJS", True), ("express", "Express", True),
    ("fastify", "Fastify", True), ("koa", "Koa", True), ("hono", "Hono", True), ("vite", "Vite", True),
    ("react-scripts", "React", True), ("@remix-run/node", "Remix", True), ("nuxt", "Nuxt", True),
    ("astro", "Astro", True), ("electron", "Electron", False),
]
PY_FRAMEWORKS = [("fastapi", "FastAPI"), ("django", "Django"), ("flask", "Flask"), ("celery", "Celery"),
                 ("starlette", "Starlette"), ("aiohttp", "aiohttp")]


def workspace_dirs(root: Path) -> list[str]:
    dirs: list[str] = []
    ws = root / "pnpm-workspace.yaml"
    pats: list[str] = []
    if ws.exists():
        pats = (yaml.safe_load(ws.read_text()) or {}).get("packages", []) or []
    pj = root / "package.json"
    if not pats and pj.exists():
        w = json.loads(pj.read_text()).get("workspaces", [])
        pats = w.get("packages", []) if isinstance(w, dict) else w
    for p in pats:
        if p.startswith("!"):
            continue
        for d in sorted(root.glob(p.rstrip("/"))):
            if d.is_dir():
                dirs.append(str(d.relative_to(root)))
    for pp in sorted(root.glob("*/pyproject.toml")) + sorted(root.glob("*/*/pyproject.toml")):
        rel = str(pp.parent.relative_to(root))
        if rel not in dirs and not SKIP_PATH.search(rel + "/"):
            dirs.append(rel)
    dirs += [d for d in go_dirs(root) if d not in dirs]
    dirs += [d for d in crate_dirs(root) if d not in dirs]
    if not dirs:
        dirs.append(".")
    return dirs


INFRA_PORTS = {"6379", "27017", "5432", "3306", "5672", "15672", "9000", "9001", "9092", "4222", "9200", "8081", "8123"}


def find_port(root: Path, d: str, scripts: dict, framework: list[str]) -> tuple[int | None, dict | None]:
    """The port an app serves on: a script flag, its bundler config, its dev config, else the framework default."""
    for name in ("dev", "start", "serve", "preview"):
        s = scripts.get(name, "")
        m = re.search(r"(?:-p|--port)[ =](\d{2,5})|PORT=(\d{2,5})", s)
        if m:
            return int(m.group(1) or m.group(2)), {"file": f"{d}/package.json", "line": line_of(root / d / "package.json", s[:40]), "text": f'"{name}": "{s}"'}
    for globs in (["vite.config.*", "next.config.*"], ["*config*development*", "*config*dev*", "*.env.development", "*.env"], ["*config*"]):
        for hit in grep(root, r"(?i)\b(server_)?port\b\W{0,4}(\d{4})\b", [f"{d}/{g}" for g in globs], 20):
            port = re.search(r"(?i)port\W{0,4}(\d{4})", hit["text"]).group(1)
            if port not in INFRA_PORTS:
                return int(port), hit
    if "Next.js" in framework:
        return 3000, None
    return None, None


def read_packages(root: Path) -> list[dict]:
    pkgs = []
    dirs = workspace_dirs(root)
    for d in dirs:
        pdir = root / d
        node = {"dir": d, "evidence": [], "deps": set(), "py": False}
        pj, pp = pdir / "package.json", pdir / "pyproject.toml"
        label, framework, server = None, [], False
        scripts: dict = {}
        if pj.exists():
            data = json.loads(pj.read_text())
            label = data.get("name")
            scripts = data.get("scripts", {}) or {}
            deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
            node["deps"] = set(deps)
            node["workspace_deps"] = {k for k, v in deps.items() if str(v).startswith("workspace:")}
            for dep, fw, srv in FRAMEWORKS:
                if dep in data.get("dependencies", {}) or (dep in deps and dep in ("vite", "next")):
                    framework.append(fw)
                    server = server or srv
                    break
            node["evidence"].append({"file": f"{d}/package.json" if d != "." else "package.json", "line": 1, "text": f'"name": "{label}"'})
        if pp.exists():
            text = pp.read_text(errors="ignore")
            node["py"] = True
            m = re.search(r'^name\s*=\s*"([^"]+)"', text, re.M)
            label = label or (m.group(1) if m else None)
            for dep, fw in PY_FRAMEWORKS:
                if re.search(rf'["\']{dep}[\s"\'<>=~\[]', text, re.I):
                    if fw not in framework:
                        framework.append(fw)
                    server = True
            node["evidence"].append({"file": f"{d}/pyproject.toml", "line": 1, "text": f'name = "{label}"'})
        go = read_go_module(root, d, [p for p in scoped(d, dirs) if p.endswith(".go") or p.startswith(":")]) if (pdir / "go.mod").exists() else None
        if go:
            label = label or go["module"]
            framework += go["framework"]
            server = server or go["serves"]
            node["workspace_deps"] = node.get("workspace_deps", set()) | set(go["requires"])
            node["go_requires"] = go["requires"]
            node["evidence"] += go["evidence"]
        crate = read_crate(root, d, [p for p in scoped(d, dirs) if p.endswith(".rs") or p.startswith(":")]) if (pdir / "Cargo.toml").exists() else None
        if crate:
            label = label or crate["name"]
            framework += crate["framework"]
            server = server or crate["serves"]
            node["crates"] = crate["crates"]
            node["evidence"] += crate["evidence"]
        if not label:
            continue
        port, pev = next((m["port"] for m in (go, crate) if m and m["port"]), None), None
        if not port and (pj.exists() or pp.exists() or not (go or crate)):
            port, pev = find_port(root, d, scripts, framework)
        if pev:
            node["evidence"].append(pev)
        if d in ("tests", "e2e") or label.endswith("-tests") or label.endswith("/tests"):
            continue
        name = Path(d).name if d != "." else root.name
        node.update({
            "id": re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
            "label": name.capitalize() if name.islower() else name,
            "pkg": label, "kind": "app" if server or port else "lib",
            "framework": framework, "port": port,
        })
        pkgs.append(node)
    return pkgs
