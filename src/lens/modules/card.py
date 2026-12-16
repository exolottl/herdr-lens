"""Build a module's card (modules/<slug>.card.json): public API and routes, internal and package imports,
env var names it reads, CODEOWNERS rules, test files that import it, and 90-day churn from git log.
--fast leaves out the two slow parts, tests and churn (both null)."""
from __future__ import annotations

import re
import time
from pathlib import Path

from ..parse.functions import CODE_EXT, functions
from ..repo import git
from .graph import py_roots
from .imports import TsConfigs, imports, package_of, resolve_py, resolve_ts, service_package
from .layout import MAX_BYTES, _clean, module_files, read_source

MAX_API, MAX_ENV, MAX_TESTS, MAX_OWNERS, MAX_PACKAGES, DAYS = 200, 100, 100, 20, 50, 90

ROUTES = {  # decorator or call that declares an HTTP route; a path on the next line counts too
    "py": re.compile(r"""^[ \t]*@\w+(?:\.\w+)*\.(get|post|put|patch|delete|head|options|route|api_route|websocket)\(\s*[rbuf]?["']([^"']*)["']([^)]*)""", re.M),
    "ts": re.compile(r"""^[ \t]*(?:@(Get|Post|Put|Patch|Delete|All|Head|Options)\(\s*(?:["'`]([^"'`]*))?"""
                     r"""|(?:app|router|\w+Router|routes?)\.(get|post|put|patch|delete|all|head|options)\(\s*["'`](/[^"'`]*))""", re.M),
}
METHODS = re.compile(r"""methods\s*=\s*[\[(]([^\])]*)""")
NEXT_ROUTE = re.compile(r"(^|/)route\.[jt]sx?$")
HTTP = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
# Env var reads, found in the syntax tree, so comments and strings don't count.
ENV_QUERY = {
    "py": """
      (call function: [(attribute) (identifier)] @fn arguments: (argument_list . (string) @name)
        (#any-of? @fn "os.getenv" "getenv" "os.environ.get" "environ.get" "os.environ.setdefault" "environ.setdefault"))
      (subscript value: [(attribute) (identifier)] @fn subscript: (string) @name (#any-of? @fn "os.environ" "environ"))""",
    "ts": """
      (member_expression object: (_) @fn property: (property_identifier) @name (#match? @fn "^(process|import\\.meta)\\.env$"))
      (subscript_expression object: (_) @fn index: (string) @name (#match? @fn "^(process|import\\.meta)\\.env$"))
      (variable_declarator name: (object_pattern) @pattern value: (_) @fn (#match? @fn "^(process|import\\.meta)\\.env$"))""",
}
ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_env_queries: dict = {}
TEST = re.compile(r"(^|/)(test|tests|__tests__|e2e)/|\.(test|spec)\.[jt]sx?$|_test\.py$|(^|/)test_[^/]*\.py$")
CODEOWNERS = [".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"]


def env_names(tree, lang: str) -> list[tuple[str, int]]:
    """(NAME, line) for each env var read: os.environ / os.getenv in Python, process.env / import.meta.env in TS/JS."""
    from tree_sitter import Query, QueryCursor

    from ..parse.functions import parser
    g = "py" if lang == "py" else "ts"
    if lang not in _env_queries:
        _env_queries[lang] = QueryCursor(Query(parser(lang).language, ENV_QUERY[g]))
    out = []
    for _, cap in _env_queries[lang].matches(tree):
        for n in cap.get("name", []):
            out.append((re.sub(r"""^[rbuRBU]*["'`]+|["'`]+$""", "", n.text.decode(errors="ignore")), n.start_point[0] + 1))
        for p in cap.get("pattern", []):  # const { A, B: b } = process.env
            for c in p.children:
                k = c if c.type == "shorthand_property_identifier_pattern" else c.child_by_field_name("key") if c.type == "pair_pattern" else None
                if k is not None:
                    out.append((k.text.decode(errors="ignore"), k.start_point[0] + 1))
    return [(n, l) for n, l in out if ENV_NAME.match(n)]


