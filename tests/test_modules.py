import json

from lens.cli import main
from lens.modules import build_module, build_modules, slug
from lens.modules.layout import partition

PY = {
    "backend/pyproject.toml": '[project]\nname = "backend"\ndependencies = ["fastapi"]\n',
    "backend/main.py": "from app.api.routes import router\n",
    "backend/app/__init__.py": "",
    "backend/app/api/__init__.py": "",
    "backend/app/api/routes.py": '''
        """Docs mention from app.core.security import hash, which is not an import."""
        import os
        from fastapi import APIRouter
        from app.db.session import get_session
        from ..core import config

        def list_users():
            return get_session()
    ''',
    "backend/app/api/deps.py": "import app.db.models\nfrom api import thing  # no top-level api package: no edge\n",
    "backend/app/db/__init__.py": "",
    "backend/app/db/session.py": '''
        def make_engine():
            return 1

        def get_session():
            return make_engine()
    ''',
    "backend/app/db/models.py": '''
        from .session import get_session

        class User:
            def save(self):
                return get_session()

            def _secret(self):
                return 0
    ''',
    "backend/app/core/__init__.py": "",
    "backend/app/core/config.py": "DEBUG = True\n",
    "backend/app/core/security.py": "def hash(x):\n    return x\n",
}

TS = {
    "frontend/package.json": '{"name": "frontend", "dependencies": {"react": "^18"}}',
    "frontend/tsconfig.json": """
        {
          // comments and trailing commas, as tsconfig allows
          "compilerOptions": { "baseUrl": ".", "paths": { "@/*": ["src/*"], }, },
        }
    """,
    "frontend/src/components/Button.tsx": "export function Button() { return null; }\n",
    "frontend/src/components/Card.tsx": "export const Card = () => null;\n",
    "frontend/src/components/Modal.tsx": "export class Modal { open() { return 1; } }\n",
    "frontend/src/lib/api.ts": "import { get } from './http.js';\nexport function load() { return get(); }\n",
    "frontend/src/lib/http.ts": "export function get() { return 1; }\n",
    "frontend/src/lib/format.ts": "export const fmt = (x: number) => String(x);\n",
    "frontend/src/pages/Home.tsx": """
        import React from 'react';
        import { load } from '@/lib/api';
        import { Button } from '../components/Button';
        import { nothing } from '@/missing';
        // import { Card } from '../components/Card';
        export function Home() { return load(); }
    """,
    "frontend/src/pages/About.tsx": "export function About() { return null; }\n",
    "frontend/src/pages/index.ts": "export * from './Home';\n",
}


def edges(m):
    return {(e["from"], e["to"]): e for e in m["edges"]}


def test_python_modules_and_import_edges(repo):
    repo.write(PY).commit()
    m = build_modules(repo.root, "backend", "backend")
    mods = {x["id"]: x for x in m["modules"]}
    assert {"backend/app/api", "backend/app/db", "backend/app/core"} <= set(mods)
    assert mods["backend"]["label"] == "(root)" and mods["backend/app/db"]["label"] == "app/db"
    assert mods["backend/app/db"]["functions"] == 4 and mods["backend/app/db"]["classes"] == 1
    e = edges(m)
    assert e[("backend/app/api", "backend/app/db")]["count"] == 2  # absolute `from` and `import a.b.c`
    assert ("backend/app/api", "backend/app/core") in e             # relative `from ..core import config`
    assert ("backend", "backend/app/api") in e
    ev = e[("backend/app/api", "backend/app/db")]["evidence"]
    assert {"file": "backend/app/api/routes.py", "line": 4, "text": "from app.db.session import get_session"} in ev
    assert len(m["commit"]) < 40 and m["version"] == 1


def test_python_no_false_edges(repo):
    repo.write(PY).commit()
    m = build_modules(repo.root, "backend", "backend")
    e = edges(m)
    # The docstring's "from app.core.security import" is text, not an import; fastapi and os are packages.
    assert all(ev["file"] != "backend/app/api/routes.py" or "security" not in ev["text"] for x in e.values() for ev in x["evidence"])
    assert not any(a == b for a, b in e)
    assert not any("api import thing" in ev["text"] for x in e.values() for ev in x["evidence"])


def test_typescript_relative_esm_and_tsconfig_alias_imports(repo):
    repo.write(TS).commit()
    m = build_modules(repo.root, "frontend", "frontend")
    assert {x["id"] for x in m["modules"]} == {"frontend/src/components", "frontend/src/lib", "frontend/src/pages"}
    e = edges(m)
    assert e[("frontend/src/pages", "frontend/src/lib")]["evidence"][0]["text"] == "import { load } from '@/lib/api';"
    assert e[("frontend/src/pages", "frontend/src/components")]["count"] == 1  # the commented-out Card import is no edge
    assert set(e) == {("frontend/src/pages", "frontend/src/lib"), ("frontend/src/pages", "frontend/src/components")}


