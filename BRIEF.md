# Briefs

A brief is the judge's decision about one feature, written so a build can follow it and a person can check it. The exact fields and rules live in [`brief.schema.json`](brief.schema.json). That file is the single source of truth: the judge reads it every run, and `gnocchi validate` enforces it. This page explains it for people.

## The four verdicts
- **BUILD**: worth building as asked. Needs a goal, what's out of scope, and 1 to 10 checks.
- **SHRINK**: worth building smaller. Same as BUILD, plus a `reason` saying what was cut.
- **NOT_YET**: not now. Needs a `reason` and a `revisit_when` condition. No checks.
- **NO**: not building this. Needs a `reason`. No checks.

When a reason rests on your TASTE.md, it quotes that line.

## Checks
A check is a command plus a pass condition. A build earns the `checks-passed` label only when every check passes on the new code *and* at least one check failed on the old code (after setup succeeded). So a check has to notice the change.

- `run` calls a test file or script directly, for example `python3 tests/test_csv.py`, not an alias like `npm test` (which runs whatever package.json says).
- `script` is a small bash check stored in the brief itself, useful when the test doesn't exist yet.
- `pass_when` is exactly one of `{"exit": 0}`, `{"stdout_contains": "literal"}` or `{"stdout_matches": "regex"}`.
- `uses` lists the test or fixture files a check runs. They must already exist on the base branch, and the build may not change them.

`gnocchi validate`, run inside the repo, also checks the brief against it: `uses` files and the files a `run` names must exist, `files_hint` must point into folders that exist, and commands may not contain hidden control characters.

## Out of scope and `forbid`
`out_of_scope` is prose for people. `forbid` is its enforceable part: paths, globs or folders (ending in `/`) the build must not change. `finish` refuses a build that touches them.

## Fingerprint
`brief_id` is a SHA-256 of the brief's JSON text as posted, with LF line endings and the `brief_id` value blanked. `gnocchi validate --stamp` fills it in. Never compute it by hand. If anyone edits a brief after it's stamped, the fingerprint stops matching and the build refuses it.

## Example
```json
{
  "schema": 1,
  "brief_id": "",
  "verdict": "BUILD",
  "size": "small",
  "issue": 42,
  "title": "Add CSV export",
  "goal": "Users can download their entries as a CSV file.",
  "out_of_scope": ["No changes to the JSON export"],
  "may_change": ["package.json"],
  "checks": [
    {
      "id": "c1",
      "script": "python3 -m myapp export --format csv tests/fixtures/sample.json | head -1",
      "pass_when": { "stdout_contains": "id,date,amount" },
      "uses": ["tests/fixtures/sample.json"]
    }
  ]
}
```
