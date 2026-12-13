"""Unified diff parsing: hunks, changed line numbers, the hunk text around a function."""
from __future__ import annotations

import re


def hunks(diff_text: str) -> list[dict]:
    """Unified diff of one file -> [{old:(a,b), new:(c,d), lines:[...]}] with 1-based starts and counts."""
    out, cur = [], None
    for line in diff_text.splitlines():
        m = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if m:
            a, b, c, d = int(m[1]), int(m[2] or 1), int(m[3]), int(m[4] or 1)
            cur = {"old": (a, b), "new": (c, d), "lines": [line]}
            out.append(cur)
        elif cur is not None and line[:1] in ("+", "-", " ", "\\"):
            cur["lines"].append(line)
    return out


def changed_lines(hs: list[dict]) -> tuple[set, set]:
    """Line numbers added in the new file, and removed from the old one."""
    new, old = set(), set()
    for h in hs:
        o, n = h["old"][0], h["new"][0]
        for l in h["lines"][1:]:
            if l.startswith("+"):
                new.add(n); n += 1
            elif l.startswith("-"):
                old.add(o); o += 1
            elif l.startswith(" "):
                o += 1; n += 1
    return new, old


def code_for(hs: list[dict], span: tuple[int, int], side: str) -> list[str]:
    lo, hi = span
    keep = []
    for h in hs:
        s0, cnt = h[side]
        if s0 <= hi and s0 + max(cnt, 1) - 1 >= lo:
            keep += h["lines"]
    return keep[:400]
