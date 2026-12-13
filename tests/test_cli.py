import json

from lens.cli import main


def test_note_roundtrip(repo, capsys):
    repo.write({"x.py": "x = 1\n"}).commit()
    main(["note", "--repo", str(repo.root), "backend", "talks", "to", "postgres"])
    main(["notes", "--repo", str(repo.root)])
    out = capsys.readouterr().out
    notes = json.loads(out[out.index("["):])
    assert notes[-1]["target"] == "backend" and notes[-1]["text"] == "talks to postgres"


def test_outputs_go_to_the_worktree_git_dir_not_the_repo(repo):
    repo.write({"x.py": "def f():\n    return 1\n"}).commit()
    main(["map", "--repo", str(repo.root)])
    assert (repo.root / ".git" / "lens" / "arch.json").exists()
    assert not (repo.root / "lens").exists()
