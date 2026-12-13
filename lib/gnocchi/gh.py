"""The one place gnocchi calls the GitHub CLI. Uses the owner's own `gh` login."""
import json
import os
import subprocess


class GhError(RuntimeError):
    pass


def gh(args, repo=None, stdin=None):
    env = dict(os.environ)
    if repo:
        env["GH_REPO"] = repo
    try:
        result = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, env=env)
    except FileNotFoundError:
        raise GhError("the GitHub CLI `gh` isn't installed or isn't on PATH") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise GhError(f"`gh {' '.join(args[:2])}` failed: {detail}")
    return result.stdout


def gh_json(args, repo=None):
    return json.loads(gh(args, repo))


def gh_lines(args, repo=None):
    """For `gh api --paginate --jq '.[] | {...}'`, which prints one JSON object per line."""
    return [json.loads(line) for line in gh(args, repo).splitlines() if line.strip()]
