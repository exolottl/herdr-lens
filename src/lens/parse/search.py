"""Find files that mention any of a set of identifiers, fast."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from ..repo import git
from .functions import CODE_EXT


def find_files_with_words(root: Path, words: list[str], under: str = ".") -> list[str]:
    """Files (code only, gitignore respected) containing any of the words, under a repo-relative folder.
    ripgrep when installed: one pass, fast."""
    import shutil
    import tempfile
    globs = [f"*{e}" for e in CODE_EXT]
    rg = shutil.which("rg") or ("/opt/homebrew/bin/rg" if Path("/opt/homebrew/bin/rg").exists() else None)
    if rg:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("\n".join(words))
        try:
            # Substring search (-F alone is a single fast pass; -w with many words is pathologically slow),
            # then keep files where a word appears whole. Huge generated files (seed data) are skipped.
            args = [rg, "-l", "-F", "--no-messages", "--max-filesize", "300K", "-f", f.name, under or "."]
            for g in globs:
                args += ["-g", g]
            r = subprocess.run(args, cwd=root, capture_output=True, text=True, stdin=subprocess.DEVNULL)
            want, out = set(words), []
            for rel in sorted(p.removeprefix("./") for p in r.stdout.splitlines()):
                try:
                    if want & set(re.findall(r"[A-Za-z_$][\w$]*", (root / rel).read_text(errors="ignore"))):
                        out.append(rel)
                except OSError:
                    pass
            return out
        finally:
            os.unlink(f.name)
    args = []
    for w in words:
        args += ["-e", w]
    scope = [g if under in (".", "") else f"{under}/{g}" for g in globs]
    return git(root, "grep", "-l", "-I", "-w", "-F", "--untracked", *args, "--", *scope).splitlines()
