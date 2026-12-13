"""Fixtures: small throwaway git repos built per test. Tests never touch a real checkout."""
from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

import pytest


class Repo:
    def __init__(self, root: Path):
        self.root = root
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(self.root), *args],
                              check=True, capture_output=True, text=True).stdout

    def write(self, files: dict[str, str]) -> Repo:
        for rel, text in files.items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(textwrap.dedent(text).lstrip("\n"))
        return self

    def commit(self, msg: str = "c") -> Repo:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)
