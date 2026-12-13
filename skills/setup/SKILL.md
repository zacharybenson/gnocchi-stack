---
name: setup
description: Set up a repository for gnocchi-stack. Interviews you about your product's taste and writes TASTE.md, then checks the judge against a few ideas you've already decided, so you see where it agrees with you before you trust it. Also sets the setup command and the .gitignore entry. Type /gnocchi-stack:setup
disable-model-invocation: true
---

# Setup

Set up this repository for gnocchi-stack in three parts: **taste**, **calibration** and **housekeeping**. Ask the way `${CLAUDE_PLUGIN_ROOT}/QUESTIONS.md` says (read it first). The opening map: TASTE.md, a calibration score and `.gnocchi.json`; about 12 questions; about 10 minutes. After each taste answer, show the TASTE.md draft so far.

It's safe to re-run. If `TASTE.md` exists, show it and ask whether to keep it, refine it, or start over. If calibration has run before (`.gnocchi/calibration.md`), offer to run it again.

## Part 1: Taste (writes TASTE.md)

The judge quotes TASTE.md in every verdict, so it has to be in the owner's words.

1. Read the README and the top-level layout to get a rough picture. Tell the owner your one-sentence guess at what the product is, and ask them to correct it.
2. Ask these in order, as multiple-choice questions written from what you saw in the repo, skipping any already answered. Push for concrete answers: "for developers" is too vague, "for me, tracking my running" is good. Each one decides one line of TASTE.md:
   1. **Decides: "This is".** What is this, and who is it for?
   2. **Decides: "It is not".** What will people assume it is that it isn't?
   3. **Decides: "We say yes to".** What kind of feature is an easy yes?
   4. **Decides: "We say no to".** What kind is an easy no, even if someone asks nicely?
   5. **Decides: "Not yet, until".** What's a category you'd build only once something happens (a second user, a paying customer), and what's that something?
   6. **Decides: "Never".** Any hard lines: never add X (telemetry, accounts, a dependency, a platform)?
   7. **Decides: "Smallest is best when".** When a feature is too big, how do you like it cut down?
3. Draft `TASTE.md` from their answers, following `${CLAUDE_PLUGIN_ROOT}/templates/TASTE.md`: about ten lines, using their words and not yours. Show the whole draft, and write the file only after they say it's right.

## Part 2: Calibration (checks the judge against you)

The point is to find out, before anything gets built, whether the judge makes the owner's calls.

1. Ask for **3 to 5 ideas the owner has already decided**: issue numbers or one-line ideas, each with their verdict (BUILD, SHRINK, NOT_YET or NO) and one line of why. Past decisions work best. Ask for a mix: at least one yes and one no. **Record their verdicts in `.gnocchi/calibration.md` before judging anything,** and don't change them afterwards.
2. Judge each idea **blind**. You've just seen the owner's verdicts, so don't judge them yourself. If your app can start a subagent, start a fresh one per idea and give it only: the idea (issue number or text), the repository path, and the instruction "Read `${CLAUDE_PLUGIN_ROOT}/skills/judge/SKILL.md` and follow it in calibration mode. Reply with the verdict and a two-sentence reason." Never pass it the owner's verdict or why. If your app can't start subagents, judge the ideas yourself in calibration mode, and **tell the owner plainly that the judge had already seen their verdicts, so the score is optimistic**.
3. Fill in the table in `.gnocchi/calibration.md`:

   | # | Idea | Your verdict | Your why | Judge verdict | Judge's reason | Result |
   |---|---|---|---|---|---|---|

   Result is **match**, **better** (it made a different call and the owner now agrees with it; ask them), or **miss**.
4. Score it: the matches plus betters, out of the total.
   - **At least 4 of 5 (or 80%)**: tell the owner the judge is calibrated and they can start with `/gnocchi-stack:judge`.
   - **Below that**: for each miss, ask what the judge didn't know. Usually it's a line missing from TASTE.md. Propose the line, add it only if they agree, and offer to re-run calibration on the misses.
5. Every "better" is taste the owner hadn't written down. Offer to add it to TASTE.md.

## Part 3: Housekeeping

1. **Setup command.** Checks often need dependencies installed first. Look for a lockfile or manifest and suggest one command (for example `npm ci`, `pip install -r requirements.txt`, `uv sync`, `bundle install`), or none. On a yes, write `.gnocchi.json` as `{"setup": "<command>"}`. It runs before the checks on every build, and every posted verdict shows it.
2. **.gitignore.** Verdict files live in `.gnocchi/` until they're posted. If `.gnocchi/` isn't in `.gitignore`, ask before adding it.
3. **gh.** Run `gh auth status`. If it isn't logged in, tell the owner to run `! gh auth login`. Posting needs it; setup doesn't.

## Finish

Say what was written (TASTE.md, `.gnocchi.json`, the `.gitignore` line, `.gnocchi/calibration.md`) and give the calibration score. Then tell the owner:
- **Commit and push TASTE.md and `.gnocchi.json` to the default branch before posting any verdict.** Builds read the setup command from there, and refuse if it differs from the one shown when the verdict was posted.
- From now on, in this repo, the AI can't write to GitHub directly. The plugin's hook blocks it, so posting goes through `gnocchi post`.
- The next step: `/gnocchi-stack:judge #<issue>` or `/gnocchi-stack:judge "idea"`.
