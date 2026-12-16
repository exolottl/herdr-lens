# Lens

A herdr app mod for understanding a codebase as architecture instead of files.

![Lens demo: the map, then a branch's changes as a function graph](docs/demo.gif)

[Watch as MP4](docs/demo.mp4)

## Why

Code review is where agent-written code piles up. In a [2026 LeadDev survey sponsored by CodeRabbit](https://www.coderabbit.ai/newsroom/coderabbit-survey-ai-code-faster-than-humans-can-validate) (n=377), 45% of engineers named review their biggest delivery bottleneck and 67% said PRs got bigger. 7 in 10 said they don't fully understand the AI-generated code they approve, and only 18% said reviewers have context on what a change could break. [LinearB's 2026 benchmarks](https://linearb.io/resources/ai-code-review-bottleneck) found agentic PRs wait 5.3x longer for review (17.6 h vs 3.4 h at P75).

- **Map** gives you that context: what the system is made of and how the parts connect.
- **Changes** shows what a branch could break: every changed function with its callers and callees.
- Both come from parsing the code, so they cost zero tokens.

- **Map**: services, libraries, databases, caches, queues and external APIs in the repo, with the
  HTTP, SDK and import edges between them. Built by parsing the repo (workspaces, pyproject
  packages, compose files, dev config, ports), not by an LLM.
- **Changes**: your branch's diff as a graph of functions: the functions you added, changed or
  deleted, their callers and callees, grouped by service. Click a function to see its code.
  Parsed with tree-sitter and ripgrep, so it costs no tokens.
- **Drill down**: double-click a service on the Map to see its modules (folders) and the imports
  between them; double-click a module to see its classes and functions and the calls between them.
  Breadcrumbs (or `Esc`) go back up. Each level is parsed on demand and rebuilt when HEAD moves.
- **Card**: select a module (or open one) and the panel shows its card: API and routes, the modules
  and packages it imports, env var names read in code, CODEOWNERS rules, the tests that import it and 90
  days of churn. The quick part shows at once; tests and churn fill in after, without blocking the graph.
- **Focus**: press `f` (or **Focus** in the panel) on any box, at any level, to keep only it and its
  neighbours; everything else folds into one `rest` box whose arrows count the links they stand for.
  `1` / `2` / `3` set how many hops stay. `Esc` leaves. Lens remembers the focus per repo.
- **Ask**: send a question about a box or edge to one of your agents; it pins the answer on the map
  with `lens note`. Click the box (or run `lens.ask`) to type, `⌘Enter` or **Send** to send; pick the
  agent from the **To** line under it. Drag the panel's left edge to widen it (double-click resets).

Zoom with pinch, cmd-scroll or `+` / `-` / `0`. Step through functions (Changes) or boxes (Map, any level) with `j` / `k`; `Esc` leaves focus, then clears the selection, then goes up a level.

The same actions are mod commands, for keys.json or scripts: `lens.map`, `lens.changes`, `lens.next`, `lens.prev`, `lens.zoom-in`, `lens.zoom-out`, `lens.fit`, `lens.clear`, `lens.drill` (open the selected service or module), `lens.up`, `lens.focus` (focus the selection, or leave focus), `lens.hops` (cycle 1–3 hops), `lens.hops-1`…`lens.hops-3`, `lens.ask` (type a question) (e.g. `herdr-app do lens.next`).

![Changes: a branch's diff as a function graph, grouped by service](docs/changes.png)

![Map: services, database and external API, with changed services marked](docs/map.png)

Screenshots: a small search change on [fastapi/full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template).

## Install

Needs [uv](https://docs.astral.sh/uv/), [Graphviz](https://graphviz.org/) (`dot` at
`/opt/homebrew/bin/dot`), [ripgrep](https://github.com/BurntSushi/ripgrep) and git.

```sh
git clone https://github.com/exolottl/herdr-lens ~/.config/herdr-app/mods/lens
ln -s ~/.config/herdr-app/mods/lens/bin/lens ~/.local/bin/lens
brew install uv graphviz ripgrep
```

Bind a key in `~/.config/herdr-app/keys.json`:

```json
{ "cmd-shift-g": "mod.open:lens" }
```

The palette also has "Lens: architecture map" and "Lens: show changes as a function graph".

## The `lens` CLI

```
lens map  [--repo DIR]            parse the repo, write <git-dir>/lens/arch.json
lens diff [--repo DIR] [--base B] the branch's change as a function graph, write <git-dir>/lens/diff.json
lens modules --service S [--dir D] a service's modules (folders) and the imports between them
lens module --path DIR            a module's classes and functions, the calls between them and out of it
lens card --path DIR [--fast]     a module's API, imports, env var names, owners, tests and 90-day churn
lens note <target> <text...>      pin a note to a node id, or to an edge "from->to"
lens notes [--repo DIR]           print the notes as JSON
```

Output lives in each worktree's own git dir (`git rev-parse --absolute-git-dir`)/lens, so
worktrees don't clash and nothing is written into the repo.

Supported languages for the function graph: TypeScript/JavaScript and Python.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Coding agents: [AGENTS.md](AGENTS.md). How it works: [docs/architecture.md](docs/architecture.md). Roadmap: #26.

## License

MIT