def _glob_rx(pattern: str) -> re.Pattern:
    """A CODEOWNERS (gitignore-style) pattern as a regex over repo paths; a match also covers everything below,
    except for `dir/*`, which GitHub reads as the files directly in dir."""
    anchored = pattern.startswith("/") or "/" in pattern.rstrip("/")
    p = pattern.strip("/")
    rx = re.sub(r"\\\*\\\*/?|\\\*|\\\?", lambda m: {"\\*\\*/": "(?:.*/)?", "\\*\\*": ".*", "\\*": "[^/]*", "\\?": "[^/]"}[m.group(0)], re.escape(p))
    return re.compile(("^" if anchored else "^(?:.*/)?") + rx + ("$" if pattern.endswith("/*") else r"(?:/.*)?$"))


def owners(root: Path, path: str, files: list[str]) -> list[dict]:
    for cf in CODEOWNERS:
        try:
            lines = (root / cf).read_text(errors="ignore").splitlines()
        except OSError:
            continue
        out = []
        probes = [path] + files
        for i, l in enumerate(lines, 1):
            parts = l.split("#", 1)[0].split()
            if not parts:
                continue  # a pattern with no owners stays: on GitHub it un-owns those paths
            rx = _glob_rx(parts[0])
            if any(rx.match(p) for p in probes):
                out.append({"pattern": parts[0], "owners": parts[1:], "file": cf, "line": i})
        return out[-MAX_OWNERS:]  # GitHub applies the last match: keep the tail
    return []


def churn(root: Path, files: list[str]) -> dict:
    # A big module is passed as its folders (files directly in each), not thousands of file pathspecs.
    specs = files if len(files) <= 200 else sorted({f":(glob){Path(f).parent.as_posix()}/*" for f in files})
    out = git(root, "log", f"--since={DAYS}.days", "--no-merges", "--numstat", "--format=%x00%an", "--", *specs) if files else ""
    commits, add, dele, authors = 0, 0, 0, {}
    for l in out.splitlines():
        if l.startswith("\0"):
            commits += 1
            authors[l[1:]] = authors.get(l[1:], 0) + 1
        elif l.count("\t") >= 2:
            a, d, _ = l.split("\t", 2)
            add += int(a) if a.isdigit() else 0
            dele += int(d) if d.isdigit() else 0
    top = sorted(authors.items(), key=lambda x: (-x[1], x[0]))[:10]
    return {"days": DAYS, "commits": commits, "add": add, "del": dele, "authors": [{"name": n, "commits": c} for n, c in top]}


def test_files(root: Path) -> list[str]:
    """Test files anywhere in the repo: tests often live outside the service (a top-level tests/ or e2e/)."""
    out = git(root, "ls-files", "-z", "-co", "--exclude-standard")
    return sorted(f for f in set(out.split("\0")) if f and Path(f).suffix in CODE_EXT and TEST.search(f) and "node_modules/" not in f)


# A quick look at import lines, to skip most test files before parsing; tree-sitter confirms every hit.
QUICK = {
    "py": re.compile(r"^[ \t]*(?:from[ \t]+(\.*)([\w.]*)[ \t]+import[ \t]+\(?([\w ,*]+)|import[ \t]+([\w.]+))", re.M),
    "ts": re.compile(r"""(?:\bfrom|\bimport|\brequire\(|\bimport\()\s*['"]([^'"\n]+)['"]"""),
}


def _quick_imports(text: str, lang: str) -> list[dict]:
    if lang != "py":
        return [{"spec": m.group(1)} for m in QUICK["ts"].finditer(text)]
    out = []
    for m in QUICK["py"].finditer(text):
        if m.group(4):
            out.append({"level": 0, "module": m.group(4), "names": []})
        else:
            names = [n.split()[0] for n in m.group(3).split(",") if n.strip()]
            out.append({"level": len(m.group(1)), "module": m.group(2), "names": names})
    return out


