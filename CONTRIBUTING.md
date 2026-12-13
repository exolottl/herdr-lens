# Contributing

Thanks for helping build Lens. The roadmap is issue #26; pick an issue, comment that you're on it, and
open a PR that says `Closes #N`.

## Setup

You need [uv](https://docs.astral.sh/uv/), [Graphviz](https://graphviz.org/), git and, ideally,
[ripgrep](https://github.com/BurntSushi/ripgrep).

```sh
git clone https://github.com/exolottl/herdr-lens ~/.config/herdr-app/mods/lens
cd ~/.config/herdr-app/mods/lens
uv sync
ln -sf "$PWD/bin/lens" ~/.local/bin/lens
```

Cloning into `~/.config/herdr-app/mods/lens` lets herdr load the mod from your checkout, so edits show
up live. CLI-only work can live anywhere.

## Before you open a PR

```sh
uv run ruff check .
uv run pytest
herdr-app check ~/.config/herdr-app/mods/lens   # if you touched main.js or lib/
```

[AGENTS.md](AGENTS.md) has the layout, the rules (evidence on every edge, no LLM or network in the CLI,
read-only on the analysed repo, performance budgets) and the conventions. It's written for coding
agents, and humans should read it too. [docs/architecture.md](docs/architecture.md) explains how the
pieces fit.

Screenshots and examples in PRs and issues must come from public repos.
