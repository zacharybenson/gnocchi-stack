---
name: post-verdict
description: Post a judge verdict on GitHub as you. Shows every command the brief will run, waits for you to type approve, then sets the verdict label and comments the brief. No AI writes anything; a plain script does the posting. Type /gnocchi-stack:post-verdict .gnocchi/verdicts/42.json
disable-model-invocation: true
---

# Post a verdict

The `gnocchi post` script does the posting. You run it, show the owner its preview, and pass their answer back.

1. **Files.** Use the path(s) given. `#N` means `.gnocchi/verdicts/N.json`. With no path, list `.gnocchi/verdicts/` and ask which one. Part files go in one call, in order.

2. **Preview.** From the repo root: `gnocchi post <file> [<file> ...] [--parent N]`. It posts nothing; it prints the preview and a command with an approval code. On an error, show it and stop. Fixing a brief means re-judging it.

3. **Show the whole preview exactly as printed**, in a code block. Every `setup`, `run` and `script` line in it will run on the owner's machine at build time. Ask: *"Type `approve` to post this as you, or tell me what's wrong."*

4. **Only if the reply is exactly `approve`**, run the printed command as is. "Yes" or "looks good" isn't `approve`: ask again. Never decide this for the owner. The approval code only proves nothing changed since the preview; it can't tell who said yes.

5. **Report** the issue number(s) and labels. For BUILD or SHRINK, the owner adds `approved` on GitHub by hand, then runs `/gnocchi-stack:build #N`.

If posting fails partway, run the preview again. It reuses issues already created and skips parts already posted.
