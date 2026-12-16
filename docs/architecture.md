# How Lens works

```
                    ┌──────────── lens CLI (Python, src/lens) ─────────────┐
 git repo ────────▶ │ arch/  workspaces · compose · SDK imports → arch.json │──┐
 (read-only)        │ diff/  git diff · tree-sitter · ripgrep   → diff.json │  │  <git-dir>/lens/
                    │ modules/ folders · imports · calls   → modules/*.json │  │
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
   levels down.
   - Framework comes from dependencies. Kind is `app` if it's a server or has a port, else `lib`.
   - Port comes from, in order: a script flag, then bundler config, then dev config, then the
     framework default.
2. **Infra** (`arch/compose.py`) comes from docker-compose services.
   - Image patterns in `INFRA` give the kind and label.
   - A service built from a workspace package is attributed to that package, not drawn as infra.
3. **Edges** (`arch/build.py`). Each one is backed by a `git grep` hit in that package's files:
   - `import`: a workspace dependency.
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

## Drill down: `lens modules` and `lens module`

Two levels below the map, written under `<git-dir>/lens/modules/`. Each file is compact JSON under 1 MiB
(the mod's read limit). Past that, the longest lists are cut and `truncated` is true. The mod rebuilds a level
when its `commit` differs from HEAD.

1. **Files.** `git ls-files -co --exclude-standard` under the service dir gives the files (`modules/layout.py`).
   - Only code files count. Tests, vendored and generated paths are left out (`SKIP_PATH`), and so are
     `public/`, `static/`, `third_party/`, `compiled/`, `.d.ts` files and files over 300 KB.
   - `--dir`, `--service` and `--path` must name a folder inside the repo. A `--path` outside the service is an
     error.
2. **Modules.** A module is a folder.
   - Lens starts from the top folders of the service.
   - It then keeps opening the biggest module into its subfolders, as long as that leaves at most 25 modules.
     A lone wrapper folder (`src/`) gets looked through this way, and so does one huge folder next to small
     ones. More than 25 top folders stay as they are.
   - A folder with fewer than 3 code files folds into its parent.
   - Files directly in the service dir form the module `<dir>`, labelled `(root)`.
3. **Import edges** (`modules/imports.py`). Each file is parsed once with tree-sitter, and the import statements
   are found with a tree-sitter query, so text in strings and comments never counts.
   - Python: `import`/`from`, including relative imports. Absolute imports resolve from the service dir,
     `<dir>/src` and the repo root. `from a import b` points at `a/b.py` when it exists, else at `a`.
   - TS/JS: `import`, `export … from`, `import x = require()`, `require()` and `import()`. Relative paths try
     the TS extensions and `index` files, and `./x.js` also matches `./x.ts`.
   - Aliases come from the nearest `tsconfig.json`/`jsconfig.json`: `paths` and `baseUrl`.
     - As in TypeScript, an exact key wins, then the longest prefix before the `*`.
     - A relative `extends` is followed, and a child's `paths` replace its parent's.
     - `references` are followed only from a solution-style config, one with no `compilerOptions`.
     - A non-relative `extends` (an npm package such as `@tsconfig/node20`) is not followed.
   - Self-package imports: inside a workspace package named `@acme/features`, `@acme/features/x` resolves
     against the package dir. Lens tries the plain path `exports` entries of its `package.json`, then `x`, then
     `src/x`, and for the bare name `module`, `main` or `index`.
   - An import that resolves outside the service, or not at all, is no edge. Self-edges are dropped.
4. **One module's insides** (`modules/inside.py`). Lens parses the module's files for classes, functions and
   methods.
   - Nodes are unique by id. A Python nested class is qualified (`User.Meta`). A getter and its setter share
     one node, with their calls merged.
   - Calls resolve by name inside the module, preferring the same file.
   - A name defined in more than 3 places is skipped, as in `lens diff`. So are `STOP` names.
   - Names left unresolved are searched for once in the service dir (`parse/search.py`). A definition in
     another module becomes an `outside` entry.
   - Each call edge and each `outside` entry carries `evidence`: the first call site, as `{file, line, text}`.
   - Nodes are capped at 2000. Parsing stops once the cap is passed.

File names use a slug: `.` becomes `_root`, and every `/` becomes `--`.

### `modules/<service>.json` (version 1): `lens modules --service S [--dir D]`

`S` is an `arch.json` node id. `--dir D` names the service folder when there is no map.

```jsonc
{ "version": 1, "service": "backend", "dir": "backend", "commit": "abc1234", "built": "…", "truncated": false,
  "modules": [{ "id": "backend/app/api", "label": "app/api", "dir": "backend/app/api",
                "files": 12, "functions": 80, "classes": 5, "loc": 2100 }],
  "edges": [{ "from": "backend/app/api", "to": "backend/app/db", "kind": "import", "count": 7,
              "evidence": [{ "file": "…", "line": 3, "text": "from app.db import session" }] }] }
