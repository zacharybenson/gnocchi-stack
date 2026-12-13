---
name: build
description: Build an approved brief with PSTACK. Checks the brief you posted and approved, builds it in a fresh git worktree, runs the brief's checks before and after, and opens a draft PR labeled checks-passed if it earns it. Type /gnocchi-stack:build #42
disable-model-invocation: true
---

# Build

```
gnocchi prepare N   →   you build it with PSTACK in the worktree   →   gnocchi finish N
```

The owner is here for this. Use the app's normal permission prompts.

## 1. Prepare

From the repo root: `gnocchi prepare <N>`.

- On `refused: <reason>: <message>`, tell the owner the message in plain words and stop. Don't work around it.
- If it warns that the checks already pass today, or that setup failed, tell the owner the build can't earn `checks-passed`, and ask whether to continue or re-judge.
- Read the task file it prints. It's the whole brief for the build.

## 2. Build it with PSTACK

Read `${CLAUDE_PLUGIN_ROOT}/vendor/pstack/skills/poteto-mode/SKILL.md` and follow its **Feature** playbook on the task, working in the worktree it printed. Step 8 ("Opening a PR") is `gnocchi finish` instead, so skip PSTACK's PR, shipping and babysit steps.

Commit as you go. Run the checks to see where you stand. If the brief turns out to be wrong or impossible, stop and tell the owner instead of building something else.

## 3. Finish

From the repo root: `gnocchi finish <N>`. It re-reads the approved brief from GitHub, guards the diff, runs the checks in fresh copies of the old and new code, then pushes and opens or updates a draft PR.

On `refused:`, show the problems it lists. Fix them in the worktree with a new commit, then run `finish` again.

## Report

The PR link and the result (`checks-passed`, or why not), what you built and the main choices, and anything to look at closely in review. The owner reviews and merges. Afterwards, `gnocchi clean <N>` removes the worktree.
