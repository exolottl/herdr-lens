@AGENTS.md

## Claude Code specifics

- Before starting an issue, read it with `gh issue view <n>`, then read its **Depends on** issues.
- Check your work with `uv run pytest`, `uv run ruff check .` and, when `main.js` or `lib/` changed,
  `herdr-app check ~/.config/herdr-app/mods/lens`. A passing check isn't enough for UI: open the mod and
  take a `herdr-app shot`.
- Run long commands (`lens map` on a big repo) in the background. `lens` never needs stdin.
