"""`gnocchi post`: show a verdict, then post it on GitHub as you, with no AI involved.

Flow for each brief file, in order:
  1. Validate it (it must be stamped, and the stamp must match).
  2. Preview: the verdict, the issue it goes to, and for BUILD/SHRINK every
     setup, run and script line, followed by an approval code.
  3. Only with `--approve <code>` (or typing `approve` at a terminal prompt),
     post: create the issue for a typed idea, set exactly one verdict label,
     then comment the summary plus the brief's ```json block under a marker.

Several files are parts of one idea: each gets its own child issue, part k
depends on part k-1, and `--parent N` links them all from issue N.
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from . import brief
from . import gh as ghcli

MARKER = "<!-- gnocchi:brief -->"
SETUP_RE = re.compile(r"<!-- gnocchi:setup (.*?) -->")
MISSING = object()
APPROVED = "approved"
LABELS = {
    "BUILD": "awaiting-approval",
    "SHRINK": "awaiting-approval",
    "NOT_YET": "not-yet",
    "NO": "declined",
}
LABEL_STYLE = {
    "awaiting-approval": ("0e8a16", "gnocchi: judged worth building; add 'approved' to build"),
    "not-yet": ("fbca04", "gnocchi: not now; see the revisit condition"),
    "declined": ("8a8a8a", "gnocchi: decided not to build"),
}
CONFIG_FILE = ".gnocchi.json"


class PostError(RuntimeError):
    pass


# --- gh -------------------------------------------------------------------

def gh(args, repo=None, stdin=None):
    try:
        return ghcli.gh(args, repo, stdin)
    except ghcli.GhError as exc:
        raise PostError(str(exc)) from None


def issue_labels(number, repo):
    out = gh(["issue", "view", str(number), "--json", "number,state,labels"], repo)
    info = json.loads(out)
    return info.get("state", ""), [l["name"] for l in info.get("labels", [])]


# --- loading and preview --------------------------------------------------

def load(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
        block = brief.extract_block(text)
        data = brief.parse(block)
    except (OSError, brief.BriefError) as exc:
        raise PostError(f"{path}: {exc}") from None
    if not data.get("brief_id"):
        raise PostError(f"{path}: not stamped; run `gnocchi validate --stamp {path}` first")
    problems = brief.validate(data, block=block)
    root = repo_root()
    if root is not None:
        problems += brief.repo_problems(data, root)
    if problems:
        raise PostError(f"{path}: invalid brief:\n" + "\n".join(f"  - {p}" for p in problems))
    if "```" in block:
        raise PostError(f"{path}: the brief contains ``` which would break the posted code block")
    return data, block


def repo_root():
    """The checkout's top folder (so `post` finds .gnocchi.json from any subfolder), or None outside git."""
    try:
        result = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    except FileNotFoundError:
        return None
    return Path(result.stdout.strip()) if result.returncode == 0 else None


def read_setup(root=None):
    path = Path(root or repo_root() or ".") / CONFIG_FILE
    if not path.exists():
        return None
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PostError(f"{CONFIG_FILE} is not valid JSON: {exc}") from None
    setup = config.get("setup") if isinstance(config, dict) else None
    if setup is not None and not isinstance(setup, str):
        raise PostError(f"{CONFIG_FILE}: 'setup' must be a string")
    if setup and brief.HIDDEN_CHARS.search(setup):
        raise PostError(f"{CONFIG_FILE}: 'setup' contains hidden control characters")
    return setup or None


def approval_code(briefs, setup, repo=None, parent=None):
    """Ties an approval to exactly what was shown: every brief_id, the setup line, the repo and the parent."""
    material = "\n".join([b["brief_id"] for b in briefs] + [setup or "", repo or "", str(parent or "")])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:8]


def _check_line(check):
    kind, command = ("run", check["run"]) if "run" in check else ("script", check["script"])
    (key, value), = check["pass_when"].items()
    return kind, command, f"{key} {json.dumps(value, ensure_ascii=False)}"


