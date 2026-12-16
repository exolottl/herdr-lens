"""Import statements in a source file, and the files inside the repo they resolve to (Python, TS/JS + tsconfig aliases)."""
from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path

from ..parse.functions import parser

QUERIES = {
    "py": "(import_statement) @stmt (import_from_statement) @stmt",
    "ts": """(import_statement source: (string) @src) @stmt
             (export_statement source: (string) @src) @stmt
             (import_statement (import_require_clause source: (string) @src)) @stmt
             (call_expression function: [(identifier) (import)] @fn arguments: (arguments . (string) @src)) @stmt""",
}
_queries: dict = {}


def _query(lang: str):
    if lang not in _queries:
        from tree_sitter import Query, QueryCursor
        _queries[lang] = QueryCursor(Query(parser(lang).language, QUERIES["py" if lang == "py" else "ts"]))
    return _queries[lang]


def _text(node) -> str:
    return " ".join(node.text.decode(errors="ignore").split())[:200]


def imports(root_node, lang: str) -> list[dict]:
    """[{line, text, spec}] for TS/JS (spec is the module string), [{line, text, level, module, names}] for Python."""
    out = []
    for _, cap in _query(lang).matches(root_node):
        stmt = cap["stmt"][0]
        if lang != "py":
            fn = cap.get("fn")
            if fn and fn[0].text not in (b"require", b"import"):
                continue
            spec = cap["src"][0].text.decode(errors="ignore")[1:-1]
            out.append({"line": stmt.start_point[0] + 1, "text": _text(stmt), "spec": spec})
            continue
        base = {"line": stmt.start_point[0] + 1, "text": _text(stmt)}
        if stmt.type == "import_statement":
            for c in stmt.children_by_field_name("name"):
                n = c.child_by_field_name("name") if c.type == "aliased_import" else c
                out.append(base | {"level": 0, "module": n.text.decode(), "names": []})
            continue
        mod = stmt.child_by_field_name("module_name")
        level, name = 0, ""
        if mod is not None and mod.type == "relative_import":
            for c in mod.children:
                if c.type == "import_prefix":
                    level = len(c.text.strip())
                elif c.type == "dotted_name":
                    name = c.text.decode()
        elif mod is not None:
            name = mod.text.decode()
        names = []
        for c in stmt.children_by_field_name("name"):
            n = c.child_by_field_name("name") if c.type == "aliased_import" else c
            names.append(n.text.decode())
        out.append(base | {"level": level, "module": name, "names": names})
    out.sort(key=lambda i: i["line"])
    return out


def _norm(p: str) -> str:
    p = posixpath.normpath(p)
    return "" if p == "." else p


def resolve_py(path: str, imp: dict, files: set[str], roots: list[str]) -> list[str]:
    """Files an import names: a submodule per imported name when one exists, else the module itself."""
    if imp["level"]:
        base = posixpath.dirname(path)
        for _ in range(imp["level"] - 1):
            base = posixpath.dirname(base)
        bases = [base]
    else:
        bases = roots
    parts = imp["module"].split(".") if imp["module"] else []
    for b in bases:
        stem = _norm(posixpath.join(b or ".", *parts))
        hits = [f for n in imp["names"] for f in (_norm(posixpath.join(stem or ".", f"{n}.py")), _norm(posixpath.join(stem or ".", n, "__init__.py")))
                if f in files]
        if hits:
            return hits
        if not stem:
            continue
        for f in (f"{stem}.py", f"{stem}/__init__.py"):
            if f in files:
                return [f]
    return []


