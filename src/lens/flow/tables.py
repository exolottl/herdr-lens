"""Database tables and which service reads or writes each: SQLAlchemy/SQLModel models, their queries, raw SQL."""
from __future__ import annotations

import re
from pathlib import Path

from ..files import SKIP_PATH
from ..parse.functions import CODE_EXT, parser
from ..parse.search import find_files_with_words
from ..repo import git
from .sql import cte_names, sql_tables

SQL_STORES = {"postgresql", "mysql", "clickhouse"}
SKIP = re.compile(r"(^|/)(migrations?|alembic)/")
MAX_BYTES = 300_000  # bigger code files are generated, as in parse/search.py
SESSION = re.compile(r"(^|[._])(session|sess|db)(\(\))?$", re.I)
SA_MODULES = {"sa", "sqlalchemy", "sqlmodel", "db"}
QUERY_CALLS = {"execute", "executemany", "text", "query", "raw", "exec", "fetch", "fetchrow", "fetchval", "fetch_one", "fetch_all",
               "read_sql", "prepare", "sql", "unsafe", "$queryRaw", "$executeRaw", "$queryRawUnsafe", "$executeRawUnsafe"}


def _text(node) -> str:
    return node.text.decode(errors="ignore")


def _walk(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def _args(call) -> list:
    a = call.child_by_field_name("arguments")
    return [c for c in a.named_children if c.type != "comment"] if a is not None and a.type in ("argument_list", "arguments") else []


def _callee(call) -> tuple[str, str]:
    """(receiver text, name) of a call: session.add(x) -> ("session", "add")."""
    f = call.child_by_field_name("function")
    if f is None:
        return "", ""
    if f.type in ("attribute", "member_expression"):
        name = f.child_by_field_name("attribute" if f.type == "attribute" else "property")
        return _text(f.child_by_field_name("object")), _text(name)
    return "", _text(f)


class Source:
    """One parsed file, and the evidence for a line of it."""

    def __init__(self, root: Path, rel: str):
        src = (root / rel).read_bytes()
        self.rel, self.lang = rel, CODE_EXT[Path(rel).suffix]
        self.lines = src.decode(errors="ignore").splitlines()
        self.tree = parser(self.lang).parse(src).root_node

    def evidence(self, node) -> dict:
        n = node.start_point[0]
        if node.type in ("string", "template_string"):  # a multi-line query: the line its text starts on
            n += len(re.match(r"\w*[\"'`]*\s*", _text(node)).group().split("\n")) - 1
        return {"file": self.rel, "line": n + 1, "text": self.lines[n].strip()[:200] if n < len(self.lines) else ""}


def _string(node) -> str:
    parts = [c for c in node.children if c.type == "string"] if node.type == "concatenated_string" else [node]
    return "".join(re.sub(r"^[A-Za-z]*(\"\"\"|'''|[\"'`])(.*)\1$", r"\2", _text(p), flags=re.S) for p in parts).replace('\\"', '"').replace("\\n", "\n")


def find_models(src: Source) -> list[dict]:
    """Classes mapped to a table: `__tablename__ = "x"`, or SQLModel's `table=True` (named after the class)."""
    out = []
    for c in _walk(src.tree):
        if c.type != "class_definition":
            continue
        cls, table = _text(c.child_by_field_name("name")), None
        bases = c.child_by_field_name("superclasses")
        if bases is not None and any(re.fullmatch(r"table\s*=\s*True", _text(b)) for b in bases.named_children):
            table = cls.lower()
        for st in c.child_by_field_name("body").named_children:
            a = st.named_children[0] if st.type == "expression_statement" and st.named_children else None
            if a is not None and a.type == "assignment" and _text(a.child_by_field_name("left")) == "__tablename__":
                right = a.child_by_field_name("right")
                table = _string(right) if right is not None and right.type == "string" else None
        if table:
            out.append({"cls": cls, "table": table, "evidence": src.evidence(c)})
    return out


class ModelNames:
    """Which model a name in one Python file means. A name counts only when the file defines or imports the model."""

    def __init__(self, src: Source, models: dict[str, list[dict]], service_of):
        self.src, self.models, self.service_of = src, models, service_of
        self.imported: dict[str, tuple[str, str]] = {}  # local name -> (module's last part, original name)
        self.stars: list[str] = []
        for n in _walk(src.tree):
            if n.type != "import_from_statement":
                continue
            mod_node = n.child_by_field_name("module_name")
            mod = _text(mod_node).split(".")[-1] or Path(src.rel).parent.name
            for c in n.named_children:
                if c == mod_node:
                    continue
                if c.type == "wildcard_import":
                    self.stars.append(mod)
                elif c.type == "aliased_import":
                    self.imported[_text(c.child_by_field_name("alias"))] = (mod, _text(c.child_by_field_name("name")))
                elif c.type == "dotted_name":
                    self.imported[_text(c)] = (mod, _text(c))

    def _pick(self, cls: str, modules: list[str]) -> str | None:
        cands = [m for m in self.models.get(cls, []) if set(modules) & set(Path(m["evidence"]["file"]).with_suffix("").parts)]
        if len({m["table"] for m in cands}) > 1:
            here = self.service_of(self.src.rel)
            cands = [m for m in cands if self.service_of(m["evidence"]["file"]) == here]
        tables = {m["table"] for m in cands}
        return tables.pop() if len(tables) == 1 else None

    def table(self, node) -> str | None:
        """The table of `User`, `alias` or `models.User`."""
        if node.type == "identifier":
            name = _text(node)
            own = {m["table"] for m in self.models.get(name, []) if m["evidence"]["file"] == self.src.rel}
            if own:
                return own.pop() if len(own) == 1 else None
            if name in self.imported:
                mod, orig = self.imported[name]
                return self._pick(orig, [mod])
            return self._pick(name, self.stars) if self.stars else None
        if node.type == "attribute":
            mod = _text(node.child_by_field_name("object")).split(".")[-1]
            return self._pick(_text(node.child_by_field_name("attribute")), [self.imported.get(mod, ("", mod))[1]])
        return None

    def refs(self, node) -> list[str]:
        """Tables named anywhere in an expression, columns included: `User.id` -> user."""
        return [t for n in _walk(node) if (t := self.table(n))]


def orm_usage(src: Source, names: ModelNames) -> list[tuple[str, str, dict]]:
    """(table, op, evidence) for each query on a model and each instance handed to a session."""
    out: list[tuple[str, str, dict]] = []

    def queried(expr) -> list[str]:
        found = []
        for n in _walk(expr):
            if n.type != "call":
                continue
            recv, fn = _callee(n)
            args = _args(n)
            if fn == "select" or (fn in ("query", "get", "get_one") and SESSION.search(recv)):
                found += [t for a in (args[:1] if fn != "query" and fn != "select" else args) if (t := names.table(a))]
        return found

    def instance(expr, env: dict) -> str | None:
        """The table of the row an expression evaluates to, when the code says so."""
        if expr.type == "identifier":
            return env.get(_text(expr))
        if expr.type == "await":
            return instance(expr.named_children[0], env)
        if expr.type != "call":
            return None
        f = expr.child_by_field_name("function")
        made = names.table(f) or (names.table(f.child_by_field_name("object")) if f.type == "attribute" else None)
        found = set(queried(expr))
        return made or (found.pop() if len(found) == 1 else None)

    def visit(node, env: dict, bulk: bool = False) -> None:
        if node.type == "function_definition":
            env = dict(env)
            for p in node.child_by_field_name("parameters").named_children:
                ty = p.child_by_field_name("type")
                pname = p.child_by_field_name("name") or (p.named_children[0] if p.named_children else None)
                if pname is not None:
                    env.pop(_text(pname), None)
                    if ty is not None and ty.named_children and (t := names.table(ty.named_children[0])):
                        env[_text(pname)] = t
        elif node.type == "assignment":
            left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
            if right is not None and left.type == "identifier":
                visit(right, env)
                t = instance(right, env)
                env.pop(_text(left), None)
                if t:
                    env[_text(left)] = t
                return
        elif node.type == "call":
            recv, fn = _callee(node)
            args, session = _args(node), bool(SESSION.search(recv))
            reads: list[str] = []
            writes: list[str] = []
            if fn == "select" or fn in ("select_from", "join", "outerjoin") and recv:
                reads = [t for a in args for t in names.refs(a)]
            elif fn == "query" and session:
                (writes if bulk else reads).extend(t for a in args for t in names.refs(a))
            elif fn in ("get", "get_one") and session and args:
                reads = [t] if (t := names.table(args[0])) else []
            elif fn in ("insert", "update", "delete") and args and (not recv or recv in SA_MODULES) and (t := names.table(args[0])):
                writes = [t]
            elif fn in ("add", "add_all", "merge", "delete") and session and args:
                rows = args[0].named_children if args[0].type in ("list", "tuple") else [args[0]]
                writes = [t for r in rows if (t := instance(r, env))]
            ev = src.evidence(node)
            out.extend([(t, "read", ev) for t in reads] + [(t, "write", ev) for t in writes])
            # session.query(User).filter(...).delete() writes: the query it hangs off is not a read.
            f = node.child_by_field_name("function")
            visit(f, env, bulk or (fn in ("update", "delete") and not session))
            for a in args:
                visit(a, env)
            return
        for c in node.children:
            visit(c, env, bulk and node.type == "attribute")

    visit(src.tree, {})
    return out


def sql_usage(src: Source) -> list[tuple[str, str, dict]]:
    """(table, op, evidence) for each SQL string."""
    out, ctes = [], cte_names("\n".join(src.lines).replace("\\n", "\n"))
    for n in _walk(src.tree):
        if n.type not in ("string", "template_string", "concatenated_string") or n.parent.type in ("concatenated_string", "expression_statement"):
            continue  # a part of a longer string, or a docstring
        up, executed = n.parent, False
        for _ in range(3):
            if up is None or up.type in ("call", "call_expression"):
                break
            up = up.parent
        if up is not None and up.type in ("call", "call_expression"):
            executed = _callee(up)[1] in QUERY_CALLS
        out += [(t, op, src.evidence(n)) for t, op in sql_tables(_string(n), executed, ctes)]
    return out


def _service_of(pkgs: list[dict]):
    dirs = sorted(((p["dir"], p["id"]) for p in pkgs), key=lambda x: -len(x[0]))

    def service(path: str) -> str:
        for d, sid in dirs:
            if d == "." or path.startswith(d + "/"):
                return sid
        return path.split("/")[0]
    return service


def read_tables(root: Path, pkgs: list[dict], edges: list[dict]) -> list[dict]:
    """Every table found, the models that define it, and where each service reads or writes it."""
    service_of = _service_of(pkgs)

    def usable(files: list[str]) -> list[str]:
        out = []
        for f in files:
            p = root / f
            if Path(f).suffix in CODE_EXT and not SKIP_PATH.search(f) and not SKIP.search(f) and p.is_file() and p.stat().st_size <= MAX_BYTES:
                out.append(f)
        return out

    sources: dict[str, Source] = {}

    def source(f: str) -> Source:
        if f not in sources:
            sources[f] = Source(root, f)
        return sources[f]

    tables: dict[str, dict] = {}

    def table(name: str) -> dict:
        return tables.setdefault(name, {"name": name, "store": None, "shared": False, "models": [], "usages": []})

    models: dict[str, list[dict]] = {}
    for f in usable(git(root, "grep", "-l", "-I", "-E", "--untracked", "-e", r"__tablename__|table *= *True", "--", "*.py").splitlines()):
        for m in find_models(source(f)):
            models.setdefault(m["cls"], []).append(m)
            table(m["table"])["models"].append(m["evidence"])

    found: list[tuple[str, str, dict]] = []
    if models:
        for f in usable(find_files_with_words(root, sorted(models))):
            if f.endswith(".py"):
                found += orm_usage(source(f), ModelNames(source(f), models, service_of))
    sql = r"""\b(SELECT|INSERT INTO|UPDATE|DELETE FROM|WITH)\b|["'`]\s*(select|insert into|update|delete from|with)\s"""
    for f in usable(git(root, "grep", "-l", "-I", "-P", "--untracked", "-e", sql, "--", *(f"*{e}" for e in CODE_EXT)).splitlines()):
        found += sql_usage(source(f))

    seen = set()
    for name, op, ev in found:
        key = (name, op, ev["file"], ev["line"])
        if key not in seen:
            seen.add(key)
            table(name)["usages"].append({"service": service_of(ev["file"]), "op": op, **ev})

    stores: dict[str, set] = {}
    for e in edges:
        if e["to"] in SQL_STORES:
            stores.setdefault(e["from"], set()).add(e["to"])
    for t in tables.values():
        owners = {service_of(m["file"]) for m in t["models"]}
        on = set().union(*(stores.get(s, set()) for s in owners | {u["service"] for u in t["usages"]}))
        t["store"] = on.pop() if len(on) == 1 else None  # two candidate databases: the code doesn't say which
        t["shared"] = len({u["service"] for u in t["usages"] if u["op"] == "write"}) > 1
        # Two services that each define the table may each have their own database.
        t["confidence"] = "low" if len(owners) > 1 else "high"
        t["usages"].sort(key=lambda u: (u["service"], u["op"] != "write", u["file"], u["line"]))
    return sorted(tables.values(), key=lambda t: t["name"])
