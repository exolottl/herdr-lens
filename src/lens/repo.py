"""Git access: run git, find the repo root and Lens's per-worktree output folder."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path


def git(root: Path, *args: str) -> str:
    t0 = time.time()
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if os.environ.get("LENS_DEBUG") and time.time() - t0 > 0.5:
        print(f"lens: slow git ({time.time() - t0:.1f}s): {' '.join(args)[:160]}", file=sys.stderr)
    return r.stdout if r.returncode == 0 else ""


def repo_root(start: str) -> Path:
    top = git(Path(start), "rev-parse", "--show-toplevel").strip()
    if not top:
        sys.exit(f"lens: not a git repository: {start}")
    return Path(top)


def lens_dir(root: Path) -> Path:
    # The worktree's own git dir: each worktree (each branch checked out) keeps its own map and diff.
    d = Path(git(root, "rev-parse", "--absolute-git-dir").strip()) / "lens"
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_base(root: Path, base: str | None) -> str:
    cands = [base] if base else [git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").strip(), "origin/main", "main", "origin/master", "master"]
    for c in filter(None, cands):
        if git(root, "rev-parse", "--verify", "--quiet", f"{c}^{{commit}}").strip():
            return c
    return "HEAD"
