<p align="center"><img src="assets/banner.svg" alt="gnocchi-stack: Judge first. Build second." width="100%"></p>

AI coding agents build whatever you ask. **gnocchi-stack asks whether to build it first.** Every feature gets a short multiple-choice interview and a verdict (BUILD, SHRINK, NOT YET or NO) grounded in your own `TASTE.md`. Only the approved ones get built, by [PSTACK](https://github.com/cursor/plugins/tree/main/pstack), as draft PRs that have to prove themselves with checks.

```
/plugin marketplace add zacharybenson/gnocchi-stack
```

<p align="center"><img src="assets/demo.svg" alt="Walkthrough: the judge says NO to user accounts, citing TASTE.md; then it judges CSV export as BUILD, and the build opens a draft PR labeled checks-passed" width="100%"></p>
<p align="center"><sub>Illustrated walkthrough (8 steps, about 48 seconds). A screen recording of a real run is coming.</sub></p>

## How it works

<p align="center"><img src="assets/flow.svg" alt="Idea or issue → /judge → BUILD, SHRINK, NOT YET or NO → you approve → /build with PSTACK → draft PR labeled checks-passed" width="100%"></p>

Gnocchi are potato dumplings: a nod to Lauren Tan's PSTACK (her handle is poteto), and the G is for Garry Tan's gstack.

> Status: early v0. Working so far: the bundled stacks, `/gnocchi-stack:setup`, `/gnocchi-stack:judge`, `/gnocchi-stack:post-verdict`, `/gnocchi-stack:build`, and `gnocchi validate` / `hash` / `post` / `prepare` / `finish` / `clean` (see [BRIEF.md](BRIEF.md)). Not yet run end to end on a real repo.

## What it bundles
- `vendor/pstack/`: an unchanged copy of [PSTACK](https://github.com/cursor/plugins/tree/main/pstack)'s Claude Code build (MIT, Lauren Tan).
- `vendor/gstack/`: three unchanged office-hours sections from [gstack](https://github.com/garrytan/gstack) (MIT, Garry Tan).
- `bin/gnocchi`: a small Python 3.9+ tool (standard library only) that does the plain-code steps.

Exact upstream commits are in `UPSTREAM.lock`. Licenses are in `LICENSES/`. The 🥟 artwork is from [Noto Emoji](https://github.com/googlefonts/noto-emoji) (Apache 2.0).

## Install (Claude Code)
```
/plugin marketplace add zacharybenson/gnocchi-stack
/plugin install gnocchi-stack@gnocchi-stack
```
Then run `/gnocchi-stack:setup` in your repo. Commands are namespaced under the plugin, for example `/gnocchi-stack:judge`.

## Run the tests
```
python3 -m unittest discover -s tests
```

## Requirements and limits
- Python 3.9+, `git`, and the GitHub CLI (`gh`), logged in.
- The plugin ships a `bin/` folder, so claude.ai and Cowork won't install it. Use the Claude Code CLI, Conductor or Cursor.
- If you also have gstack or PSTACK installed separately, you'll see similar commands under both names.

## Set up a repo to judge
Run `/gnocchi-stack:setup` in the repo. It:
1. interviews you about your product's taste and writes `TASTE.md` (about ten lines, in your words; the judge quotes it in every verdict)
2. calibrates the judge: you give 3 to 5 ideas you've already decided, the judge decides them blind, and you see where it agrees with you (aim for 4 of 5; misses usually mean a line missing from TASTE.md)
3. sets the `.gnocchi.json` setup command for checks, and adds `.gnocchi/` to `.gitignore` if you agree

Then for each feature:
1. `/gnocchi-stack:judge #<issue>`: the interview, ending in a verdict file
2. `/gnocchi-stack:post-verdict .gnocchi/verdicts/<issue>.json`: posts it as you, after you type `approve`
3. add the `approved` label on GitHub yourself
4. `/gnocchi-stack:build #<issue>`: PSTACK builds it in a worktree, and you get a draft PR, labeled `checks-passed` if every check passes now and at least one failed before

Builds run attended, in your session. Nothing merges by itself.