def preview(paths, briefs, setup, parent, repo=None):
    lines = [f"Repository: {repo or 'the current folder’s GitHub repo'}", ""]
    n = len(briefs)
    for k, (path, data) in enumerate(zip(paths, briefs), start=1):
        head = f"[{k}/{n}] " if n > 1 else ""
        target = f"issue #{data['issue']}" if "issue" in data else "a NEW issue (typed idea)"
        lines.append(f"{head}{data['verdict']}: {data['title']}")
        lines.append(f"  file:   {path}")
        lines.append(f"  posts to {target}, label '{LABELS[data['verdict']]}'")
        if n > 1 and k > 1:
            lines.append(f"  will depend on part {k - 1}'s issue (added to depends_on, then re-stamped)")
        if data["verdict"] in brief.BUILDABLE:
            lines.append(f"  goal:   {data['goal']}")
            for item in data["out_of_scope"]:
                lines.append(f"  out of scope: {item}")
            for item in data.get("may_change") or []:
                lines.append(f"  MAY CHANGE protected file: {item}")
            for item in data.get("forbid") or []:
                lines.append(f"  must not touch: {item}")
            for check in data["checks"]:
                kind, command, cond = _check_line(check)
                lines.append(f"  check {check['id']} ({kind}, passes when {cond}):")
                lines.extend(f"      {line}" for line in command.splitlines())
        else:
            lines.append(f"  reason: {data['reason']}")
            if data.get("revisit_when"):
                lines.append(f"  revisit when: {data['revisit_when']}")
    if parent:
        lines.append(f"Parent issue #{parent} gets a comment linking the part issues.")
    if any(b["verdict"] in brief.BUILDABLE for b in briefs):
        lines.append("")
        lines.append(f"setup ({CONFIG_FILE}): {setup or '(none)'}")
        lines.append("These commands will run on your machine when you build.")
    return "\n".join(lines)


# --- posting --------------------------------------------------------------

def setup_marker(setup):
    """A hidden line recording the setup command the owner approved (JSON, with '>' escaped)."""
    value = json.dumps(setup).replace(">", "\\u003e")
    return f"<!-- gnocchi:setup {value} -->"


def read_setup_marker(body):
    """The approved setup from a posted comment: a string, None (approved: no setup), or MISSING."""
    match = SETUP_RE.search(body or "")
    if not match:
        return MISSING
    try:
        value = json.loads(match.group(1))
    except json.JSONDecodeError:
        return MISSING
    return value if value is None or isinstance(value, str) else MISSING


def comment_body(data, block, setup=None):
    v = data["verdict"]
    out = [MARKER, f"**gnocchi verdict: {v}**: {data['title']}", ""]
    if v in brief.BUILDABLE:
        out.append(f"**Goal:** {data['goal']}")
        out.append("")
        out.append("**Out of scope:**")
        out.extend(f"- {item}" for item in data["out_of_scope"])
        out.append("")
        out.append("**Checks** (these commands run when this is built):")
        for check in data["checks"]:
            kind, command, cond = _check_line(check)
            out.append(f"- `{check['id']}` ({kind}, passes when {cond}):")
            out.append("")
            out.append("  ```sh")
            out.extend(f"  {line}" for line in command.splitlines())
            out.append("  ```")
        if data.get("may_change"):
            out.append("")
            out.append("**May change:** " + ", ".join(f"`{p}`" for p in data["may_change"]))
        if data.get("forbid"):
            out.append("")
            out.append("**Must not touch:** " + ", ".join(f"`{p}`" for p in data["forbid"]))
    if data.get("reason"):
        out.append("")
        out.append(f"**{'What was cut' if v == 'SHRINK' else 'Reason'}:** {data['reason']}")
    if data.get("revisit_when"):
        out.append("")
        out.append(f"**Revisit when:** {data['revisit_when']}")
    if data.get("depends_on"):
        out.append("")
        out.append("**Depends on:** " + ", ".join(f"#{n}" for n in data["depends_on"]))
    if data.get("related"):
        out.append("")
        out.append("**Related past decisions:**")
        for rel in data["related"]:
            out.append(f"- #{rel.get('issue')} ({rel.get('verdict')}): {rel.get('reason')}")
    out += ["", "```json", block, "```", ""]
    if v in brief.BUILDABLE:
        out.append(f"**Setup** (runs before the checks): `{setup or '(none)'}`")
        out.append("")
        out.append(f"<sub>Posted with gnocchi-stack. Add `approved`, then run `/gnocchi-stack:build #{data['issue']}`.</sub>")
        out.append(setup_marker(setup))
    else:
        out.append("<sub>Posted with gnocchi-stack.</sub>")
    return "\n".join(out)


def _restamp(path, data):
    """Re-stamp after adding the issue or depends_on, changing only the JSON block in the file."""
    text = brief.stamp(data)
    original = Path(path).read_text(encoding="utf-8")
    Path(path).write_text(brief.replace_block(original, text), encoding="utf-8")
    return json.loads(text), text


def already_posted(number, brief_id, repo):
    """True when this exact brief is already on the issue (a re-run after a partial failure)."""
    try:
        comments = ghcli.gh_lines(["api", f"repos/{{owner}}/{{repo}}/issues/{number}/comments", "--paginate",
                                   "--jq", ".[] | {body: .body}"], repo)
    except (ghcli.GhError, ValueError):
        return False
    return any(MARKER in (c.get("body") or "") and brief_id in (c.get("body") or "") for c in comments)


