from lens.arch import build

FILES = {
    "package.json": '{"name": "root", "private": true, "workspaces": ["frontend"]}',
    "frontend/package.json": '{"name": "frontend", "dependencies": {"vite": "^5"}, "scripts": {"dev": "vite --port 5173"}}',
    "frontend/src/api.ts": 'export const API = "http://localhost:8000/api";\n',
    "backend/pyproject.toml": '[project]\nname = "backend"\ndependencies = ["fastapi"]\n',
    "backend/app/config.py": 'DATABASE_URL = "postgresql://app@localhost:5432/app"\nPORT = 8000\n',
    "backend/app/ai.py": "import anthropic\n",
    "compose.yml": """
        services:
          db:
            image: postgres:16
            ports: ["5432:5432"]
          backend:
            build: ./backend
            ports: ["8000:8000"]
    """,
}


def test_map_finds_services_infra_externals_and_edges(repo):
    repo.write(FILES).commit()
    arch = build(repo.root)
    nodes = {n["id"]: n for n in arch["nodes"]}
    assert {"frontend", "backend", "postgresql", "anthropic"} <= set(nodes)
    assert nodes["postgresql"]["kind"] == "store"
    assert nodes["backend"]["kind"] == "app"
    edges = {(e["from"], e["to"], e["kind"]) for e in arch["edges"]}
    assert ("backend", "postgresql", "infra") in edges
    assert ("frontend", "backend", "http") in edges
    assert ("backend", "anthropic", "external") in edges


def test_every_edge_carries_evidence(repo):
    repo.write(FILES).commit()
    for e in build(repo.root)["edges"]:
        assert e["evidence"], e
        assert {"file", "line", "text"} <= set(e["evidence"][0])


def test_an_sdk_named_in_a_string_is_not_an_external(repo):
    repo.write({
        "package.json": '{"name": "root", "private": true, "workspaces": ["web"]}',
        "tool/pyproject.toml": '[project]\nname = "tool"\n',
        "tool/detect.py": 'TABLE = [("anthropic", r"@anthropic-ai/sdk|^import anthropic"), ("s3", r"@aws-sdk/client-s3")]\n'
                          '# import openai\nlog = "uses @sentry/node"\n',
        "web/package.json": '{"name": "web", "dependencies": {"@sentry/node": "^8"}}',
        "web/src/ai.ts": 'import Anthropic from "@anthropic-ai/sdk";\nconst s3 = require("@aws-sdk/client-s3");\n',
    }).commit()
    arch = build(repo.root)
    edges = {(e["from"], e["to"]) for e in arch["edges"] if e["kind"] == "external"}
    assert {("web", "anthropic"), ("web", "aws-s3"), ("web", "sentry")} <= edges
    assert not any(a == "tool" for a, _ in edges)


def test_a_single_library_repo_still_has_its_package_node(repo):
    repo.write({"pyproject.toml": '[project]\nname = "tool"\n', "src/tool/cli.py": "def main():\n    return 1\n"}).commit()
    nodes = build(repo.root)["nodes"]
    assert [(n["kind"], n["dir"]) for n in nodes] == [("lib", ".")]  # the id is the repo folder's name
