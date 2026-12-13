---
name: post-verdict
description: Post a judge verdict on GitHub as you. Shows every command the brief will run, waits for you to type approve, then sets the verdict label and comments the brief. No AI writes anything; a plain script does the posting. Type /gnocchi-stack:post-verdict .gnocchi/verdicts/42.json
disable-model-invocation: true
---

# Post a verdict

You are only the messenger here. The plain `gnocchi post` script does all the posting; your job is to run it, show the owner its preview **unchanged**, and pass their answer back. Never write the comment, labels or issue yourself.

## Steps

1. **Find the file(s).** Use the path(s) the owner gave. If they gave `#N`, use `.gnocchi/verdicts/N.json`. If they gave nothing, list `.gnocchi/verdicts/` and ask which one. Part files (`<name>-part1.json`, `-part2.json`, …) are posted together, in order, in one call.

2. **Preview.** Run from the repository root:
   ```
   gnocchi post <file> [<file> ...] [--parent N]
   ```
   Use `--parent N` when the parts came from issue `#N`. The script posts nothing yet: it validates the brief, prints the preview, and exits with code 2 and an approval code. If it exits with 1, show the error and stop. Don't edit or re-stamp the file to get past a refusal; send the owner back to `/gnocchi-stack:judge`.

3. **Show the whole preview to the owner, exactly as printed**, in a code block. Don't summarize or shorten it. Every `setup`, `run` and `script` line in it is a command that will run on their machine at build time. Then ask, in plain text: *"Type `approve` to post this as you, or tell me what's wrong."*

4. **Only if the owner's reply is exactly `approve`**, run the command the preview printed, with its `--approve <code>`. Anything else, including "yes" or "looks good", means: don't post, and ask them to type `approve` if they meant it. Never type `approve` on their behalf, and never reuse a code from an earlier preview. If the code doesn't match, something changed after the preview: preview again from step 2.

5. **Report** what the script printed (the issue number(s) and labels). For BUILD or SHRINK, the next step is the owner's: add the `approved` label on GitHub by hand, then run `/gnocchi-stack:build #N`.

## Notes
- For a typed idea, the script creates the issue first and writes its number back into the verdict file (re-stamping it), so a re-run won't create a second issue.
- Each issue ends up with exactly one of `awaiting-approval`, `not-yet` or `declined`. The script creates these labels if the repo doesn't have them. Posting a new verdict also removes `approved`, so the owner approves each brief, not the issue.
- The comment records the setup command shown in the preview. If the setup command on the main branch changes before the build, the build refuses until the verdict is posted again.
- If posting fails partway, run the same preview again: part files that already got an issue reuse it.
- If the preview's command includes `--repo` or `--parent`, keep them exactly; the approval code covers them.
- Posting uses the owner's own `gh` login. If `gh` isn't logged in, tell them to run `! gh auth login`.