TS_EXT = [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"]


def ts_file(p: str, files: set[str]) -> str | None:
    p = _norm(p)
    cands = [p] + [p + e for e in TS_EXT] + [f"{p}/index{e}" for e in TS_EXT]
    stem, ext = posixpath.splitext(p)
    if ext in (".js", ".jsx", ".mjs", ".cjs"):
        # ESM TypeScript imports "./x.js" for ./x.ts.
        cands += [stem + e for e in (".ts", ".tsx", ".mts", ".cts")]
    return next((c for c in cands if c in files), None)


def _jsonc(text: str) -> dict:
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        d = json.loads(text)
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _by_specificity(paths: list) -> list:
    """TypeScript's order: an exact key first, then wildcards by the longest prefix before the *."""
    return sorted(paths, key=lambda p: (p[2], -len(p[0])))


class TsConfigs:
    """The nearest tsconfig.json / jsconfig.json above a file: baseUrl and paths aliases, with relative extends
    (a child's paths replace its parent's) and, for a solution-style root with no compilerOptions, its references.
    A non-relative extends (an npm package such as @tsconfig/node20) is not followed."""

    def __init__(self, root: Path):
        self.root = root
        self._dir: dict[str, tuple] = {}
        self._file: dict[str, tuple] = {}

    def _load(self, rel: str, depth: int = 0) -> tuple:
        # -> (baseUrl or None, [(prefix, suffix, wildcard, [target patterns])]), all repo-relative.
        if rel in self._file:
            return self._file[rel]
        self._file[rel] = (None, [])
        try:
            data = _jsonc((self.root / rel).read_text(errors="ignore"))
        except OSError:
            return self._file[rel]
        here = posixpath.dirname(rel)
        base, paths = None, []
        ext = data.get("extends")
        for e in ([ext] if isinstance(ext, str) else ext if isinstance(ext, list) else []):
            if depth < 5 and isinstance(e, str) and e.startswith("."):
                e = _norm(posixpath.join(here, e))
                b, p = self._load(e if e.endswith(".json") else e + ".json", depth + 1)
                base, paths = b or base, p or paths
        co = data.get("compilerOptions")
        if not isinstance(co, dict):
            co = {}
            for r in data.get("references") or []:
                rp = r.get("path") if isinstance(r, dict) else None
                if depth < 5 and isinstance(rp, str):
                    rp = _norm(posixpath.join(here, rp))
                    b, p = self._load(rp if rp.endswith(".json") else f"{rp}/tsconfig.json", depth + 1)
                    base, paths = base or b, paths + p
        if isinstance(co.get("baseUrl"), str):
            base = _norm(posixpath.join(here, co["baseUrl"]))
        if isinstance(co.get("paths"), dict):
            pbase = base if base is not None else here
            own = []
            for k, targets in co["paths"].items():
                if not isinstance(targets, list):
                    continue
                pre, star, suf = k.partition("*")
                own.append((pre, suf, bool(star), [posixpath.join(pbase or ".", t) for t in targets if isinstance(t, str)]))
            paths = own
        self._file[rel] = (base, _by_specificity(paths))
        return self._file[rel]

    def for_dir(self, d: str) -> tuple:
        if d not in self._dir:
            found = None
            for name in ("tsconfig.json", "jsconfig.json"):
                if (self.root / d / name).is_file():
                    found = self._load(_norm(f"{d}/{name}"))
                    break
            self._dir[d] = found if found is not None else (self.for_dir(posixpath.dirname(d)) if d else (None, []))
        return self._dir[d]


def service_package(root: Path, sdir: str) -> dict | None:
    """The service's own package.json: its name, and the exports map entries that are plain paths, for imports of
    the package from inside itself (`@acme/features/x` within packages/features), common in workspace monorepos."""
    try:
        data = json.loads((root / sdir / "package.json").read_text(errors="ignore"))
    except (OSError, ValueError):
        return None
    name = data.get("name") if isinstance(data, dict) else None
    if not isinstance(name, str) or not name:
        return None

    def target(v):
        if isinstance(v, str):
            return v
        if isinstance(v, dict):
            for k in ("import", "default", "require", "types", "node"):
                t = target(v.get(k))
                if t:
                    return t
        return None

    exports = []
    ex = data.get("exports")
    if isinstance(ex, str):
        ex = {".": ex}
    if isinstance(ex, dict):
        for k, v in ex.items():
            t = target(v)
            if isinstance(k, str) and k.startswith(".") and t and t.startswith("."):
                exports.append((k, t))
    main = next((data[k] for k in ("module", "main") if isinstance(data.get(k), str)), None)
    return {"name": name, "dir": "" if sdir == "." else sdir, "exports": exports, "main": main}


def resolve_self(spec: str, pkg: dict | None, files: set[str]) -> str | None:
    if not pkg or not (spec == pkg["name"] or spec.startswith(pkg["name"] + "/")):
        return None
    sub = "." + spec[len(pkg["name"]):]   # "." or "./x/y"
    d = pkg["dir"] or "."
    for k, t in pkg["exports"]:
        pre, star, suf = k.partition("*")
        if star and sub.startswith(pre) and sub.endswith(suf) and len(sub) >= len(pre) + len(suf):
            hit = ts_file(posixpath.join(d, t.replace("*", sub[len(pre):len(sub) - len(suf)])), files)
        elif not star and sub == k:
            hit = ts_file(posixpath.join(d, t), files)
        else:
            continue
        if hit:
            return hit
    rest = sub[2:]
    cands = [posixpath.join(d, rest), posixpath.join(d, "src", rest)] if rest else [posixpath.join(d, pkg["main"] or "index"), posixpath.join(d, "src/index")]
    return next((h for h in (ts_file(c, files) for c in cands) if h), None)


def resolve_ts(path: str, spec: str, files: set[str], configs: TsConfigs, pkg: dict | None = None) -> str | None:
    if spec.startswith("."):
        return ts_file(posixpath.join(posixpath.dirname(path), spec), files)
    hit = resolve_self(spec, pkg, files)
    if hit:
        return hit
    base, paths = configs.for_dir(posixpath.dirname(path))
    for pre, suf, wild, targets in paths:
        if wild and spec.startswith(pre) and spec.endswith(suf) and len(spec) >= len(pre) + len(suf):
            mid = spec[len(pre):len(spec) - len(suf)]
        elif not wild and spec == pre:
            mid = ""
        else:
            continue
        for t in targets:
            hit = ts_file(t.replace("*", mid), files)
            if hit:
                return hit
    if base is not None:
        return ts_file(posixpath.join(base or ".", spec), files)
    return None


NODE_BUILTINS = set("""assert async_hooks buffer child_process cluster console crypto dgram dns events fs http http2 https
inspector module net os path perf_hooks process punycode querystring readline repl stream string_decoder timers tls tty
url util v8 vm worker_threads zlib""".split())


def package_of(path: str, imp: dict, lang: str, configs: TsConfigs, pkg: dict | None = None) -> str | None:
    """The third-party package an import that didn't resolve inside the service names, or None
    (relative, standard library, Node built-in, or a tsconfig alias that points nowhere)."""
    import sys
    if lang == "py":
        top = imp["module"].split(".")[0]
        return None if imp["level"] or not top or top in sys.stdlib_module_names else top
    spec = imp["spec"]
    if not spec or spec.startswith((".", "/", "node:")) or "://" in spec:
        return None
    _, paths = configs.for_dir(posixpath.dirname(path))
    if any(spec.startswith(pre) and (wild or spec == pre) for pre, _s, wild, _t in paths if pre):
        return None
    parts = spec.split("/")
    name = "/".join(parts[:2]) if spec.startswith("@") and len(parts) > 1 else parts[0]
    if pkg and name == pkg["name"]:  # the service's own package, imported from inside it
        return None
    return None if name in NODE_BUILTINS or name.split("/")[0] in NODE_BUILTINS else name
