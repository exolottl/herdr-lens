# Lens

A herdr app mod for understanding a codebase as architecture instead of files.

![Lens demo: the map, then a branch's changes as a function graph](docs/demo.gif)

[Watch as MP4](docs/demo.mp4)

- **Map**: services, libraries, databases, caches, queues and external APIs in the repo, with the
  HTTP, SDK and import edges between them. Built by parsing the repo (workspaces, pyproject
  packages, compose files, dev config, ports), not by an LLM.
- **Changes**: your branch's diff as a graph of functions: the functions you added, changed or
  deleted, their callers and callees, grouped by service. Click a function to see its code.
  Parsed with tree-sitter and ripgrep, so it costs no tokens.
- **Ask**: send a question about a box or edge to one of your agents; it pins the answer on the map
  with `lens note`.

Zoom with pinch, cmd-scroll or `+` / `-` / `0`. Step through functions (Changes) or boxes (Map) with `j` / `k`; `Esc` clears the selection.

The same actions are mod commands, for keys.json or scripts: `lens.map`, `lens.changes`, `lens.next`, `lens.prev`, `lens.zoom-in`, `lens.zoom-out`, `lens.fit`, `lens.clear` (e.g. `herdr-app do lens.next`).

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