def _route_name(group: str, m: re.Match) -> str | None:
    g = m.groups()
    if group == "py":
        method, rpath, rest = g
        if method in ("route", "api_route"):  # Flask/FastAPI: the methods= list, else any method
            mm = METHODS.search(rest or "")
            ms = re.findall(r"[A-Za-z]+", mm.group(1)) if mm else []
            method = "|".join(x.upper() for x in ms) or "ANY"
        return f"{method.upper()} {rpath}".strip()
    method, rpath = (g[0], g[1]) if g[0] else (g[2], g[3])
    return f"{method.upper()} {rpath or ''}".strip() if method else None


def build_card(root: Path, path: str, service: str | None = None, d: str | None = None, fast: bool = False) -> dict:
    path = _clean(path)
    sid, sdir, files, mod_of, mine = module_files(root, path, service, d)
    fileset, configs, roots, spkg = set(files), TsConfigs(root), py_roots(sdir), service_package(root, sdir)
    api, env, internal, packages = [], {}, {}, {}

    def targets(f, lang, imp):
        if lang == "py":
            return resolve_py(f, imp, fileset, roots)
        t = resolve_ts(f, imp["spec"], fileset, configs, spkg)
        return [t] if t else []

    for f in mine:
        lang = CODE_EXT[Path(f).suffix]
        src, tree = read_source(root, f)
        if tree is None:
            continue
        text = src.decode(errors="ignore")
        lines = text.splitlines()
        group = "py" if lang == "py" else "ts"
        for fn in functions(src, lang, calls=False, classes=True, root=tree):
            if fn["kind"] == "method" or not fn["exported"]:
                continue
            kind = "route" if group == "ts" and fn["name"] in HTTP and NEXT_ROUTE.search(f) else fn["kind"]
            api.append({"name": fn["name"], "kind": kind, "file": f, "line": fn["start"], "text": lines[fn["start"] - 1].strip()[:200]})
        for m in ROUTES[group].finditer(text):
            name = _route_name(group, m)
            if name:
                i = text.count("\n", 0, m.start()) + 1
                api.append({"name": name, "kind": "route", "file": f, "line": i, "text": lines[i - 1].strip()[:200]})
        for name, i in env_names(tree, lang):
            env.setdefault(name, {"name": name, "file": f, "line": i})
        for imp in imports(tree, lang):
            ts = targets(f, lang, imp)
            for mod in sorted({mod_of[t] for t in ts} - {path}):
                internal[mod] = internal.get(mod, 0) + 1
            if not ts:
                pkg = package_of(f, imp, lang, configs, spkg)
                if pkg:
                    packages[pkg] = packages.get(pkg, 0) + 1

    # Tests: test files that import a file of this module. They mean reading every test file in the repo, so --fast
    # leaves them (and churn) to the full card, which keeps --fast under a second on big repos.
    own, tests = set(mine), []
    for f in [] if fast else test_files(root):
        lang = CODE_EXT[Path(f).suffix]
        try:
            if (root / f).stat().st_size > MAX_BYTES:
                continue
            text = (root / f).read_text(errors="ignore")
        except OSError:
            continue
        if not any(t in own for imp in _quick_imports(text, lang) for t in targets(f, lang, imp)):
            continue
        src, tree = read_source(root, f)
        if tree is not None and any(t in own for imp in imports(tree, lang) for t in targets(f, lang, imp)):
            tests.append({"file": f})
            if len(tests) >= MAX_TESTS:
                break

    api.sort(key=lambda a: (a["kind"] != "route", a["file"], a["line"]))
    by_count = lambda d_, key: [{key: k, "count": v} for k, v in sorted(d_.items(), key=lambda x: (-x[1], x[0]))]
    return {
        "version": 1, "path": path, "service": sid,
        "commit": git(root, "rev-parse", "--short", "HEAD").strip(),
        "built": time.strftime("%Y-%m-%dT%H:%M:%S"), "fast": fast,
        "api": api[:MAX_API],
        "imports": {"internal": by_count(internal, "module"), "packages": by_count(packages, "name")[:MAX_PACKAGES]},
        "env": sorted(env.values(), key=lambda e: e["name"])[:MAX_ENV],
        "owners": owners(root, path, mine),
        "tests": None if fast else tests,
        "churn": None if fast else churn(root, mine),
    }
