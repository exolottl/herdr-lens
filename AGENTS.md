# AGENTS.md

Instructions for coding agents (Claude Code, Codex, Cursor, others) and humans working on Lens.
`CLAUDE.md` imports this file; keep shared rules here.

## What Lens is

Lens helps an engineer understand a codebase as architecture: services, data stores, queues, external
APIs and the edges between them (the **map**), and a branch's diff as a graph of functions with their
callers and callees (the **changes**). It has two halves:

- **`lens` CLI** (Python, `src/lens/`): parses a git repo and writes JSON. No LLM, no network.
- **The herdr mod** (JavaScript, `main.js` + `lib/`): a herdr app overlay that runs the CLI, lays the
  JSON out with Graphviz, and draws it.

The roadmap is issue #26. Every issue says what to build, how, and when it is done.

## Commands

```sh
uv sync                                  # install deps (Python 3.11+, uv required)
uv run pytest                            # tests
uv run ruff check .                      # lint (must be clean)
bin/lens map  --repo <path>              # build arch.json for a repo
bin/lens diff --repo <path> [--base B]   # build diff.json for the current branch
LENS_DEBUG=1 bin/lens diff --repo <path> # log slow git calls
herdr-app check ~/.config/herdr-app/mods/lens   # check the mod loads and renders (needs herdr)
```

Try the mod in the app: `herdr-app do mod.open --name lens`, then `herdr-app do lens.changes`,
`lens.map`, `lens.next`, `lens.zoom-in`, and `herdr-app shot /tmp/x.png` to see it.

## Layout

```
bin/lens                 thin launcher: `uv run --project <repo> lens`; ~/.local/bin/lens links here
src/lens/
  cli.py                 argument handling and summaries; no logic beyond wiring
  repo.py                git(), repo root, per-worktree output dir, base branch
  files.py               which files count (SKIP_PATH), git grep with evidence ranking
  notes.py               notes pinned to nodes/edges
  arch/                  the map: packages.py (workspaces, frameworks, ports), compose.py (infra),
                         externals.py (SDK patterns), build.py (nodes + edges)
  diff/                  the change graph: hunks.py, services.py, build.py
  parse/                 tree-sitter functions and calls (functions.py), fast multi-word search (search.py)
tests/                   pytest; each test builds a throwaway repo with the `repo` fixture
main.js                  the mod's view: state, commands, keys, render
lib/                     the view's methods by feature (map.js, changes.js, ask.js, ui.js), mixed into
                         the class; util.js for shared constants and helpers
docs/                    architecture.md (how Lens works), screenshots, demo
```

Where new roadmap work goes:

| Work | Place |
|---|---|
| IaC parsers: Terraform, Kubernetes, platform configs (#1, #3, #4) | `src/lens/infra/<source>.py`, one module per source |
| Code ↔ infra links, queues, DB tables, contracts (#2, #5, #6, #8) | `src/lens/flow/` |
| Graph query API (#28), MCP server (#29) | `src/lens/query/`, `src/lens/mcp/` |
| Agent edit events (#34) | `src/lens/events/` |
| New languages (#23) | `src/lens/parse/` (one module per language when it grows) |
| A new panel or view in the mod | `lib/<feature>.js`, mixed in from `main.js` |

## Rules that matter

**Parsing, not guessing.**
- Every node and edge carries `evidence: [{file, line, text}]`, the code that proves it.
- If you can't point at a line, don't draw it. Mark uncertain matches (`confidence`) and draw them differently.

**No LLM, no network in the CLI.**
- Parsing paths must be deterministic, offline and free.
- LLM use belongs in the mod's ask-an-agent flow, on request only.

**Read-only on the analysed repo.**
- Write only under `lens_dir(root)` (`<absolute-git-dir>/lens/`). Each worktree gets its own.
- Never write into the working tree.
- Never read `.env` values: env var *names* are fine.

**Subprocesses.** Run git through `repo.git()`. Any other subprocess gets `capture_output=True` and
`stdin=subprocess.DEVNULL`: a tool that reads stdin hangs under agents (see `parse/search.py`).

**Performance budgets.**

| Command | Repo size | Budget |
|---|---|---|
| `lens map` | ~5k files | under 15 s |
| `lens diff` | a 100-file branch | under 5 s |

Search the repo once for many names, not once per name. ripgrep is used when installed; keep the git
grep fallback working.

**JSON is an interface.**
- `arch.json` and `diff.json` are read by the mod and soon by other tools.
- Add fields freely. To rename or remove one, bump `version` and keep the mod reading the old shape.
- Document the schema in `docs/architecture.md` when you change it.

**Privacy.**
- Screenshots, fixtures, examples and issue text use public repos only, never code from an employer
  or a private repo.
- Tests build their own repos (see `tests/conftest.py`).

## Python conventions

- Python 3.11+, `from __future__ import annotations`, type hints on public functions.
- One concern per module. The first line of the module docstring says what the module produces.
- Data is plain dicts and lists that serialise straight to JSON. Don't build class hierarchies for data.
- Patterns used for detection (frameworks, infra images, SDKs) live in module-level tables like
  `INFRA` or `EXTERNALS`. Extending detection should mostly mean adding a row.
- Keep the existing compact style: ruff enforces correctness (`E,F,W,I,B,UP`), not a formatter.
  Line length is 160. Don't reformat code you aren't changing.
- Comments say *why* (a trap, a trade-off), not what the next line does.

## Mod conventions (JavaScript, herdr gpui-kit)

- Read `~/.config/herdr-app/AGENTS.md` and the `.d.ts` files next to the mod. They are the API.
- `main.js` holds state, commands, keys and `render`. Feature methods live in `lib/<feature>.js`
  as `export class XMethods { … }` and are mixed in. `this` is the view.
- Never keep a `cx` for later. Animate with `.frames`, `.loop` or `.transition`, never timers.
  Poll gently, and stop polling when `window()?.visible` is false.
- Use `theme()` colours only, so light and dark both work.
- Inside overlay windows use plain scroll lists: virtual lists render empty there.
- Every slow thing goes through `exec` in `cx.spawn`.
- Show progress text while the CLI runs, and the CLI's last stderr line on failure.
- New actions get a mod command (`lens.<name>` in `command()`) so they can be scripted and bound in
  keys.json; add a palette entry in `mod.json` when people will look for it.
- `herdr-app check` must pass, and try the change in the app before calling it done.

## Workflow

- One issue, one branch, one PR. Branch: `<type>/<issue>-<slug>`, e.g. `feat/6-db-tables`.
- Commits follow Conventional Commits: `feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `chore:`.
- The PR description says `Closes #N`, what changed, and how you verified it (commands, screenshots
  from a public repo).
- Before opening a PR, all three must be clean:
  1. `uv run ruff check .`
  2. `uv run pytest`
  3. `herdr-app check`, if the mod changed
- Add tests with the feature: a fixture repo that shows the thing being detected, and one that shows
  it isn't detected falsely.
- Read the issue's **Depends on** first. If a dependency isn't done, build the smallest piece of it
  your issue needs, or say so in the issue.
- Update `README.md` (user-facing) or `docs/architecture.md` (internals) when behaviour changes.
- Don't commit generated files (`gpui-kit.d.ts`), outputs (`.git/lens/`) or secrets.
