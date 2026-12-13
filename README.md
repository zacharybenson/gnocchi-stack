# gnocchi-stack

Judge every feature before you build it, then build the approved ones with PSTACK.

Gnocchi are potato dumplings: a nod to Lauren Tan's PSTACK (her handle is poteto), and the G is for Garry Tan's gstack.

> Status: early v0. Working so far: the bundled stacks, `/gnocchi-stack:judge`, `/gnocchi-stack:post-verdict`, and `gnocchi validate` / `hash` / `post` (see [BRIEF.md](BRIEF.md)). Next: `build`, after the judge passes its 5-idea test.

## What it bundles
- `vendor/pstack/`: an unchanged copy of [PSTACK](https://github.com/cursor/plugins/tree/main/pstack)'s Claude Code build (MIT, Lauren Tan).
- `vendor/gstack/`: three unchanged office-hours sections from [gstack](https://github.com/garrytan/gstack) (MIT, Garry Tan).
- `bin/gnocchi`: a small Python 3.9+ tool (standard library only) that does the plain-code steps.

Exact upstream commits are in `UPSTREAM.lock`. Licenses are in `LICENSES/`.

## Install (Claude Code)
```
/plugin marketplace add <path-or-github-url-of-this-repo>
/plugin install gnocchi-stack@gnocchi-stack
```
Commands are namespaced under the plugin, for example `/gnocchi-stack:poteto-mode`.

## Run the tests
```
python3 -m unittest discover -s tests
```

## Requirements and limits
- Python 3.9+, `git`, and the GitHub CLI (`gh`), logged in.
- The plugin ships a `bin/` folder, so claude.ai and Cowork won't install it. Use the Claude Code CLI, Conductor or Cursor.
- If you also have gstack or PSTACK installed separately, you'll see similar commands under both names.

## Set up a repo to judge
1. Copy [`templates/TASTE.md`](templates/TASTE.md) to your repo root and fill it in (about ten lines, your words).
2. If your checks need dependencies installed first, copy [`templates/gnocchi.json`](templates/gnocchi.json) to `.gnocchi.json` and set `setup` (or leave it out).
3. Add `.gnocchi/` to `.gitignore`. Verdict files live there until you post them.
4. Run `/gnocchi-stack:judge #<issue>`, then `/gnocchi-stack:post-verdict .gnocchi/verdicts/<issue>.json`.
