import pytest

from lens.modules import build_module, build_modules
from lens.modules.imports import resolve_py
from lens.modules.layout import write
from lens.parse.functions import functions


def three(folder: str, ext: str = "ts", body: str = "export const v = 1;\n") -> dict:
    """A module needs at least 3 code files to stay a module of its own."""
    return {f"{folder}/f{i}.{ext}": body for i in range(3)}


def edge_set(m):
    return {(e["from"], e["to"]) for e in m["edges"]}


def test_paths_pick_the_longest_prefix_and_work_without_baseurl(repo):
    repo.write({
        "web/package.json": '{"name": "web"}',
        "web/tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["src/*"], "@/components/ui/*": ["lib/components/ui/*"]}}}',
        **three("web/src/components/ui"), **three("web/lib/components/ui"),
        **three("web/src/pages", body="import { v } from '@/components/ui/f1';\nexport const p = v;\n"),
    }).commit()
    e = edge_set(build_modules(repo.root, "web", "web"))
    assert ("web/src/pages", "web/lib/components/ui") in e
    assert ("web/src/pages", "web/src/components/ui") not in e


def test_extends_across_dirs_child_paths_replace_parent(repo):
    repo.write({
        "tsconfig.base.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"@lib/*": ["web/src/lib/*"], "@old/*": ["web/src/old/*"]}}}',
        "web/tsconfig.json": '{"extends": "../tsconfig.base.json"}',
        "api/tsconfig.json": '{"extends": "../tsconfig.base.json", "compilerOptions": {"paths": {"@new/*": ["../web/src/lib/*"]}}}',
        **three("web/src/lib"), **three("web/src/old"),
        **three("web/src/app", body="import { v } from '@lib/f0';\nexport const a = v;\n"),
    }).commit()
    assert ("web/src/app", "web/src/lib") in edge_set(build_modules(repo.root, "web", "web"))
    from lens.modules.imports import TsConfigs
    _, paths = TsConfigs(repo.root).for_dir("api")
    assert [p[0] for p in paths] == ["@new/"]  # the parent's @lib/ and @old/ are replaced, as in TypeScript


def test_solution_style_references_and_jsconfig(repo):
    repo.write({
        "web/tsconfig.json": '{"files": [], "references": [{"path": "./tsconfig.app.json"}]}',
        "web/tsconfig.app.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"~/*": ["src/*"]}}}',
        **three("web/src/lib"), **three("web/src/app", body="import { v } from '~/lib/f0';\nexport const a = v;\n"),
        "js/jsconfig.json": '{"compilerOptions": {"baseUrl": "src"}}',
        **three("js/src/util", "js"), **three("js/src/main", "js", "const u = require('util/f0');\nmodule.exports = u;\n"),
    }).commit()
    assert ("web/src/app", "web/src/lib") in edge_set(build_modules(repo.root, "web", "web"))
    assert ("js/src/main", "js/src/util") in edge_set(build_modules(repo.root, "js", "js"))


def test_references_are_not_followed_from_a_normal_project(repo):
    repo.write({
        "web/tsconfig.json": '{"compilerOptions": {"strict": true}, "references": [{"path": "./other.json"}]}',
        "web/other.json": '{"compilerOptions": {"paths": {"~/*": ["src/*"]}}}',
        **three("web/src/lib"), **three("web/src/app", body="import { v } from '~/lib/f0';\nexport const a = v;\n"),
    }).commit()
    assert edge_set(build_modules(repo.root, "web", "web")) == set()


def test_require_dynamic_import_reexport_and_import_equals(repo):
    repo.write({
        **three("svc/src/a"), **three("svc/src/b"), **three("svc/src/c"), **three("svc/src/d"),
        "svc/src/main/m0.ts": "const x = require('../a/f0');\n",
        "svc/src/main/m1.ts": "export async function f() { return import('../b/f0'); }\n",
        "svc/src/main/m2.ts": "export * from '../c/f0';\nimport y = require('../d/f0');\n",
    }).commit()
    e = edge_set(build_modules(repo.root, "svc", "svc"))
    assert {("svc/src/main", f"svc/src/{x}") for x in "abcd"} <= e


def test_baseurl_bare_import_is_an_edge_only_when_the_file_exists(repo):
    repo.write({
        "web/tsconfig.json": '{"compilerOptions": {"baseUrl": "."}}',
        **three("web/react", body="export const hook = 1;\n"),  # a react/ folder with no index file
        **three("web/app", body="import React from 'react';\nexport const a = React;\n"),
    }).commit()
    assert edge_set(build_modules(repo.root, "web", "web")) == set()


def test_self_package_imports_resolve_inside_the_service(repo):
    repo.write({
        "packages/features/package.json": '{"name": "@acme/features", "exports": {"./flags": "./src/flags/f0.ts"}}',
        **three("packages/features/bookings"), **three("packages/features/src/flags"), **three("packages/features/ee"),
        "packages/features/web/w0.ts": "import { v } from '@acme/features/bookings/f1';\nimport { f } from '@acme/features/flags';\n",
        "packages/features/web/w1.ts": "import { e } from '@acme/features/ee/f0';\nimport x from '@acme/other';\n",
        "packages/features/web/w2.ts": "export const w = 1;\n",
    }).commit()
    m = build_modules(repo.root, "features", "packages/features")
    e = edge_set(m)
    w = "packages/features/web"
    assert {(w, "packages/features/bookings"), (w, "packages/features/src/flags"), (w, "packages/features/ee")} <= e
    from lens.modules import build_card
    c = build_card(repo.root, w, d="packages/features", fast=True)
    assert [p["name"] for p in c["imports"]["packages"]] == ["@acme/other"]  # its own package isn't third-party


def test_root_level_relative_python_import():
    assert resolve_py("main.py", {"level": 1, "module": "", "names": ["helpers"]}, {"helpers.py"}, [""]) == ["helpers.py"]
    assert resolve_py("main.py", {"level": 1, "module": "lib", "names": ["x"]}, {"lib/x.py"}, [""]) == ["lib/x.py"]


def test_python_node_ids_are_unique(repo):
    repo.write({"m/a.py": """
        class User:
            @property
            def name(self):
                return self._n

            @name.setter
            def name(self, v):
                self._n = clean(v)

            class Meta:
                ordering = ["id"]

        class Order:
            class Meta:
                ordering = ["id"]

        def clean(v):
            return v
    """}).commit()
    m = build_module(repo.root, "m", d="m")
    ids = [n["id"] for n in m["nodes"]]
    assert len(ids) == len(set(ids))
    assert {"m/a.py#User.Meta", "m/a.py#Order.Meta", "m/a.py#User.name"} <= set(ids)
    assert ("m/a.py#User.name", "m/a.py#clean") in edge_set(m)  # the setter's call is kept on the merged node


def test_ts_export_default_is_exported():
    f = {x["name"]: x for x in functions(b"function foo() {}\nfunction bar() {}\nexport default foo;\n", "ts")}
    assert f["foo"]["exported"] and not f["bar"]["exported"]


def test_paths_outside_the_repo_or_service_are_refused(repo):
    repo.write({"svc/a.py": "x = 1\n", "other/b.py": "y = 1\n"}).commit()
    for bad in ("../x", "/etc", "svc/../.."):
        with pytest.raises(ValueError):
            build_modules(repo.root, "s", bad)
    with pytest.raises(ValueError):
        build_modules(repo.root, "../..")
    with pytest.raises(ValueError):
        build_module(repo.root, "other", d="svc")


def test_write_stops_when_nothing_is_left_to_cut(tmp_path, monkeypatch):
    from lens.modules import layout
    monkeypatch.setattr(layout, "MAX_JSON", 50)
    with pytest.raises(ValueError):
        write(tmp_path / "x.json", {"truncated": False, "service": "s" * 100, "modules": [], "edges": []}, ("edges", "modules"))
