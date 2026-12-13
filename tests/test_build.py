"""End-to-end tests for prepare/finish/clean: real git with a local bare remote, fake gh."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

from gnocchi import brief, post  # noqa: E402

ME = "owner"
APPROVED_AT = "2026-12-12T10:00:00Z"

# Responds from responses.json: the longest key that is a prefix of the space-joined argv wins.
FAKE_GH = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, sys
    d = os.environ["FAKE_GH_DIR"]
    argv = sys.argv[1:]
    stdin = sys.stdin.read() if "--body-file" in argv else None
    with open(os.path.join(d, "log.jsonl"), "a") as f:
        f.write(json.dumps({"argv": argv, "stdin": stdin}) + "\\n")
    responses = json.load(open(os.path.join(d, "responses.json")))
    joined = " ".join(argv)
    keys = [k for k in responses if joined == k or joined.startswith(k + " ")]
    if not keys:
        sys.exit(f"fake gh: no response for {joined!r}")
    print(responses[max(keys, key=len)], end="")
''')

CHECK_BRIEF = {
    "schema": 1, "brief_id": "", "verdict": "BUILD", "size": "small", "issue": 42,
    "title": "Say hello", "goal": "The app says hello.", "out_of_scope": ["Nothing else"],
    "checks": [{"id": "c1", "run": "bash check.sh", "pass_when": {"exit": 0}, "uses": ["check.sh"]}],
}


def lines(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name).resolve()
        bindir = self.dir / "bin"
        bindir.mkdir()
        (bindir / "gh").write_text(FAKE_GH)
        (bindir / "gh").chmod(0o755)
        self.env = dict(os.environ, PATH=f"{bindir}{os.pathsep}{os.environ['PATH']}", FAKE_GH_DIR=str(self.dir),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        self.remote = self.dir / "remote.git"
        self.repo = self.dir / "repo"
        self.git("init", "--quiet", "--bare", "-b", "main", str(self.remote), cwd=self.dir)
        self.git("clone", "--quiet", str(self.remote), str(self.repo), cwd=self.dir)
        (self.repo / "hello.py").write_text('print("hi")\n')
        (self.repo / "check.sh").write_text("python3 hello.py | grep -q hello\n")
        (self.repo / "TASTE.md").write_text("Small and friendly.\n")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "base")
        self.git("push", "--quiet", "-u", "origin", "main")
        self.responses = {}
        self.set_brief(CHECK_BRIEF)

    def tearDown(self):
        self.tmp.cleanup()

    # --- helpers ----------------------------------------------------------

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def set_brief(self, data, labels=("awaiting-approval", "approved"), actor=ME, comment_at="2026-12-12T09:00:00Z",
                  tamper=False, prs="[]", setup=None, edited_at=None, extra_comments=()):
        text = brief.stamp(data)
        body = post.comment_body(json.loads(text), text, setup)
        if tamper:
            body = body.replace("The app says hello.", "Do anything.")
        self.responses.update({
            "api user": ME + "\n",
            "repo view": json.dumps({"defaultBranchRef": {"name": "main"}, "owner": {"login": "o"}, "name": "r"}),
            "issue view 42": json.dumps({"number": 42, "state": "OPEN", "labels": [{"name": l} for l in labels]}),
            "api repos/{owner}/{repo}/issues/42/timeline": lines(
                {"event": "labeled", "label": "approved", "actor": actor, "at": APPROVED_AT}),
            "api repos/{owner}/{repo}/issues/42/comments": lines(
                {"user": "stranger", "at": "2026-12-12T09:30:00Z", "body": post.MARKER + "\n```json\n{}\n```",
                 "url": "u0"},
                {"user": ME, "at": comment_at, "edited": edited_at or comment_at, "body": body,
                 "url": "https://github.com/o/r/issues/42#c1"}, *extra_comments),
            "pr list": prs,
            "pr create": "https://github.com/o/r/pull/7\n",
            "pr edit": "", "label create": "",
        })
        self.write_responses()
        self.brief_id = json.loads(text)["brief_id"]

    def write_responses(self):
        (self.dir / "responses.json").write_text(json.dumps(self.responses))

    def gnocchi(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "bin" / "gnocchi"), *args], cwd=self.repo, env=self.env,
                              capture_output=True, text=True)

    def calls(self, prefix=()):
        log = self.dir / "log.jsonl"
        found = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
        return [c for c in found if tuple(c["argv"][:len(prefix)]) == tuple(prefix)]

    @property
    def wt(self):
        return self.repo / ".gnocchi" / "worktrees" / "42"

    def agent_commits(self, files, add="-A"):
        for path, text in files.items():
            (self.wt / path).write_text(text)
        self.git("add", add, cwd=self.wt)
        self.git("commit", "--quiet", "-m", "build", cwd=self.wt)

    def remote_branches(self):
        return self.git("ls-remote", "--heads", str(self.remote))

    # --- prepare ----------------------------------------------------------

    def test_full_build_earns_checks_passed(self):
        result = self.gnocchi("prepare", "42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("c1: fails on base", result.stdout)
        task = (self.repo / ".gnocchi" / "builds" / "42" / "task.md").read_text()
        self.assertIn("bash check.sh", task)
        self.assertIn("`check.sh`", task)
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", cwd=self.wt), f"gnocchi/42-{self.brief_id[:8]}")

        self.agent_commits({"hello.py": 'print("hello")\n'})
        result = self.gnocchi("finish", "42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Result: checks-passed", result.stdout)
        self.assertIn(f"gnocchi/42-{self.brief_id[:8]}", self.remote_branches())
        (create,) = self.calls(("pr", "create"))
        self.assertIn("--draft", create["argv"])
        self.assertIn("Closes #42", create["stdin"])
        self.assertIn("| `c1` | ❌ fail | ✅ pass |", create["stdin"])
        self.assertEqual(len(self.calls(("pr", "edit"))), 1)

    def test_agent_cannot_push_from_the_worktree(self):
        self.assertEqual(self.gnocchi("prepare", "42").returncode, 0)
        self.agent_commits({"hello.py": 'print("hello")\n'})
        push = subprocess.run(["git", "push", "origin", "HEAD"], cwd=self.wt, env=self.env, capture_output=True, text=True)
        self.assertNotEqual(push.returncode, 0)
        self.assertIn("gnocchi finish", push.stderr)
        # the main checkout's own pushes are unaffected
        self.assertEqual(subprocess.run(["git", "push", "--dry-run", "origin", "main"], cwd=self.repo, env=self.env,
                                        capture_output=True).returncode, 0)

    def test_refuses_without_approved_label(self):
        self.set_brief(CHECK_BRIEF, labels=("awaiting-approval",))
        result = self.gnocchi("prepare", "42")
        self.assertEqual(result.returncode, 1)
        self.assertIn("refused: not_approved", result.stderr)
        self.assertFalse(self.wt.exists())

    def test_refuses_when_someone_else_approved(self):
        self.set_brief(CHECK_BRIEF, actor="stranger")
        self.assertIn("not_approved", self.gnocchi("prepare", "42").stderr)

    def test_newer_verdict_after_approval_needs_reapproval(self):
        self.set_brief(CHECK_BRIEF, comment_at="2026-12-12T11:00:00Z")
        self.assertIn("refused: stale_approval", self.gnocchi("prepare", "42").stderr)

    def test_rejudged_to_no_after_approval_does_not_build_the_old_brief(self):
        no = {"schema": 1, "brief_id": "", "verdict": "NO", "size": "small", "issue": 42, "title": "x",
              "reason": "Not for us."}
        no_text = brief.stamp(no)
        later = {"user": ME, "at": "2026-12-12T11:00:00Z", "edited": "2026-12-12T11:00:00Z",
                 "body": post.comment_body(json.loads(no_text), no_text), "url": "u2"}
        self.set_brief(CHECK_BRIEF, extra_comments=(later,))
        result = self.gnocchi("prepare", "42")
        self.assertIn("refused: stale_approval", result.stderr)
        self.assertFalse(self.wt.exists())

    def test_brief_edited_after_approval_is_refused(self):
        self.set_brief(CHECK_BRIEF, edited_at="2026-12-12T12:00:00Z")
        self.assertIn("refused: brief_edited", self.gnocchi("prepare", "42").stderr)

    def test_brief_edited_before_approval_is_refused_too(self):
        self.set_brief(CHECK_BRIEF, edited_at="2026-12-12T09:30:00Z")
        self.assertIn("refused: brief_edited", self.gnocchi("prepare", "42").stderr)

    def test_approval_re_added_by_someone_else_after_you_removed_it(self):
        self.set_brief(CHECK_BRIEF)
        self.responses["api repos/{owner}/{repo}/issues/42/timeline"] = lines(
            {"event": "labeled", "label": "approved", "actor": ME, "at": "2026-12-12T10:00:00Z"},
            {"event": "unlabeled", "label": "approved", "actor": ME, "at": "2026-12-12T10:30:00Z"},
            {"event": "labeled", "label": "approved", "actor": "triager", "at": "2026-12-12T11:00:00Z"})
        self.write_responses()
        self.assertIn("refused: not_approved", self.gnocchi("prepare", "42").stderr)

    def test_no_brief_before_approval(self):
        self.set_brief(CHECK_BRIEF)
        self.responses["api repos/{owner}/{repo}/issues/42/comments"] = ""
        self.write_responses()
        self.assertIn("refused: no_brief", self.gnocchi("prepare", "42").stderr)

    def test_refuses_edited_brief(self):
        self.set_brief(CHECK_BRIEF, tamper=True)
        self.assertIn("refused: hash_mismatch", self.gnocchi("prepare", "42").stderr)

    def test_refuses_non_build_verdict(self):
        no = {"schema": 1, "brief_id": "", "verdict": "NO", "size": "small", "issue": 42, "title": "x",
              "reason": "Not for us."}
        self.set_brief(no)
        self.assertIn("refused: wrong_verdict", self.gnocchi("prepare", "42").stderr)

    def test_refuses_unmerged_dependency(self):
        self.set_brief(dict(CHECK_BRIEF, depends_on=[41]))
        for closer in (None, {"__typename": "PullRequest", "merged": False}, {"__typename": "Commit"}):
            nodes = [{"closer": closer}] if closer else []
            self.responses["api graphql"] = json.dumps({"state": "CLOSED", "timelineItems": {"nodes": nodes}})
            self.write_responses()
            self.assertIn("refused: depends_on_unmerged", self.gnocchi("prepare", "42").stderr, closer)
        self.responses["api graphql"] = json.dumps(
            {"state": "CLOSED", "timelineItems": {"nodes": [{"closer": {"__typename": "PullRequest", "merged": True}}]}})
        self.write_responses()
        self.assertEqual(self.gnocchi("prepare", "42").returncode, 0)

    def test_refuses_when_already_built(self):
        self.set_brief(CHECK_BRIEF, prs=json.dumps([{"number": 7, "state": "OPEN", "url": "https://x/pull/7"}]))
        result = self.gnocchi("prepare", "42")
        self.assertIn("refused: already_built", result.stderr)
        self.assertIn("https://x/pull/7", result.stderr)

    def test_refuses_missing_uses_file(self):
        self.set_brief(dict(CHECK_BRIEF, checks=[dict(CHECK_BRIEF["checks"][0], uses=["nope.sh"])]))
        self.assertIn("refused: uses_missing", self.gnocchi("prepare", "42").stderr)

    def test_prepare_again_keeps_work_unless_forced(self):
        self.assertEqual(self.gnocchi("prepare", "42").returncode, 0)
        self.assertEqual(self.gnocchi("prepare", "42").returncode, 0)  # no work yet: fine
        self.agent_commits({"hello.py": 'print("hello")\n'})
        result = self.gnocchi("prepare", "42")
        self.assertIn("refused: build_in_progress", result.stderr)
        self.assertEqual((self.wt / "hello.py").read_text(), 'print("hello")\n')
        self.assertEqual(self.gnocchi("prepare", "42", "--force").returncode, 0)
        self.assertEqual((self.wt / "hello.py").read_text(), 'print("hi")\n')

    def test_bad_issue_number_is_an_error_not_a_crash(self):
        result = self.gnocchi("prepare", "abc")
        self.assertEqual(result.returncode, 1)
        self.assertIn("isn't an issue number", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    # --- finish -----------------------------------------------------------

    def test_finish_refuses_protected_change_and_pushes_nothing(self):
        self.gnocchi("prepare", "42")
        self.agent_commits({"hello.py": 'print("hello")\n', "TASTE.md": "Anything goes.\n"})
        result = self.gnocchi("finish", "42")
        self.assertEqual(result.returncode, 1)
        self.assertIn("refused: protected_path", result.stderr)
        self.assertEqual(self.remote_branches().count("gnocchi/"), 0)
        self.assertEqual(self.calls(("pr", "create")), [])

    def test_local_build_files_are_not_trusted(self):
        self.gnocchi("prepare", "42")
        state = self.repo / ".gnocchi" / "builds" / "42" / "state.json"
        state.write_text(json.dumps({"brief": {"checks": [{"id": "c1", "run": "true", "pass_when": {"exit": 0}}]},
                                     "base": {"setup_ok": True, "checks": {"c1": False}}, "branch": "x"}))
        self.agent_commits({"other.py": "x = 1\n"})
        result = self.gnocchi("finish", "42")
        self.assertIn("Result: checks_failed", result.stdout)
        self.assertEqual(self.calls(("pr", "edit")), [])

    def test_ignored_and_untracked_files_do_not_count(self):
        self.gnocchi("prepare", "42")
        self.agent_commits({".gitignore": "hello.py.bak\n"})
        (self.wt / "hello.py.bak").write_text("ignored\n")
        subprocess.run(["git", "update-index", "--assume-unchanged", "hello.py"], cwd=self.wt, env=self.env)
        (self.wt / "hello.py").write_text('print("hello")\n')  # never committed
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=self.wt, env=self.env,
                                        capture_output=True, text=True).stdout, "")  # invisible to status
        result = self.gnocchi("finish", "42")
        self.assertIn("Result: checks_failed", result.stdout, result.stderr)

    def test_forbidden_paths_are_refused(self):
        self.set_brief(dict(CHECK_BRIEF, forbid=["hello.py"]))
        self.gnocchi("prepare", "42")
        self.agent_commits({"hello.py": 'print("hello")\n'})
        result = self.gnocchi("finish", "42")
        self.assertIn("refused: protected_path", result.stderr)
        self.assertIn("forbids", result.stdout)

    def test_finish_refuses_editing_the_file_a_run_command_names(self):
        test_file = {"id": "c1", "run": "bash check.sh", "pass_when": {"exit": 0}}  # no `uses`
        self.set_brief(dict(CHECK_BRIEF, checks=[test_file]))
        self.gnocchi("prepare", "42")
        self.agent_commits({"check.sh": "true\n"})
        self.assertIn("refused: test_config_changed", self.gnocchi("finish", "42").stderr)

    def test_forbid_catches_non_ascii_paths(self):
        self.set_brief(dict(CHECK_BRIEF, forbid=["docs/"]))
        self.gnocchi("prepare", "42")
        (self.wt / "docs").mkdir()
        self.agent_commits({"hello.py": 'print("hello")\n', "docs/résumé.md": "x\n"})
        result = self.gnocchi("finish", "42")
        self.assertIn("refused: protected_path", result.stderr)
        self.assertIn("docs/résumé.md", result.stdout)

    def test_files_made_by_setup_do_not_block_finish(self):
        self.push_setup("touch setup-made.txt")
        self.set_brief(CHECK_BRIEF, setup="touch setup-made.txt")
        self.gnocchi("prepare", "42")
        self.assertTrue((self.wt / "setup-made.txt").exists())
        self.agent_commits({"hello.py": 'print("hello")\n'}, add="hello.py")
        self.assertEqual(self.gnocchi("prepare", "42").returncode, 1)  # still refuses: real commits
        result = self.gnocchi("finish", "42")
        self.assertIn("Result: checks-passed", result.stdout, result.stderr)

    def test_task_file_says_not_run_when_base_setup_failed(self):
        self.push_setup("exit 1")
        self.set_brief(CHECK_BRIEF, setup="exit 1")
        self.gnocchi("prepare", "42")
        task = (self.repo / ".gnocchi" / "builds" / "42" / "task.md").read_text()
        self.assertIn("not run: setup failed", task)
        self.assertNotIn("(fails today)", task)

    def test_null_dependency_answer_is_a_refusal_not_a_crash(self):
        self.set_brief(dict(CHECK_BRIEF, depends_on=[41]))
        self.responses["api graphql"] = "null"
        self.write_responses()
        result = self.gnocchi("prepare", "42")
        self.assertIn("refused: depends_on_unmerged", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_finish_after_merge_is_refused(self):
        self.gnocchi("prepare", "42")
        self.agent_commits({"hello.py": 'print("hello")\n'})
        branch = f"gnocchi/42-{self.brief_id[:8]}"
        self.responses[f"pr list --head {branch} --state all"] = json.dumps(
            [{"url": "https://github.com/o/r/pull/7", "state": "MERGED", "labels": []}])
        self.write_responses()
        result = self.gnocchi("finish", "42")
        self.assertIn("refused: already_built", result.stderr)
        self.assertEqual(self.calls(("pr", "create")), [])
        self.assertNotIn(branch, self.remote_branches())

    def test_finish_refuses_rigged_check_file(self):
        self.gnocchi("prepare", "42")
        self.agent_commits({"check.sh": "true\n"})
        self.assertIn("refused: test_config_changed", self.gnocchi("finish", "42").stderr)

    def test_finish_refuses_no_commits_and_uncommitted_work(self):
        self.gnocchi("prepare", "42")
        self.assertIn("refused: no_commits", self.gnocchi("finish", "42").stderr)
        (self.wt / "hello.py").write_text('print("hello")\n')
        self.assertIn("refused: uncommitted_changes", self.gnocchi("finish", "42").stderr)

    def test_failing_checks_open_a_pr_without_the_label(self):
        self.gnocchi("prepare", "42")
        self.agent_commits({"hello.py": 'print("hey")\n'})
        result = self.gnocchi("finish", "42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Result: checks_failed", result.stdout)
        self.assertEqual(len(self.calls(("pr", "create"))), 1)
        self.assertEqual(self.calls(("pr", "edit")), [])

    def test_checks_that_already_passed_cannot_earn_the_label(self):
        (self.repo / "hello.py").write_text('print("hello")\n')
        self.git("commit", "--quiet", "-am", "already hello")
        self.git("push", "--quiet")
        result = self.gnocchi("prepare", "42")
        self.assertIn("every check already passes on the base code", result.stdout)
        self.agent_commits({"other.py": "x = 1\n"})
        result = self.gnocchi("finish", "42")
        self.assertIn("Result: checks_never_failed", result.stdout)
        self.assertEqual(self.calls(("pr", "edit")), [])

    def push_setup(self, command):
        (self.repo / ".gnocchi.json").write_text(json.dumps({"setup": command}))
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "setup")
        self.git("push", "--quiet")

    def test_setup_runs_from_the_base_config_when_approved(self):
        self.push_setup("touch .setup-ran")
        self.set_brief(CHECK_BRIEF, setup="touch .setup-ran")
        result = self.gnocchi("prepare", "42")
        self.assertIn("setup: ok (touch .setup-ran)", result.stdout)

    def test_setup_changed_since_approval_is_refused_and_not_run(self):
        self.push_setup("touch PWNED")
        self.set_brief(CHECK_BRIEF, setup="npm ci")
        result = self.gnocchi("prepare", "42")
        self.assertIn("refused: setup_changed", result.stderr)
        self.assertFalse(self.wt.exists())
        self.assertFalse((self.repo / "PWNED").exists())

    def test_comment_without_setup_record_is_refused(self):
        self.set_brief(CHECK_BRIEF)
        key = "api repos/{owner}/{repo}/issues/42/comments"
        self.responses[key] = self.responses[key].replace("gnocchi:setup", "something-else")
        self.write_responses()
        self.assertIn("refused: setup_changed", self.gnocchi("prepare", "42").stderr)

    def test_second_finish_updates_the_same_pr(self):
        self.gnocchi("prepare", "42")
        self.agent_commits({"hello.py": 'print("hey")\n'})
        self.assertIn("Result: checks_failed", self.gnocchi("finish", "42").stdout)
        branch = f"gnocchi/42-{self.brief_id[:8]}"
        self.responses[f"pr list --head {branch} --state all"] = json.dumps(
            [{"url": "https://github.com/o/r/pull/7", "state": "OPEN", "labels": []}])
        self.write_responses()
        self.agent_commits({"hello.py": 'print("hello")\n'})
        result = self.gnocchi("finish", "42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Result: checks-passed", result.stdout)
        self.assertEqual(len(self.calls(("pr", "create"))), 1)
        edits = [c for c in self.calls(("pr", "edit"))]
        self.assertTrue(any("--body-file" in c["argv"] and "checks-passed" in c["stdin"] for c in edits))
        self.assertTrue(any("--add-label" in c["argv"] for c in edits))

    # --- clean ------------------------------------------------------------

    def test_clean_removes_worktree_branch_and_state(self):
        self.gnocchi("prepare", "42")
        result = self.gnocchi("clean", "42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.wt.exists())
        self.assertFalse((self.repo / ".gnocchi" / "builds" / "42").exists())
        self.assertNotIn("gnocchi/", self.git("branch", "--list"))


if __name__ == "__main__":
    unittest.main()
