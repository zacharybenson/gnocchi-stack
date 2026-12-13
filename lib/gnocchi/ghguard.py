"""A Claude Code PreToolUse hook: in a repo set up for gnocchi (it has TASTE.md, .gnocchi.json
or .gnocchi/), the AI can't write to GitHub with `gh` directly. GitHub writes go through
`gnocchi post` and `gnocchi finish`, which show you what they'll do first.

It reads the hook's JSON on stdin, and exits 2 with a reason to block (0 allows).
It matches command text, so it stops mistakes and casual attempts, not a determined
workaround: `finish` still re-checks everything it relies on.
"""
import json
import re
import sys
from pathlib import Path

WRITES = {
    "issue": "comment create edit close reopen delete lock unlock pin unpin transfer develop",
    "pr": "comment create edit close reopen merge ready review lock unlock update-branch",
    "label": "create edit delete clone",
    "release": "create edit delete upload delete-asset",
    "repo": "create edit delete rename archive unarchive fork sync set-default deploy-key",
    "workflow": "run enable disable",
    "run": "rerun cancel delete",
    "secret": "set delete",
    "variable": "set delete",
    "gist": "create edit delete",
    "ruleset": "create edit delete",
}
GLOBAL_FLAGS = r"(?:\s+(?:-R|--repo|--hostname)(?:\s+|=)\S+)*"
GH_SUBCOMMAND = re.compile(r"(?<![\w-])gh" + GLOBAL_FLAGS + r"\s+([a-z-]+)\s+([a-z-]+)")
GH_API = re.compile(r"(?<![\w-])gh" + GLOBAL_FLAGS + r"\s+api\b(.*)")
WRITE_METHOD = re.compile(r"(-X|--method)[\s=]*['\"]?(POST|PATCH|PUT|DELETE)", re.I)
FIELDS = re.compile(r"(^|\s)(-f|-F|--field|--raw-field|--input)(\s|=)")


def is_gnocchi_repo(cwd):
    folder = Path(cwd).resolve()
    for candidate in (folder, *folder.parents):
        if (candidate / ".git").exists():
            return any((candidate / name).exists() for name in ("TASTE.md", ".gnocchi.json", ".gnocchi"))
    return False


def github_write(command):
    """The first `gh` write in the command text, or None."""
    for group, verb in GH_SUBCOMMAND.findall(command):
        if verb in WRITES.get(group, "").split():
            return f"gh {group} {verb}"
    for rest in GH_API.findall(command):
        if re.search(r"\bgraphql\b", rest):
            if re.search(r"\bmutation\b", rest):
                return "gh api graphql mutation"
        elif WRITE_METHOD.search(rest) or FIELDS.search(rest):
            return "gh api (write)"
    return None


def main(stdin=sys.stdin):
    try:
        event = json.load(stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    command = (event.get("tool_input") or {}).get("command") or ""
    if event.get("tool_name") != "Bash" or not is_gnocchi_repo(event.get("cwd") or "."):
        return 0
    found = github_write(command)
    if not found:
        return 0
    print(f"gnocchi-stack blocked `{found}`: in a repo set up for gnocchi, the AI doesn't write to GitHub "
          "directly. Post verdicts with /gnocchi-stack:post-verdict and builds with `gnocchi finish`. "
          "If the owner wants this done, they can run it themselves with `! gh ...`.", file=sys.stderr)
    return 2