```

`count` is the number of import statements. `evidence` holds up to 3 of them, each collapsed to one line.

### `modules/<slug of DIR>.module.json` (version 1): `lens module --path DIR [--service S | --dir D]`

The service comes from `--service`/`--dir`, else from the map node whose dir holds `DIR`, else the repo root.
When `DIR` isn't a module of the service's split, every code file under it counts.

```jsonc
{ "version": 1, "path": "backend/app/api", "service": "backend", "commit": "…", "built": "…", "truncated": false,
  "nodes": [{ "id": "path#Qual.name", "name": "name", "qual": "Qual.name", "kind": "function|method|class",
              "file": "…", "line": 10, "end": 30, "group": "file path (cluster)", "exported": true }],
  "edges": [{ "from": "id", "to": "id", "kind": "call", "evidence": [{ "file": "…", "line": 12, "text": "return get_session()" }] }],
  "outside": [{ "from": "id", "module": "backend/app/db", "name": "get_session", "count": 2,
                "evidence": [{ "file": "…", "line": 12, "text": "…" }] }] }
```

- `exported`: in Python, a public name that isn't underscored. In TS, an `export` (including
  `export default name` and `export { name }`), or a member of an exported class.
- `outside.count`: the number of call sites in that function.

### `modules/<slug of DIR>.card.json` (version 1): `lens card --path DIR [--fast] [--service S | --dir D]`

A module's card (`modules/card.py`). The module's files are the same as for `lens module`.

- **`api`**: routes first, then exported top-level functions and classes.
  - Routes come from decorators and router calls: FastAPI/Flask `@x.get("/p")`, Express `router.get('/p')`,
    NestJS `@Get('p')`, and Next.js `GET`/`POST` exports in `route.ts`. The path may sit on the next line.
  - `@x.route("/p", methods=["GET", "POST"])` is named `GET|POST /p`. Without `methods=` it is `ANY /p`.
- **`imports.internal`**: imports that resolve to another module of the service, with the number of import
  statements.
- **`imports.packages`**: imports that resolve nowhere in the service. The standard library, Node built-ins,
  relative paths, tsconfig aliases and the service's own package name are left out.
- **`env`**: env var names read in code, first place each, found with a tree-sitter query so comments and
  strings don't count.
  - Python: `os.environ[…]`, `environ[…]`, `.get`, `.setdefault` and `getenv`.
  - TS/JS: `process.env.X`, `import.meta.env.X`, `[…]` and `const { X } = process.env`.
  - Values are never read, and `.env` files are not opened.
- **`owners`**: the CODEOWNERS rules (`.github/`, the root or `docs/`) that match the module's dir or one
  of its files, in file order. GitHub applies the last match.
  - A rule with no owners is kept with `owners: []`: on GitHub it un-owns those paths.
  - `dir/*` covers only the files directly in `dir`.
- **`tests`**: test files anywhere in the repo that import a file of the module.
  - A regex look at import lines skips most files first. tree-sitter confirms every hit.
- **`churn`**: from `git log --numstat` over 90 days on the module's files.
  - A module of more than 200 files is passed as its folders: `:(glob)dir/*` for each.
- **`--fast`** leaves out the two slow parts, `tests` and `churn`, which are both `null`. The mod shows the
  fast card at once and fills those in from the full one.

```jsonc
{ "version": 1, "path": "backend/app/api", "service": "backend", "commit": "abc1234", "built": "…", "fast": false,
  "api": [{ "name": "GET /users", "kind": "function|class|route", "file": "…", "line": 12, "text": "@router.get(\"/users\")" }],
  "imports": { "internal": [{ "module": "backend/app/db", "count": 3 }], "packages": [{ "name": "fastapi", "count": 9 }] },
  "env": [{ "name": "DATABASE_URL", "file": "…", "line": 4 }],
  "owners": [{ "pattern": "/backend/", "owners": ["@x"], "file": ".github/CODEOWNERS", "line": 3 }],
  "tests": [{ "file": "tests/test_api.py" }],
  "churn": { "days": 90, "commits": 41, "add": 900, "del": 300, "authors": [{ "name": "…", "commits": 20 }] } }
```

Caps: 200 `api` entries, 100 `env` names, 100 `tests`, 50 packages, 20 owner rules and 10 authors.

## The mod

- **`main.js`** holds the view: state, commands (`lens.map`, `lens.changes`, `lens.next`, `lens.prev`,
  `lens.zoom-in`, `lens.zoom-out`, `lens.fit`, `lens.clear`, `lens.drill`, `lens.up`, `lens.focus`, `lens.hops`, `lens.hops-N`), keys and `render`.
- **`lib/map.js`** loads `arch.json`, running `lens map` when it's missing.
  - `dot -Tjson0` gives node positions and `dot -Tsvg` gives the edges, written under the app's `data/lens/`.
  - Boxes are native elements, placed absolutely so they can be clicked. `pad=0` keeps them aligned with
    the SVG.
- **`lib/changes.js`** runs `lens diff` when the repo's signature changes. The signature hashes HEAD,
  `git status --porcelain` and `git diff --numstat HEAD`. It rechecks about every 6 s while the view is
  shown.
- **`lib/drill.js`** is the drill-down below the Map. `this.levels` is a stack of opened levels: a service
  (`modules/<slug>.json`, drawn as module boxes with import counts) or a module (`modules/<slug>.module.json`,
  drawn with the Changes function renderer, `layoutFunctions` and `functionBoxes`, clustered by file).
  - A level reads its file and runs `lens modules` / `lens module` when the file is missing or its `commit`
    isn't HEAD. It checks HEAD again about every 6 s while shown.
  - Zoom is shared by every level. Each level keeps its own pan in a `ScrollHandle`, made when the level opens
    (render may not create one).
- **`lib/focus.js`** is focus mode, at any level. A focus is `{ id, hops }` on the Map (`mapFocus`) or on a level.
  - Before layout, the level's data is collapsed: nodes within `hops` (edges followed both ways) stay. The
    rest become one `__rest__` node. Edges between a kept node and the rest merge into one edge carrying
    `count` and the first evidence lines of the edges it replaces.
  - The deepest focus, with the drill path to it, is saved in localStorage under `lens.focus:<repo root>` and
    restored when Lens opens on that repo.
  - Layouts overlap (select, focus, poll), so each layout has a generation number. Only the newest one lands,
    which keeps the boxes in step with the SVG edges.
- **`lib/card.js`** shows a module's card under it in the panel (a module selected at the service level, or the
  open module's overview). It runs `lens card --fast` and shows that, then the full `lens card` (tests and
  churn) in the same background task. A card is kept per dir in `this.cards` and rebuilt when its commit isn't
  HEAD, or on Refresh.
- **`lib/ask.js`** sends a question about the selection to an agent in the space with `hc send`. The agent
  answers by running `lens note`, and the note shows on the map.
- **`lib/ui.js`** holds the shared zoom canvas (pinch, cmd-scroll, −/+/Fit), `dotLayout` (runs Graphviz,
  returns box and edge-label positions), buttons and section headings.
