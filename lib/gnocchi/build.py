"""`gnocchi prepare`, `gnocchi finish` and `gnocchi clean`: the plain-code ends of a build.

    prepare N   find your approved brief on issue N, refuse anything off, make a fresh
                worktree on branch gnocchi/<N>-<brief_id[:8]>, run setup and the checks on
                the base code, and write the agent's task file
    (agent)     PSTACK builds the feature in the worktree and commits. It may not push:
                a pre-push hook blocks that
    finish N    guard the diff, run setup and the checks on the new code, push, open a
                draft PR with the pass/fail table, and label it checks-passed if earned
    clean N     remove the worktree, local branch and build state (not the PR or remote)

checks-passed = at least one commit, every check passes on head, and at least one check
failed on base after setup succeeded there.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import brief as briefmod
from . import checks as checkmod
from . import guard as guardmod
from .gh import GhError, gh, gh_json, gh_lines
from .post import MARKER, MISSING, read_setup_marker

APPROVED = "approved"
PASSED_LABEL = "checks-passed"
PRE_PUSH = """#!/bin/sh
# Installed by gnocchi prepare. Only `gnocchi finish` pushes from a build worktree.
if [ "${GNOCCHI_FINISH:-}" = "1" ]; then exit 0; fi
echo "gnocchi: pushing from this build worktree is blocked. Run 'gnocchi finish <issue>' instead." >&2
exit 1
"""


class Refused(RuntimeError):
    def __init__(self, reason, message):
        super().__init__(f"{reason}: {message}")
        self.reason = reason


# --- git and paths --------------------------------------------------------

def git(args, cwd, env=None, check=True):
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                            env=env if env is not None else os.environ)
    if check and result.returncode != 0:
        raise RuntimeError(f"`git {' '.join(args)}` failed: {(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


def repo_root(cwd="."):
    """The main checkout, even when called from inside a worktree."""
    common = git(["rev-parse", "--git-common-dir"], cwd)
    common_path = (Path(cwd) / common).resolve()
    if common_path.name != ".git":
        raise RuntimeError("run gnocchi from a normal (non-bare) clone of the repository")
    return common_path.parent


def build_dir(root, issue):
    return root / ".gnocchi" / "builds" / str(issue)


def worktree_dir(root, issue):
    return root / ".gnocchi" / "worktrees" / str(issue)


def load_state(root, issue):
    path = build_dir(root, issue) / "state.json"
    if not path.exists():
        raise RuntimeError(f"no build in progress for #{issue}; run `gnocchi prepare {issue}` first")
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(root, issue, state):
    path = build_dir(root, issue) / "state.json"
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def file_at(cwd, rev, path):
    result = subprocess.run(["git", "show", f"{rev}:{path}"], cwd=cwd, capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def reset_worktree(wt):
    """Throw away files that setup or checks left behind (ignored files, like node_modules, stay)."""
    git(["checkout", "--", "."], wt, check=False)
    git(["clean", "-fdq"], wt, check=False)


# --- finding the approved brief -------------------------------------------

def approved_at(issue, me):
    events = gh_lines(["api", f"repos/{{owner}}/{{repo}}/issues/{issue}/timeline", "--paginate", "--jq",
                       '.[] | select(.event == "labeled") | {label: .label.name, actor: .actor.login, at: .created_at}'])
    times = [e["at"] for e in events if e.get("label") == APPROVED and e.get("actor") == me]
    return max(times) if times else None


def find_brief(issue, me):
    """Your latest marked brief comment posted before you added `approved`."""
    info = gh_json(["issue", "view", str(issue), "--json", "number,state,labels"])
    if APPROVED not in [l["name"] for l in info.get("labels", [])]:
        raise Refused("not_approved", f"#{issue} doesn't have the '{APPROVED}' label")
    when = approved_at(issue, me)
    if not when:
        raise Refused("not_approved", f"'{APPROVED}' on #{issue} wasn't added by you ({me})")
    comments = gh_lines(["api", f"repos/{{owner}}/{{repo}}/issues/{issue}/comments", "--paginate", "--jq",
                         ".[] | {user: .user.login, at: .created_at, edited: .updated_at, body: .body, url: .html_url}"])
    mine = [c for c in comments if c.get("user") == me and MARKER in (c.get("body") or "")]
    if any(c.get("at", "") > when for c in mine):
        raise Refused("stale_approval", f"you posted a newer verdict on #{issue} after adding '{APPROVED}'; "
                                        f"read it, then add '{APPROVED}' again")
    if not mine:
        raise Refused("no_brief", f"no brief posted by you on #{issue} before '{APPROVED}' was added")
    comment = max(mine, key=lambda c: c["at"])
    if (comment.get("edited") or "") > when:
        raise Refused("edited_after_approval", f"the brief comment on #{issue} was edited after '{APPROVED}' was "
                                               f"added; post the verdict again and re-approve")
    block = briefmod.extract_block(comment["body"])
    try:
        data = briefmod.parse(block)
    except briefmod.BriefError as exc:
        raise Refused("invalid_brief", str(exc)) from None
    if data.get("schema") != 1:
        raise Refused("unknown_schema", f"brief schema {data.get('schema')!r}; this gnocchi reads schema 1")
    problems = briefmod.validate(data, block=block)
    if any("brief_id" in p for p in problems):
        raise Refused("hash_mismatch", "the brief's fingerprint doesn't match its contents")
    if problems:
        raise Refused("invalid_brief", "; ".join(problems))
    if data["verdict"] not in briefmod.BUILDABLE:
        raise Refused("wrong_verdict", f"verdict is {data['verdict']}; only BUILD and SHRINK are built")
    if data.get("issue") != issue:
        raise Refused("invalid_brief", f"the brief is for #{data.get('issue')}, not #{issue}")
    return data, comment["url"], read_setup_marker(comment["body"])


def check_depends_on(data):
    for dep in data.get("depends_on") or []:
        info = gh_json(["issue", "view", str(dep), "--json", "state,stateReason,closedByPullRequestsReferences"])
        merged = (info.get("state") == "CLOSED" and info.get("stateReason") == "COMPLETED"
                  and info.get("closedByPullRequestsReferences"))
        if not merged:
            raise Refused("depends_on_unmerged", f"#{dep} hasn't been closed by a merged pull request yet")


# --- prepare --------------------------------------------------------------

def task_text(data, issue, wt, setup, base_results, base_setup_ok):
    lines = [f"# Build task: #{issue} {data['title']}", "",
             f"Work only inside this worktree: `{wt}`", "",
             f"**Goal:** {data['goal']}", "", "**Out of scope:**"]
    lines += [f"- {item}" for item in data["out_of_scope"]]
    if data.get("files_hint"):
        lines += ["", "**Where the change probably goes:** " + ", ".join(f"`{p}`" for p in data["files_hint"])]
    lines += ["", "**Done when these checks pass** (`gnocchi finish` runs them itself afterwards; you may run them to see):"]
    for check in data["checks"]:
        (key, value), = check["pass_when"].items()
        state = "fails" if not base_results.get(check["id"]) else "already passes"
        lines += [f"- `{check['id']}` ({state} today), passes when {key} {json.dumps(value)}:",
                  "  ```sh", *[f"  {l}" for l in (check.get("run") or check.get("script")).splitlines()], "  ```"]
    uses = sorted({u for c in data["checks"] for u in c.get("uses") or []})
    lines += ["", "## Rules (the build is refused if you break them)",
              "- Commit your work on this branch. Don't push and don't open a pull request: `gnocchi finish` does both.",
              "- Don't edit: " + ", ".join(f"`{p}`" for p in (*guardmod.PROTECTED_PREFIXES, *guardmod.PROTECTED_FILES)) + ".",
              "- Don't edit the files the checks run: " + (", ".join(f"`{u}`" for u in uses) or "(none)") + ".",
              "- Don't edit test runner config (jest/vitest/pytest/tox config, conftest.py), package.json `scripts`, "
              "pyproject/setup.cfg test tables, or Makefile test targets.",
              "- Dependency manifests: " + (
                  "you may change " + ", ".join(f"`{p}`" for p in data["may_change"]) + " (and their lockfiles); no others."
                  if data.get("may_change") else "don't change any (package.json, pyproject.toml, requirements*.txt, lockfiles, ...)."),
              "- You may add new tests of your own; the checks above are what decide the result.",
              "", f"Setup command (run before checks): `{setup or '(none)'}`"
              + ("" if base_setup_ok else " **(failed on the base code; see the logs)**")]
    return "\n".join(lines) + "\n"


def prepare(issue, out=print):
    root = repo_root()
    me = gh(["api", "user", "--jq", ".login"]).strip()
    default = gh_json(["repo", "view", "--json", "defaultBranchRef"])["defaultBranchRef"]["name"]
    data, comment_url, approved_setup = find_brief(issue, me)
    check_depends_on(data)

    branch = f"gnocchi/{issue}-{data['brief_id'][:8]}"
    prs = gh_json(["pr", "list", "--head", branch, "--state", "all", "--json", "number,state,url"])
    live = [p for p in prs if p.get("state") in ("OPEN", "MERGED")]
    if live:
        raise Refused("already_built", f"this brief already has a pull request: {live[0]['url']}")

    clean(issue, quiet=True)
    git(["fetch", "--quiet", "origin", default], root)
    base_sha = git(["rev-parse", f"origin/{default}"], root)
    for path in sorted({u for c in data["checks"] for u in c.get("uses") or []}):
        if file_at(root, base_sha, path) is None:
            raise Refused("uses_missing", f"{path} (in a check's uses) doesn't exist on {default}")
    try:
        config = briefmod.parse(file_at(root, base_sha, ".gnocchi.json") or "{}")
    except briefmod.BriefError as exc:
        raise Refused("setup_changed", f".gnocchi.json on {default} isn't valid: {exc}") from None
    setup = config.get("setup") if isinstance(config.get("setup"), str) else None
    setup = setup or None
    if approved_setup is MISSING:
        raise Refused("setup_changed", "the brief comment doesn't record which setup command you approved; "
                                       "post the verdict again")
    if setup != approved_setup:
        raise Refused("setup_changed", f"the setup command on {default} is `{setup or '(none)'}`, but you approved "
                                       f"`{approved_setup or '(none)'}`; post the verdict again to approve it")

    exclude = root / ".git" / "info" / "exclude"
    if subprocess.run(["git", "check-ignore", "-q", ".gnocchi/worktrees/x"], cwd=root).returncode != 0:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a", encoding="utf-8") as f:
            f.write("\n.gnocchi/\n")

    bdir, wt = build_dir(root, issue), worktree_dir(root, issue)
    (bdir / "logs").mkdir(parents=True, exist_ok=True)
    wt.parent.mkdir(parents=True, exist_ok=True)
    git(["branch", "-D", branch], root, check=False)  # left over from a run whose state was lost
    git(["worktree", "add", "--quiet", "-b", branch, str(wt), base_sha], root)
    hooks = bdir / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "pre-push").write_text(PRE_PUSH, encoding="utf-8")
    (hooks / "pre-push").chmod(0o755)
    git(["config", "extensions.worktreeConfig", "true"], root)
    git(["config", "--worktree", "core.hooksPath", str(hooks)], wt)

    out(f"Base {default} @ {base_sha[:8]}: running setup and checks before any change...")
    setup_ok, log = checkmod.run_setup(setup, wt)
    (bdir / "logs" / "base-setup.log").write_text(log, encoding="utf-8")
    results = {}
    for check in data["checks"]:
        result = checkmod.run_check(check, wt)
        (bdir / "logs" / f"base-{check['id']}.log").write_text(result["log"], encoding="utf-8")
        results[check["id"]] = result["passed"]
    reset_worktree(wt)

    state = {"issue": issue, "brief": data, "brief_comment": comment_url, "branch": branch,
             "default": default, "base_sha": base_sha, "worktree": str(wt), "setup": setup,
             "base": {"setup_ok": setup_ok, "checks": results}}
    save_state(root, issue, state)
    task = bdir / "task.md"
    task.write_text(task_text(data, issue, wt, setup, results, setup_ok), encoding="utf-8")

    out(f"setup: {'ok' if setup_ok else 'FAILED'} ({setup or 'none'})")
    for cid, passed in results.items():
        out(f"  {cid}: {'passes' if passed else 'fails'} on base")
    if not setup_ok:
        out("Warning: setup failed on the base code, so this build can't earn checks-passed. "
            f"See {bdir / 'logs' / 'base-setup.log'}")
    elif all(results.values()):
        out("Warning: every check already passes on the base code, so they don't test the change "
            "and this build can't earn checks-passed. Consider re-judging.")
    out(f"\nWorktree: {wt}\nBranch:   {branch}\nTask:     {task}")
    return state


# --- finish ---------------------------------------------------------------

def _mark(passed):
    return "✅ pass" if passed else "❌ fail"


def pr_body(state, head_setup_ok, head, outcome, reason):
    data, base = state["brief"], state["base"]
    lines = [f"Closes #{state['issue']}", "", f"**Goal:** {data['goal']}", "",
             f"Built by gnocchi-stack from brief `{data['brief_id'][:12]}` ([brief]({state['brief_comment']})).", "",
             "| Check | Before (base) | After (this PR) |", "|---|---|---|"]
    for check in data["checks"]:
        cid = check["id"]
        before = _mark(base["checks"].get(cid)) if base["setup_ok"] else "n/a (setup failed)"
        after = _mark(head.get(cid, {}).get("passed")) if head_setup_ok else "n/a (setup failed)"
        lines.append(f"| `{cid}` | {before} | {after} |")
    lines += ["", f"Setup: `{state['setup'] or '(none)'}`: before {'✅' if base['setup_ok'] else '❌'}, "
                  f"after {'✅' if head_setup_ok else '❌'}", ""]
    if outcome == PASSED_LABEL:
        lines.append(f"**Result: {PASSED_LABEL}.** Every check passes on this PR and at least one failed before it.")
    else:
        lines.append(f"**Result: not checks-passed** ({reason}).")
    lines += ["", "<sub>checks-passed is strong evidence, not proof. Review the diff before merging. "
                  "Logs are in the builder's `.gnocchi/builds/` folder.</sub>"]
    return "\n".join(lines)


def finish(issue, out=print):
    root = repo_root()
    state = load_state(root, issue)
    wt, base_sha, data = state["worktree"], state["base_sha"], state["brief"]
    bdir = build_dir(root, issue)

    if git(["status", "--porcelain"], wt):
        raise Refused("uncommitted_changes", f"the worktree has uncommitted changes; commit or discard them ({wt})")
    if git(["rev-parse", "--abbrev-ref", "HEAD"], wt) != state["branch"]:
        raise Refused("bad_history", f"the worktree isn't on {state['branch']}")
    if subprocess.run(["git", "merge-base", "--is-ancestor", base_sha, "HEAD"], cwd=wt).returncode != 0:
        raise Refused("bad_history", "the branch no longer starts from the base commit")
    if int(git(["rev-list", "--count", f"{base_sha}..HEAD"], wt)) == 0:
        raise Refused("no_commits", "the build made no commits")

    changed = [p for p in git(["diff", "--name-only", "--no-renames", base_sha, "HEAD"], wt).splitlines() if p]
    problems = guardmod.guard(changed, lambda p: file_at(wt, base_sha, p), lambda p: file_at(wt, "HEAD", p), data)
    if problems:
        for _, message in problems:
            out(f"  - {message}")
        raise Refused(problems[0][0], f"{len(problems)} change(s) aren't allowed (listed above)")

    out("Running setup and checks on the new code...")
    head_setup_ok, log = checkmod.run_setup(state["setup"], wt)
    (bdir / "logs" / "head-setup.log").write_text(log, encoding="utf-8")
    head = {}
    if head_setup_ok:
        for check in data["checks"]:
            result = checkmod.run_check(check, wt)
            (bdir / "logs" / f"head-{check['id']}.log").write_text(result["log"], encoding="utf-8")
            head[check["id"]] = result
    reset_worktree(wt)

    base = state["base"]
    if not head_setup_ok:
        outcome, reason = "setup_failed", "setup failed on the new code"
    elif not all(r["passed"] for r in head.values()):
        failed = [cid for cid, r in head.items() if not r["passed"]]
        outcome, reason = "checks_failed", f"failing: {', '.join(failed)}"
    elif not base["setup_ok"]:
        outcome, reason = "base_unverified", "setup failed on the base code, so no check was seen failing before"
    elif all(base["checks"].values()):
        outcome, reason = "checks_never_failed", "every check already passed before this change"
    else:
        outcome, reason = PASSED_LABEL, ""

    env = dict(os.environ, GNOCCHI_FINISH="1")
    git(["push", "--quiet", "--force", "-u", "origin", state["branch"]], wt, env=env)
    title = f"{data['title']} (#{issue})"
    body = pr_body(state, head_setup_ok, head, outcome, reason)
    existing = gh_json(["pr", "list", "--head", state["branch"], "--state", "open", "--json", "url,labels"])
    if existing:
        url = existing[0]["url"]
        gh(["pr", "edit", url, "--body-file", "-"], stdin=body)
        had_label = PASSED_LABEL in [l["name"] for l in existing[0].get("labels", [])]
    else:
        url = gh(["pr", "create", "--draft", "--base", state["default"], "--head", state["branch"],
                  "--title", title, "--body-file", "-"], stdin=body).strip()
        had_label = False
    if outcome == PASSED_LABEL and not had_label:
        gh(["label", "create", PASSED_LABEL, "--color", "1d76db", "--force",
            "--description", "gnocchi: every check passes, and at least one failed before the change"])
        gh(["pr", "edit", url, "--add-label", PASSED_LABEL])
    elif outcome != PASSED_LABEL and had_label:
        gh(["pr", "edit", url, "--remove-label", PASSED_LABEL])

    state.update(outcome=outcome, reason=reason, pr=url,
                 head={"setup_ok": head_setup_ok, "checks": {k: v["passed"] for k, v in head.items()}})
    save_state(root, issue, state)
    for cid, r in head.items():
        out(f"  {cid}: {'passes' if r['passed'] else 'fails'} on the new code")
    out(f"\nDraft PR: {url}")
    out(f"Result: {outcome}" + (f" ({reason})" if reason else ""))
    return state


# --- clean ----------------------------------------------------------------

def clean(issue, quiet=False, out=print):
    root = repo_root()
    wt, bdir = worktree_dir(root, issue), build_dir(root, issue)
    branch = None
    state_file = bdir / "state.json"
    if state_file.exists():
        branch = json.loads(state_file.read_text(encoding="utf-8")).get("branch")
    if wt.exists():
        if branch is None:
            branch = git(["rev-parse", "--abbrev-ref", "HEAD"], wt, check=False) or None
        git(["worktree", "remove", "--force", str(wt)], root, check=False)
        if wt.exists():
            shutil.rmtree(wt)
    git(["worktree", "prune"], root, check=False)
    if branch and branch.startswith("gnocchi/"):
        git(["branch", "-D", branch], root, check=False)
    if bdir.exists():
        shutil.rmtree(bdir)
    if not quiet:
        out(f"cleaned #{issue} (worktree, local branch and build state; any PR and remote branch are untouched)")


def run(command, args):
    """Entry point for prepare/finish/clean. Returns an exit code."""
    issue = int(str(args.issue).lstrip("#"))
    try:
        {"prepare": prepare, "finish": finish, "clean": clean}[command](issue)
        return 0
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except (GhError, RuntimeError, briefmod.BriefError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