def test_service_from_the_map_and_unknown_service(repo):
    repo.write(PY | TS).commit()
    main(["map", "--repo", str(repo.root)])
    m = build_modules(repo.root, "frontend")
    assert m["dir"] == "frontend"
    try:
        build_modules(repo.root, "nope")
        raise AssertionError("expected ValueError")
    except ValueError:
        pass


def test_partition_folds_small_folders_and_caps_modules():
    files = [f"s/a/x{i}.py" for i in range(3)] + ["s/b/one.py", "s/top.py"] + [f"s/c/d/f{i}.py" for i in range(4)]
    m = partition(files, "s")
    assert m["s/a/x0.py"] == "s/a" and m["s/b/one.py"] == "s" and m["s/top.py"] == "s"
    assert m["s/c/d/f0.py"] == "s/c/d"
    many = [f"s/m{i}/f{j}.py" for i in range(40) for j in range(3)]
    assert len(set(partition(many, "s").values())) == 40  # one level only: can't go shallower than depth 1
    deep = [f"s/g{i}/h{j}/f{k}.py" for i in range(5) for j in range(10) for k in range(3)]
    assert len(set(partition(deep, "s").values())) <= 25  # all of depth 2 would give 50 modules
    # One huge folder next to small ones is opened up; a wrapper folder (src/) is looked through.
    big = [f"s/src/core/m{i}/f{j}.py" for i in range(8) for j in range(5)] + [f"s/src/util/f{j}.py" for j in range(3)]
    ids = set(partition(big, "s").values())
    assert {f"s/src/core/m{i}" for i in range(8)} <= ids and "s/src/util" in ids


def test_module_insides_calls_and_calls_out(repo):
    repo.write(PY).commit()
    m = build_module(repo.root, "backend/app/db", d="backend")
    n = {x["qual"]: x for x in m["nodes"]}
    assert n["User"]["kind"] == "class" and n["User.save"]["kind"] == "method" and n["get_session"]["kind"] == "function"
    assert n["get_session"]["group"] == "backend/app/db/session.py" and n["get_session"]["exported"]
    assert not n["User._secret"]["exported"]
    e = {(a["from"], a["to"]) for a in m["edges"]}
    assert (n["get_session"]["id"], n["make_engine"]["id"]) in e
    assert (n["User.save"]["id"], n["get_session"]["id"]) in e
    api = build_module(repo.root, "backend/app/api", d="backend")
    out = [o for o in api["outside"] if o["from"] == "backend/app/api/routes.py#list_users"]
    assert out == [{"from": "backend/app/api/routes.py#list_users", "module": "backend/app/db", "name": "get_session", "count": 1,
                    "evidence": [{"file": "backend/app/api/routes.py", "line": 8, "text": "return get_session()"}]}]
    ev = {(a["from"], a["to"]): a["evidence"] for a in m["edges"]}
    assert ev[(n["User.save"]["id"], n["get_session"]["id"])] == [{"file": "backend/app/db/models.py", "line": 5, "text": "return get_session()"}]


def test_ambiguous_names_are_not_linked(repo):
    files = {f"svc/m/f{i}.py": "def dup():\n    return 0\n" for i in range(4)}
    files["svc/m/use.py"] = "def caller():\n    return dup()\n"
    repo.write(files).commit()
    m = build_module(repo.root, "svc/m", d="svc")
    assert not m["edges"]


def test_cli_writes_level_files_under_the_git_dir(repo, capsys):
    repo.write(PY).commit()
    main(["modules", "--repo", str(repo.root), "--service", "backend", "--dir", "backend"])
    main(["module", "--repo", str(repo.root), "--path", "backend/app/db", "--dir", "backend"])
    d = repo.root / ".git" / "lens" / "modules"
    assert json.loads((d / "backend.json").read_text())["service"] == "backend"
    assert json.loads((d / "backend--app--db.module.json").read_text())["path"] == "backend/app/db"
    assert slug(".") == "_root" and slug("a/b") == "a--b"
    assert not (repo.root / "lens").exists()


def test_write_trims_to_the_size_limit(tmp_path, monkeypatch):
    from lens.modules import layout
    monkeypatch.setattr(layout, "MAX_JSON", 5000)
    nodes = [{"id": f"f.py#n{i}", "name": f"n{i}"} for i in range(200)]
    d = {"truncated": False, "nodes": nodes, "edges": [{"from": "f.py#n1", "to": "f.py#n150"}], "outside": [{"from": "f.py#n180"}]}
    layout.write(tmp_path / "x.json", d, ("outside", "edges", "nodes"))
    out = json.loads((tmp_path / "x.json").read_text())
    assert out["truncated"] and len((tmp_path / "x.json").read_bytes()) <= 5000
    ids = {n["id"] for n in out["nodes"]}
    assert all(e["from"] in ids and e["to"] in ids for e in out["edges"]) and all(o["from"] in ids for o in out["outside"])
