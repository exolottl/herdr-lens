"""lens: builds the architecture map the Lens Herdr mod draws, and stores notes on it.

  lens map  [--repo DIR]            parse the repo, write <git-dir>/lens/arch.json, print a summary
  lens diff [--repo DIR] [--base B] the branch's change as a graph of functions: changed ones, their callers
                                    and callees, by service; writes <git-dir>/lens/diff.json (no LLM, no tokens)
  lens modules --service S [--dir D] one service's modules (folders) and the imports between them;
                                    writes <git-dir>/lens/modules/<S>.json (D when there is no map)
  lens module --path DIR            one module's classes and functions, the calls between them and out of it;
                                    writes <git-dir>/lens/modules/<slug of DIR>.module.json
  lens card --path DIR [--fast]     a module's card: API and routes, imports, env var names, CODEOWNERS, tests,
                                    90-day churn (--fast skips tests and churn); writes modules/<slug of DIR>.card.json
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
from .modules import build_card, build_module, build_modules, out_dir, slug, write
from .notes import add_note, read_notes
from .repo import lens_dir, repo_root


def arg_repo(argv: list[str]) -> Path:
    if "--repo" in argv:
        i = argv.index("--repo")
        d = argv[i + 1]
        del argv[i:i + 2]
        return repo_root(d)
    return repo_root(os.getcwd())


def arg(argv: list[str], name: str) -> str | None:
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1] if i + 1 < len(argv) else None
        del argv[i:i + 2]
        return v
    return None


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
    elif cmd in ("modules", "module", "card"):
        service, d, path = arg(rest, "--service"), arg(rest, "--dir"), arg(rest, "--path")
        try:
            if cmd == "modules":
                if service is None and d is None:
                    sys.exit("usage: lens modules --service S [--dir D]")
                m = build_modules(root, service, d)
                f = out_dir(root) / f"{slug(m['service'])}.json"
                write(f, m, ("edges", "modules"))
                print(f"lens: service {m['service']} ({m['dir']}): {len(m['modules'])} modules, {len(m['edges'])} import edges -> {f}")
            elif cmd == "card":
                fast = "--fast" in rest
                if path is None:
                    sys.exit("usage: lens card --path DIR [--fast] [--service S | --dir D]")
                c = build_card(root, path, service, d, fast)
                f = out_dir(root) / f"{slug(c['path'])}.card.json"
                write(f, c, ("api", "env", "tests"))
                ch = c["churn"]
                tail = f", {ch['commits']} commits in {ch['days']}d" if ch else ""
                print(f"lens: card {c['path']}: {len(c['api'])} API, {len(c['imports']['internal'])} modules and "
                      f"{len(c['imports']['packages'])} packages imported, {len(c['env'])} env, {len(c['owners'])} owner rules, "
                      f"{len(c['tests']) if c['tests'] is not None else '-'} tests{tail} -> {f}")
            else:
                if path is None:
                    sys.exit("usage: lens module --path DIR [--service S | --dir D]")
                m = build_module(root, path, service, d)
                f = out_dir(root) / f"{slug(m['path'])}.module.json"
                write(f, m, ("outside", "edges", "nodes"))
                print(f"lens: module {m['path']}: {len(m['nodes'])} functions and classes, {len(m['edges'])} calls, "
                      f"{len(m['outside'])} calls out{' (truncated)' if m['truncated'] else ''} -> {f}")
        except ValueError as e:
            sys.exit(f"lens: {e}")
    elif cmd == "note":
        if len(rest) < 2:
            sys.exit('usage: lens note <node-id | from->to> "<text>"')
        target, text = rest[0], " ".join(rest[1:]).strip()
        add_note(ld, target, text)
        print(f"lens: note pinned to {target}")
    elif cmd == "notes":
        print(read_notes(ld))
    else:
        sys.exit(f"lens: unknown command {cmd!r} (map, diff, modules, module, card, note, notes)")


def run() -> None:
    main(sys.argv[1:])
