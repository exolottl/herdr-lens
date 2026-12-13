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
