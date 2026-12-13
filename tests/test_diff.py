from lens.diff import build_diff

BASE = {
    "svc/a.py": """
        def helper():
            return 1

        def caller():
            return helper()

        def gone():
            return 0
    """,
}

BRANCH = {
    "svc/a.py": """
        def helper():
            return 2

        def caller():
            return helper()

        def fresh():
            return helper()
    """,
}


def test_diff_classifies_functions_and_links_callers(repo):
    repo.write(BASE).commit("base")
    repo.git("checkout", "-q", "-b", "feature")
    repo.write(BRANCH).commit("change")
    d = build_diff(repo.root, "main")
    status = {n["qual"]: (n["status"], n["role"]) for n in d["nodes"]}
    assert status["helper"] == ("modified", "changed")
    assert status["fresh"] == ("added", "changed")
    assert status["gone"] == ("deleted", "changed")
    assert "caller" in status and status["caller"][1] == "caller"
    ids = {n["qual"]: n["id"] for n in d["nodes"]}
    edges = {(e["from"], e["to"]) for e in d["edges"]}
    assert (ids["caller"], ids["helper"]) in edges
    assert d["base"] == "main" and d["branch"] == "feature"


def test_diff_includes_uncommitted_and_untracked_changes(repo):
    repo.write(BASE).commit("base")
    repo.write({"svc/new.py": "def brand_new():\n    return 1\n"})
    d = build_diff(repo.root, "main")
    assert any(n["qual"] == "brand_new" and n["status"] == "added" for n in d["nodes"])
    assert any(f["path"] == "svc/new.py" and f["status"] == "A" for f in d["files"])