def create_issue(data, repo, note):
    body = (data.get("goal") or data["title"]) + "\n\n" + note
    url = gh(["issue", "create", "--title", data["title"], "--body-file", "-"], repo, stdin=body).strip()
    try:
        return int(url.rstrip("/").rsplit("/", 1)[-1])
    except ValueError:
        raise PostError(f"couldn't read the new issue number from gh's output: {url!r}") from None


def ensure_labels(repo, wanted):
    for name in sorted(wanted):
        color, about = LABEL_STYLE[name]
        gh(["label", "create", name, "--color", color, "--description", about, "--force"], repo)


def set_verdict_label(number, verdict, repo):
    """Leave exactly one verdict label on the issue. A new verdict also takes away 'approved':
    the owner approves each brief, not the issue."""
    _, current = issue_labels(number, repo)
    want = LABELS[verdict]
    stale = [l for l in set(LABELS.values()) | {APPROVED} if l in current and l != want]
    args = ["issue", "edit", str(number)]
    if want not in current:
        args += ["--add-label", want]
    if stale:
        args += ["--remove-label", ",".join(sorted(stale))]
    if len(args) > 3:
        gh(args, repo)


def post(paths, repo=None, parent=None, setup=None, out=print):
    """Post each brief. A part whose file already has an issue (written back by an earlier,
    interrupted run) reuses it, so a failed post can simply be run again."""
    loaded = [load(p) for p in paths]
    briefs = [data for data, _ in loaded]
    for b in briefs:
        if "issue" in b:
            issue_labels(b["issue"], repo)  # fails early if the issue doesn't exist

    ensure_labels(repo, {LABELS[b["verdict"]] for b in briefs})
    posted = []
    previous = None
    n = len(briefs)
    for k, (path, (data, block)) in enumerate(zip(paths, loaded), start=1):
        changed = False
        if "issue" not in data:
            if n > 1:
                note = f"Part {k} of {n}" + (f" of #{parent}." if parent else ".")
            else:
                note = f"Part of #{parent}." if parent else "Created by gnocchi post from a typed idea."
            data = dict(data, issue=create_issue(data, repo, note))
            changed = True
        if previous is not None and previous not in (data.get("depends_on") or []):
            data = dict(data, depends_on=[*(data.get("depends_on") or []), previous])
            changed = True
        if changed:
            data, block = _restamp(path, data)  # saved now, so a re-run reuses the issue
        elif already_posted(data["issue"], data["brief_id"], repo):
            out(f"already posted on #{data['issue']}; left as is")
            posted.append(data["issue"])
            previous = data["issue"] if n > 1 else None
            continue
        set_verdict_label(data["issue"], data["verdict"], repo)
        gh(["issue", "comment", str(data["issue"]), "--body-file", "-"], repo,
           stdin=comment_body(data, block, setup))
        out(f"posted {data['verdict']} on #{data['issue']} (label '{LABELS[data['verdict']]}')")
        posted.append(data["issue"])
        previous = data["issue"] if n > 1 else None

    if parent and posted:
        body = "\n".join([f"Split into {len(posted)} part(s) by gnocchi, in build order:"]
                         + [f"{i}. #{num}" for i, num in enumerate(posted, start=1)])
        gh(["issue", "comment", str(parent), "--body-file", "-"], repo, stdin=body)
        out(f"linked the parts from #{parent}")
    return posted


def run(args):
    """Entry point for `gnocchi post`. Returns an exit code."""
    try:
        briefs = [load(p)[0] for p in args.files]
        setup = read_setup()
        code = approval_code(briefs, setup, args.repo, args.parent)
        print(preview(args.files, briefs, setup, args.parent, args.repo))
        if args.approve is not None:
            if args.approve != code:
                print(f"\napproval code doesn't match (expected {code}); something changed since the preview. "
                      "Nothing was posted.", file=sys.stderr)
                return 1
        else:
            if sys.stdin.isatty():
                answer = input("\nType 'approve' to post as you: ").strip()
                if answer != "approve":
                    print("Nothing was posted.")
                    return 1
            else:
                print(f"\nNothing posted yet. To post, the owner types 'approve', then run:\n"
                      f"  gnocchi post {' '.join(args.files)}"
                      f"{f' --repo {args.repo}' if args.repo else ''}"
                      f"{f' --parent {args.parent}' if args.parent else ''} --approve {code}")
                return 2
        print()
        post(args.files, repo=args.repo, parent=args.parent, setup=setup)
        return 0
    except PostError as exc:
        print(f"not posted: {exc}", file=sys.stderr)
        return 1
