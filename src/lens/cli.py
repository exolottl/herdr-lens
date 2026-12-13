"""lens: builds the architecture map the Lens Herdr mod draws, and stores notes on it.

  lens map  [--repo DIR]            parse the repo, write <git-dir>/lens/arch.json, print a summary
  lens diff [--repo DIR] [--base B] the branch's change as a graph of functions: changed ones, their callers
                                    and callees, by service; writes <git-dir>/lens/diff.json (no LLM, no tokens)
  lens note <target> <text...>      pin a note to a node id, or to an edge "from->to" (agents answer with this)
  lens notes [--repo DIR]           print the notes as JSON

The map is parsed, not guessed: every node and edge carries the file and line it came from.
Sources: pnpm/npm workspaces and pyproject packages, docker-compose files, connection strings,
hosts and ports in config and code, and SDK imports for external APIs. Read-only on the repo;
writes only under .git/lens/ (never committed).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .arch import build
from .diff import build_diff
from .notes import add_note, read_notes
from .repo import lens_dir, repo_root


def arg_repo(argv: list[str]) -> Path:
    if "--repo" in argv:
        i = argv.index("--repo")
        d = argv[i + 1]
        del argv[i:i + 2]
        return repo_root(d)
    return repo_root(os.getcwd())


def main(argv: list[str]) -> None:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return
    cmd, rest = argv[0], argv[1:]
    root = arg_repo(rest)
    ld = lens_dir(root)
    if cmd == "map":
        arch = build(root)
        (ld / "arch.json").write_text(json.dumps(arch, indent=1))
        k = {}
        for n in arch["nodes"]:
            k[n["kind"]] = k.get(n["kind"], 0) + 1
        print(f"lens: {len(arch['nodes'])} nodes ({', '.join(f'{v} {k_}' for k_, v in k.items())}), "
              f"{len(arch['edges'])} edges -> {ld / 'arch.json'}")
    elif cmd == "diff":
        base = None
        if "--base" in rest:
            i = rest.index("--base"); base = rest[i + 1]; del rest[i:i + 2]
        d = build_diff(root, base)
        (ld / "diff.json").write_text(json.dumps(d, indent=1))
        ch = [n for n in d["nodes"] if n["role"] == "changed"]
        k = {}
        for n in ch:
            k[n["status"]] = k.get(n["status"], 0) + 1
        print(f"lens: {len(d['files'])} files, {len(ch)} changed functions ({', '.join(f'{v} {s_}' for s_, v in k.items()) or 'none'}), "
              f"{len(d['nodes']) - len(ch)} callers/callees, services {', '.join(d['services']) or '-'} -> {ld / 'diff.json'}")
    elif cmd == "note":
        if len(rest) < 2:
            sys.exit('usage: lens note <node-id | from->to> "<text>"')
        target, text = rest[0], " ".join(rest[1:]).strip()
        add_note(ld, target, text)
        print(f"lens: note pinned to {target}")
    elif cmd == "notes":
        print(read_notes(ld))
    else:
        sys.exit(f"lens: unknown command {cmd!r} (map, diff, note, notes)")


def run() -> None:
    main(sys.argv[1:])
