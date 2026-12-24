# How Lens works

```
                    ┌──────────── lens CLI (Python, src/lens) ─────────────┐
 git repo ────────▶ │ arch/  workspaces · compose · SDK imports → arch.json │──┐
 (read-only)        │ diff/  git diff · tree-sitter · ripgrep   → diff.json │  │  <git-dir>/lens/
                    │ notes.py                                  → notes.json│  │  (per worktree)
                    └───────────────────────────────────────────────────────┘  │
                                                                               ▼
                    ┌──────────── herdr mod (JS, main.js + lib/) ──────────────┐
                    │ reads JSON · Graphviz `dot` layout · native boxes + SVG  │
                    │ edges · panels · ask an agent (hc send → lens note)      │
                    └──────────────────────────────────────────────────────────┘
```

## The map: `lens map`

1. **Packages** (`arch/packages.py`) come from pnpm/npm workspaces and `pyproject.toml` files one or two
   levels down, and from `go.mod` files at the root or one or two levels down (`arch/gomod.py`).
   Rust crates come from `Cargo.toml` in the same places, plus workspace members (`arch/cargo.py`).
   - Framework comes from dependencies. Kind is `app` if it's a server or has a port, else `lib`.
   - Port comes from, in order: a script flag, then bundler config, then dev config, then the
     framework default. A Go module's port is the literal address it listens on (`":8080"`); it counts as a
     server when it imports a web framework or starts an `http` or gRPC server.
     A Rust crate does when it depends on a web framework or tonic and starts its server, or its program binds a literal port.
2. **Infra** (`arch/compose.py`) comes from docker-compose services.
   - Image patterns in `INFRA` give the kind and label.
   - A service built from a workspace package is attributed to that package, not drawn as infra.
3. **Edges** (`arch/build.py`). Each one is backed by a `git grep` hit in that package's files:
   - `import`: a workspace dependency, or a `go.mod` requirement on another module in the repo, or
     a `Cargo.toml` path dependency (dev-dependencies don't count).
   - `infra`: a connection string, env var name, or compose host:port.
   - `http`: another app's localhost port. A UI app only counts when the URL has an `/api` path.
   - `external`: an SDK import from `EXTERNALS`.
4. Evidence hits are ranked toward local and dev config, away from demo and prod copies.

### `arch.json` (version 1)

```jsonc
{
  "version": 1, "repo": "/abs/path", "name": "repo", "branch": "main", "commit": "abc1234", "built": "…",
  "sources": ["compose.yml"],
  "nodes": [{ "id": "backend", "label": "Backend", "kind": "app|lib|store|cache|queue|storage|external",
              "sub": "FastAPI :8000", "evidence": [{ "file": "…", "line": 1, "text": "…" }],
              "dir": "backend", "services": ["backend"] }],
  "edges": [{ "from": "backend", "to": "postgresql", "label": "postgres", "kind": "import|infra|http|external",
              "evidence": [{ "file": "…", "line": 3, "text": "…" }] }]
}
```

## The change graph: `lens diff`

1. **Base.** `--base`, else `origin/HEAD`, `origin/main`, `main`, `origin/master` or `master`. Lens compares
   against the merge-base with `HEAD`, and includes uncommitted and untracked files.
2. **Changed functions.** Each changed code file is parsed with tree-sitter (`parse/functions.py`) at
   both the merge-base and the working tree. A function is:
   - **added** if it's new;
   - **deleted** if it's gone;
   - **modified** if a hunk touches its span.
3. **One hop out.**
   - One ripgrep pass finds the files that mention any changed name or callee
     (`parse/search.py`: a substring search, then a whole-word filter in Python).
   - Candidate files are parsed once each, which gives the callers and callees.
   - A callee name defined in more than 3 places is skipped as ambiguous.
4. **Services.** Each function belongs to the map package whose folder contains it
   (`diff/services.py`), else to its top-level folder.
5. **Limits.** At most 250 changed functions, 600 candidate files and 10 links per function. Past
   these, `truncated` is true and the mod says the callers and callees are partial.

### `diff.json` (version 1)

```jsonc
{
  "version": 1, "repo": "…", "name": "…", "branch": "feature", "base": "origin/main", "mergeBase": "…", "head": "…",
  "built": "…", "truncated": false, "services": ["backend", "frontend"],
  "files": [{ "path": "…", "status": "A|M|D", "add": 12, "del": 3, "service": "backend", "code": true }],
  "nodes": [{ "id": "path#Qual.name", "name": "name", "qual": "Qual.name", "file": "…", "line": 10, "end": 30,
              "service": "backend", "status": "added|modified|deleted|context",
              "role": "changed|caller|callee", "code": ["@@ … @@", "+…", "-…"] }],
  "edges": [{ "from": "caller id", "to": "callee id" }]
}
```

## The mod

- **`main.js`** holds the view: state, commands (`lens.map`, `lens.changes`, `lens.next`, `lens.prev`,
  `lens.zoom-in`, `lens.zoom-out`, `lens.fit`, `lens.clear`), keys and `render`.
- **`lib/map.js`** loads `arch.json`, running `lens map` when it's missing.
  - `dot -Tjson0` gives node positions and `dot -Tsvg` gives the edges, written under the app's `data/lens/`.
  - Boxes are native elements, placed absolutely so they can be clicked. `pad=0` keeps them aligned with
    the SVG.
- **`lib/changes.js`** runs `lens diff` when the repo's signature changes. The signature hashes HEAD,
  `git status --porcelain` and `git diff --numstat HEAD`. It rechecks about every 6 s while the view is
  shown.
- **`lib/ask.js`** sends a question about the selection to an agent in the space with `hc send`. The agent
  answers by running `lens note`, and the note shows on the map.
- **`lib/ui.js`** holds the shared zoom canvas (pinch, cmd-scroll, −/+/Fit), buttons and section headings.
