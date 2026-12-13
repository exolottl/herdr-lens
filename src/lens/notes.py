"""Notes pinned to map nodes or edges (agents answer questions with `lens note`)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


def add_note(lens_dir: Path, target: str, text: str) -> None:
    f = lens_dir / "notes.json"
    notes = json.loads(f.read_text()) if f.exists() else []
    notes.append({"target": target, "text": text, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                  "by": os.environ.get("HC_TERMINAL") or os.environ.get("USER", "")})
    f.write_text(json.dumps(notes, indent=1))


def read_notes(lens_dir: Path) -> str:
    f = lens_dir / "notes.json"
    return f.read_text() if f.exists() else "[]"
