"""Which files count, and searching them with git grep."""
from __future__ import annotations

import re
from pathlib import Path

from .repo import git

SKIP_PATH = re.compile(r"(^|/)(node_modules|dist|build|out|\.next|coverage|__pycache__|\.venv|vendor)/|"
                       r"(\.lock|lock\.json|\.min\.js|\.map|\.snap)$|(^|/)(test|tests|__tests__|e2e|fixtures?|mocks?)/|"
                       r"\.(test|spec)\.[jt]sx?$|_test\.(py|go)$|(^|[/_])tests?\.rs$|\.pb\.go$|(^|/)test_[^/]*\.py$|(^|/)(CHANGELOG|README)[^/]*$|\.md$")
CODE = ["*.ts", "*.tsx", "*.js", "*.mjs", "*.cjs", "*.py", "*.go", "*.rs", "*.json", "*.yml", "*.yaml", "*.toml", "*.env*", "*.cfg", "*.ini"]


def scoped(pkg_dir: str, nested: list[str] = ()) -> list[str]:
    """Pathspecs for a package's code, without the packages nested in it."""
    if pkg_dir is None:
        return []
    inner = [d for d in nested if d != pkg_dir and (pkg_dir in ("", ".") or d.startswith(pkg_dir + "/"))]
    return [f"{pkg_dir}/{g}" if pkg_dir not in ("", ".") else g for g in CODE] + [f":(exclude){d}" for d in inner]


def line_of(path: Path, needle: str) -> int:
    try:
        for i, l in enumerate(path.read_text(errors="ignore").splitlines(), 1):
            if needle in l:
                return i
    except OSError:
        pass
    return 1


def grep(root: Path, pattern: str, paths: list[str], limit: int = 3, flags: tuple[str, ...] = ()) -> list[dict]:
    """git grep (tracked and untracked, not ignored) -> [{file, line, text}]."""
    if not paths:
        return []
    out = git(root, "grep", "-n", "-I", "-P", "--untracked", *flags, "-e", pattern, "--", *paths)
    hits = []
    for raw in out.splitlines():
        m = re.match(r"^(.*?):(\d+):(.*)$", raw)
        if not m:
            continue
        f, n, text = m.groups()
        if SKIP_PATH.search(f):
            continue
        hits.append({"file": f, "line": int(n), "text": text.strip()[:200]})
        if len(hits) >= 40:
            break
    # Prefer what a developer runs: local and development config over demo, staging and production copies.
    rank = lambda h: (0 if re.search(r"local|develop(ment)?\b|dev\.", h["file"]) and not re.search(r"demo|stag|prod", h["file"])
                      else 2 if re.search(r"demo|example|sample|stag|prod", h["file"]) else 1)
    return sorted(hits, key=rank)[:limit]
