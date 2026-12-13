"""Which service a file belongs to, from the map's package folders."""
from __future__ import annotations

import json
from pathlib import Path

from ..repo import lens_dir


def services_of(root: Path) -> list[tuple[str, str]]:
    """(dir, service id) from the map when built, else top-level folders."""
    f = lens_dir(root) / "arch.json"
    if f.exists():
        try:
            return sorted(((n["dir"], n["id"]) for n in json.loads(f.read_text())["nodes"] if n.get("dir") not in (None, "", ".")),
                          key=lambda x: -len(x[0]))
        except (ValueError, KeyError):
            pass
    return []


def service_for(path: str, svcs: list[tuple[str, str]]) -> str:
    for d, sid in svcs:
        if path == d or path.startswith(d + "/"):
            return sid
    return path.split("/")[0] if "/" in path else "(root)"
