"""`gnocchi prepare`, `gnocchi finish` and `gnocchi clean`.

    prepare N   check your approved brief on GitHub, make a worktree on branch
                gnocchi/<N>-<brief_id[:8]> for the agent, and report how the checks do today
    (agent)     PSTACK builds and commits in that worktree
    finish N    trusts nothing the agent could have touched: it re-reads the approved brief
                from GitHub, takes the branch's commits, guards the diff, runs setup and the
                checks in fresh copies of the base and the new code, then pushes that exact
                commit and opens (or updates) a draft PR
    clean N     remove the worktree, local branch and build files (not the PR or remote)

checks-passed = at least one commit, every check passes on the new code, and at least one
check failed on the base after setup succeeded there.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from collections import namedtuple
from pathlib import Path

from . import brief as briefmod
from . import checks as checkmod
from . import guard as guardmod
from .gh import GhError, gh, gh_json, gh_lines
from .post import MARKER, MISSING, read_setup_marker

APPROVED = "approved"
PASSED_LABEL = "checks-passed"
PRE_PUSH = """#!/bin/sh
# Installed by gnocchi prepare. Only `gnocchi finish` pushes a build.
echo "gnocchi: pushing from this build worktree is blocked. Run 'gnocchi finish <issue>' instead." >&2
exit 1
"""
MERGED_QUERY = ("query($owner:String!,$repo:String!,$n:Int!){repository(owner:$owner,name:$repo){issue(number:$n)"
                "{state timelineItems(itemTypes:[CLOSED_EVENT],last:1){nodes{... on ClosedEvent"
                "{closer{__typename ... on PullRequest{merged}}}}}}}}")

Approved = namedtuple("Approved", "me default base_sha data comment_url setup branch")


class Refused(RuntimeError):
    def __init__(self, reason, message):
        super().__init__(f"{reason}: {message}")
        self.reason = reason



def git(args, cwd, check=True):
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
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


def file_at(cwd, rev, path):
    result = subprocess.run(["git", "show", f"{rev}:{path}"], cwd=cwd, capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def run_in_fresh_copy(root, sha, setup, checks, logs, label):
    """Setup and checks in a brand-new checkout of `sha`, outside the repo, deleted afterwards.
    Returns (setup_ok, {check id: result}). Checks are skipped when setup fails."""
    copy = Path(tempfile.mkdtemp(prefix=f"gnocchi-{label}-"))
    git(["worktree", "add", "--quiet", "--detach", str(copy), sha], root)
    try:
        setup_ok, log = checkmod.run_setup(setup, copy)
        (logs / f"{label}-setup.log").write_text(log, encoding="utf-8")
        results = {}
        if setup_ok:
            for check in checks:
                result = checkmod.run_check(check, copy)
                (logs / f"{label}-{check['id']}.log").write_text(result["log"], encoding="utf-8")
                results[check["id"]] = result
        return setup_ok, results
    finally:
        git(["worktree", "remove", "--force", str(copy)], root, check=False)
        shutil.rmtree(copy, ignore_errors=True)
        git(["worktree", "prune"], root, check=False)



def approved_at(issue, me):
    """When you added the `approved` label that's on the issue now, or None if the current one isn't yours."""
    events = gh_lines(["api", f"repos/{{owner}}/{{repo}}/issues/{issue}/timeline", "--paginate", "--jq",
                       '.[] | select(.event == "labeled" or .event == "unlabeled") '
                       '| {event: .event, label: .label.name, actor: .actor.login, at: .created_at}'])
    last = [e for e in events if e.get("label") == APPROVED]
    if not last or last[-1].get("event") != "labeled" or last[-1].get("actor") != me:
        return None
    return last[-1]["at"]


def find_brief(issue, me):
    """Your latest marked brief comment, posted before you added `approved` and never edited."""
    info = gh_json(["issue", "view", str(issue), "--json", "number,state,labels"])
    if APPROVED not in [l["name"] for l in info.get("labels", [])]:
        raise Refused("not_approved", f"#{issue} doesn't have the '{APPROVED}' label")
    when = approved_at(issue, me)
    if not when:
        raise Refused("not_approved", f"the '{APPROVED}' label on #{issue} wasn't added by you ({me})")
    comments = gh_lines(["api", f"repos/{{owner}}/{{repo}}/issues/{issue}/comments", "--paginate", "--jq",
                         ".[] | {user: .user.login, at: .created_at, edited: .updated_at, body: .body, url: .html_url}"])
    mine = [c for c in comments if c.get("user") == me and MARKER in (c.get("body") or "")]
    if any(c.get("at", "") > when for c in mine):
        raise Refused("stale_approval", f"you posted a newer verdict on #{issue} after adding '{APPROVED}'; "
                                        f"read it, then add '{APPROVED}' again")
    if not mine:
        raise Refused("no_brief", f"no brief posted by you on #{issue} before '{APPROVED}' was added")
    comment = max(mine, key=lambda c: c["at"])
    if (comment.get("edited") or comment["at"]) != comment["at"]:
        raise Refused("brief_edited", f"the brief comment on #{issue} was edited after it was posted; "
                                      f"post the verdict again and re-approve")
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


def is_merged(number):
    """Closed, and the event that closed it came from a merged pull request."""
    repo = gh_json(["repo", "view", "--json", "owner,name"])
    info = gh_json(["api", "graphql", "-F", f"owner={repo['owner']['login']}", "-F", f"repo={repo['name']}",
                    "-F", f"n={number}", "-f", f"query={MERGED_QUERY}", "--jq", ".data.repository.issue"])
    if not isinstance(info, dict):
        return False
    nodes = (info.get("timelineItems") or {}).get("nodes") or []
    closer = (nodes[-1].get("closer") or {}) if nodes else {}
    return info.get("state") == "CLOSED" and closer.get("__typename") == "PullRequest" and closer.get("merged") is True


def approved_brief(issue, root):
    """Everything a build may rely on, from GitHub and the base branch, never from local build files."""
    me = gh(["api", "user", "--jq", ".login"]).strip()
    default = gh_json(["repo", "view", "--json", "defaultBranchRef"])["defaultBranchRef"]["name"]
    data, comment_url, approved_setup = find_brief(issue, me)
    for dep in data.get("depends_on") or []:
        if not is_merged(dep):
            raise Refused("depends_on_unmerged", f"#{dep} hasn't been closed by a merged pull request yet")

    git(["fetch", "--quiet", "origin", default], root)
    base_sha = git(["rev-parse", f"origin/{default}"], root)
    for path in sorted({u for c in data["checks"] for u in c.get("uses") or []}):
        if file_at(root, base_sha, path) is None:
            raise Refused("uses_missing", f"{path} (in a check's uses) doesn't exist on {default}")
    try:
        config = briefmod.parse(file_at(root, base_sha, ".gnocchi.json") or "{}")
    except briefmod.BriefError as exc:
        raise Refused("setup_changed", f".gnocchi.json on {default} isn't valid: {exc}") from None
    setup = (config.get("setup") if isinstance(config.get("setup"), str) else None) or None
    if approved_setup is MISSING:
        raise Refused("setup_changed", "the brief comment doesn't record which setup command you approved; "
                                       "post the verdict again")
    if setup != approved_setup:
        raise Refused("setup_changed", f"the setup command on {default} is `{setup or '(none)'}`, but you approved "
                                       f"`{approved_setup or '(none)'}`; post the verdict again to approve it")
    branch = f"gnocchi/{issue}-{data['brief_id'][:8]}"
    return Approved(me, default, base_sha, data, comment_url, setup, branch)



def task_text(ap, issue, wt, base_setup_ok, base):
    data = ap.data
    lines = [f"# Build task: #{issue} {data['title']}", "",
             f"Work in this worktree: `{wt}`. Commit your work there; `gnocchi finish {issue}` does the rest.", "",
             f"**Goal:** {data['goal']}", "", "**Out of scope:**"]
    lines += [f"- {item}" for item in data["out_of_scope"]]
    if data.get("files_hint"):
        lines += ["", "**Where the change probably goes:** " + ", ".join(f"`{p}`" for p in data["files_hint"])]
    lines += ["", "**Done when these checks pass** (`finish` runs them itself, in a fresh copy of your commits):"]
    for check in data["checks"]:
        (key, value), = check["pass_when"].items()
        if not base_setup_ok:
            today = "not run: setup failed"
        else:
            today = "already passes" if base.get(check["id"], {}).get("passed") else "fails"
        lines += [f"- `{check['id']}` ({today} today), passes when {key} {json.dumps(value)}:",
                  "  ```sh", *[f"  {l}" for l in (check.get("run") or check.get("script")).splitlines()], "  ```"]
    forbidden = [*guardmod.PROTECTED_PREFIXES, *guardmod.PROTECTED_FILES, *sorted(briefmod.check_files(data)),
                 *(data.get("forbid") or [])]
    lines += ["", "**`finish` refuses changes to:** " + ", ".join(f"`{p}`" for p in forbidden)
              + ", test runner config, and the test parts of manifests and Makefiles.",
              "**Dependency manifests you may change:** "
              + (", ".join(f"`{p}`" for p in data["may_change"]) + " (and their lockfiles)"
                 if data.get("may_change") else "none"),
              "", f"Setup command: `{ap.setup or '(none)'}`" + ("" if base_setup_ok else " (failed on the base code)")]
    return "\n".join(lines) + "\n"


def has_work(root, wt, default):
    if not wt.exists():
        return False
    if git(["status", "--porcelain", "--untracked-files=no"], wt, check=False):
        return True
    base = git(["merge-base", f"origin/{default}", "HEAD"], wt, check=False)
    return bool(base) and git(["rev-list", "--count", f"{base}..HEAD"], wt, check=False) not in ("", "0")


def prepare(issue, force=False, out=print):
    root = repo_root()
    ap = approved_brief(issue, root)
    prs = gh_json(["pr", "list", "--head", ap.branch, "--state", "all", "--json", "number,state,url"])
    live = [p for p in prs if p.get("state") in ("OPEN", "MERGED")]
    if live:
        raise Refused("already_built", f"this brief already has a pull request: {live[0]['url']}")
    bdir, wt = build_dir(root, issue), worktree_dir(root, issue)
    if not force and has_work(root, wt, ap.default):
        raise Refused("build_in_progress", f"{wt} has commits or changes from an earlier prepare. Run "
                                           f"`gnocchi finish {issue}`, or `gnocchi prepare {issue} --force` to "
                                           f"throw that work away")

    clean(issue, quiet=True)
    if subprocess.run(["git", "check-ignore", "-q", ".gnocchi/worktrees/x"], cwd=root).returncode != 0:
        exclude = root / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a", encoding="utf-8") as f:
            f.write("\n.gnocchi/\n")
    (bdir / "logs").mkdir(parents=True, exist_ok=True)
    wt.parent.mkdir(parents=True, exist_ok=True)
    git(["branch", "-D", ap.branch], root, check=False)
    git(["worktree", "add", "--quiet", "-b", ap.branch, str(wt), ap.base_sha], root)
    hooks = bdir / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "pre-push").write_text(PRE_PUSH, encoding="utf-8")
    (hooks / "pre-push").chmod(0o755)
    git(["config", "extensions.worktreeConfig", "true"], root)
    git(["config", "--worktree", "core.hooksPath", str(hooks)], wt)

    out(f"Base {ap.default} @ {ap.base_sha[:8]}: running setup and checks on today's code...")
    setup_ok, base = run_in_fresh_copy(root, ap.base_sha, ap.setup, ap.data["checks"], bdir / "logs", "base")
    if ap.setup:
        checkmod.run_setup(ap.setup, wt)
    (bdir / "state.json").write_text(json.dumps({"issue": issue, "branch": ap.branch}) + "\n", encoding="utf-8")
    task = bdir / "task.md"
    task.write_text(task_text(ap, issue, wt, setup_ok, base), encoding="utf-8")

    out(f"setup: {'ok' if setup_ok else 'FAILED'} ({ap.setup or 'none'})")
    for cid, result in base.items():
        out(f"  {cid}: {'passes' if result['passed'] else 'fails'} on base")
    if not setup_ok:
        out("Warning: setup failed on the base code, so this build can't earn checks-passed. "
            f"See {bdir / 'logs' / 'base-setup.log'}")
    elif all(r["passed"] for r in base.values()):
        out("Warning: every check already passes on the base code, so they don't test the change "
            "and this build can't earn checks-passed. Consider re-judging.")
    out(f"\nWorktree: {wt}\nBranch:   {ap.branch}\nTask:     {task}")



def _mark(passed):
    return "✅ pass" if passed else "❌ fail"


def pr_body(issue, ap, base_ok, base, head_ok, head, outcome, reason):
    data = ap.data
    lines = [f"Closes #{issue}", "", f"**Goal:** {data['goal']}", "",
             f"Built by gnocchi-stack from brief `{data['brief_id'][:12]}` ([brief]({ap.comment_url})).", "",
             "| Check | Before (base) | After (this PR) |", "|---|---|---|"]
    for check in data["checks"]:
        cid = check["id"]
        before = _mark(base.get(cid, {}).get("passed")) if base_ok else "n/a (setup failed)"
        after = _mark(head.get(cid, {}).get("passed")) if head_ok else "n/a (setup failed)"
        lines.append(f"| `{cid}` | {before} | {after} |")
    lines += ["", f"Setup: `{ap.setup or '(none)'}`: before {'✅' if base_ok else '❌'}, after {'✅' if head_ok else '❌'}",
              "", "Both columns ran in fresh checkouts of the exact commits, after the build finished.", ""]
    if outcome == PASSED_LABEL:
        lines.append(f"**Result: {PASSED_LABEL}.** Every check passes on this PR and at least one failed before it.")
    else:
        lines.append(f"**Result: not checks-passed** ({reason}).")
    lines += ["", "<sub>checks-passed is strong evidence, not proof. Review the diff before merging.</sub>"]
    return "\n".join(lines)


def finish(issue, out=print):
    root = repo_root()
    ap = approved_brief(issue, root)
    wt = worktree_dir(root, issue)
    logs = build_dir(root, issue) / "logs"
    logs.mkdir(parents=True, exist_ok=True)

    if wt.exists() and git(["status", "--porcelain", "--untracked-files=no"], wt, check=False):
        raise Refused("uncommitted_changes", f"the worktree has uncommitted changes; commit or discard them ({wt})")
    head_sha = git(["rev-parse", "--verify", "--quiet", f"refs/heads/{ap.branch}"], root, check=False)
    if not head_sha:
        raise Refused("no_commits", f"there's no {ap.branch} branch; run `gnocchi prepare {issue}` first")
    base_sha = git(["merge-base", ap.base_sha, head_sha], root, check=False)
    if not base_sha:
        raise Refused("bad_history", f"{ap.branch} doesn't share history with {ap.default}")
    if git(["rev-list", "--count", f"{base_sha}..{head_sha}"], root) == "0":
        raise Refused("no_commits", "the build made no commits")

    changed = [p for p in git(["-c", "core.quotePath=false", "diff", "-z", "--name-only", "--no-renames",
                               base_sha, head_sha], root).split("\0") if p]
    problems = guardmod.guard(changed, lambda p: file_at(root, base_sha, p), lambda p: file_at(root, head_sha, p),
                              ap.data)
    if problems:
        for _, message in problems:
            out(f"  - {message}")
        raise Refused(problems[0][0], f"{len(problems)} change(s) aren't allowed (listed above)")

    out("Running setup and checks in fresh copies of the base and the new code...")
    checks = ap.data["checks"]
    base_ok, base = run_in_fresh_copy(root, base_sha, ap.setup, checks, logs, "base")
    head_ok, head = run_in_fresh_copy(root, head_sha, ap.setup, checks, logs, "head")
    if not head_ok:
        outcome, reason = "setup_failed", "setup failed on the new code"
    elif not all(r["passed"] for r in head.values()):
        outcome, reason = "checks_failed", "failing: " + ", ".join(c for c, r in head.items() if not r["passed"])
    elif not base_ok:
        outcome, reason = "base_unverified", "setup failed on the base code, so no check was seen failing before"
    elif all(r["passed"] for r in base.values()):
        outcome, reason = "checks_never_failed", "every check already passed before this change"
    else:
        outcome, reason = PASSED_LABEL, ""

    prs = gh_json(["pr", "list", "--head", ap.branch, "--state", "all", "--json", "url,state,labels"])
    merged = [p for p in prs if p.get("state") == "MERGED"]
    if merged:
        raise Refused("already_built", f"this brief's pull request is already merged: {merged[0]['url']}")
    existing = [p for p in prs if p.get("state") == "OPEN"]
    git(["push", "--quiet", "--force", "origin", f"{head_sha}:refs/heads/{ap.branch}"], root)
    body = pr_body(issue, ap, base_ok, base, head_ok, head, outcome, reason)
    if existing:
        url = existing[0]["url"]
        gh(["pr", "edit", url, "--body-file", "-"], stdin=body)
        had_label = PASSED_LABEL in [l["name"] for l in existing[0].get("labels", [])]
    else:
        url = gh(["pr", "create", "--draft", "--base", ap.default, "--head", ap.branch,
                  "--title", f"{ap.data['title']} (#{issue})", "--body-file", "-"], stdin=body).strip()
        had_label = False
    if outcome == PASSED_LABEL and not had_label:
        gh(["label", "create", PASSED_LABEL, "--color", "1d76db", "--force",
            "--description", "gnocchi: every check passes, and at least one failed before the change"])
        gh(["pr", "edit", url, "--add-label", PASSED_LABEL])
    elif outcome != PASSED_LABEL and had_label:
        gh(["pr", "edit", url, "--remove-label", PASSED_LABEL])

    for cid, result in head.items():
        out(f"  {cid}: {'passes' if result['passed'] else 'fails'} on the new code")
    out(f"\nDraft PR: {url}")
    out(f"Result: {outcome}" + (f" ({reason})" if reason else ""))



def clean(issue, quiet=False, out=print):
    root = repo_root()
    wt, bdir = worktree_dir(root, issue), build_dir(root, issue)
    branch = None
    state_file = bdir / "state.json"
    if state_file.exists():
        try:
            branch = json.loads(state_file.read_text(encoding="utf-8")).get("branch")
        except (OSError, json.JSONDecodeError):
            branch = None
    if wt.exists():
        if not isinstance(branch, str):
            branch = git(["rev-parse", "--abbrev-ref", "HEAD"], wt, check=False) or None
        git(["worktree", "remove", "--force", str(wt)], root, check=False)
        if wt.exists():
            shutil.rmtree(wt)
    git(["worktree", "prune"], root, check=False)
    if isinstance(branch, str) and branch.startswith(f"gnocchi/{issue}-"):
        git(["branch", "-D", branch], root, check=False)
    if bdir.exists():
        shutil.rmtree(bdir)
    if not quiet:
        out(f"cleaned #{issue} (worktree, local branch and build files; any PR and remote branch are untouched)")


def run(command, args):
    """Entry point for prepare/finish/clean. Returns an exit code."""
    try:
        issue = int(str(args.issue).lstrip("#"))
    except ValueError:
        print(f"error: '{args.issue}' isn't an issue number (use 42 or #42)", file=sys.stderr)
        return 1
    try:
        if command == "prepare":
            prepare(issue, force=getattr(args, "force", False))
        else:
            {"finish": finish, "clean": clean}[command](issue)
        return 0
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except (GhError, RuntimeError, briefmod.BriefError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
