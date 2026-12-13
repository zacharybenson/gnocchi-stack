import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

from gnocchi import ghguard  # noqa: E402


class GithubWriteTests(unittest.TestCase):
    def test_writes_are_found(self):
        for command in ("gh issue comment 4 --body hi", "cd x && gh pr merge 3", "gh label create approved",
                        "gh issue edit 42 --add-label approved", 'bash -c "gh pr create --fill"',
                        "gh api repos/o/r/issues/4/comments -f body=x", "gh api -X DELETE repos/o/r",
                        "gh api graphql -f query='mutation { addComment }'",
                        "gh -R owner/repo issue comment 42 -b hi", "gh --repo o/r pr create --fill",
                        "gh --repo=o/r label create x", "gh -R o/r api repos/o/r/issues/1/comments -f body=x"):
            self.assertIsNotNone(ghguard.github_write(command), command)

    def test_reads_and_gnocchi_are_allowed(self):
        for command in ("gh issue view 4 --json labels", "gh issue list --label declined", "gh pr list --head x",
                        "gh api user --jq .login", "gh api repos/o/r/issues/4/timeline --paginate",
                        "gh api graphql -F n=1 -f query='query { repository { name } }'",
                        "gnocchi post .gnocchi/verdicts/4.json --approve ab12cd34", "gnocchi finish 4",
                        "git push", "echo 'high issue comment'"):
            self.assertIsNone(ghguard.github_write(command), command)


class HookTests(unittest.TestCase):
    def run_hook(self, cwd, command):
        event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}
        return subprocess.run([sys.executable, str(ROOT / "bin" / "gnocchi-gh-guard")],
                              input=json.dumps(event), capture_output=True, text=True)

    def test_blocks_only_in_repos_set_up_for_gnocchi(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".git").mkdir()
            (repo / "src").mkdir()
            self.assertEqual(self.run_hook(repo / "src", "gh issue comment 1 -b x").returncode, 0)
            (repo / "TASTE.md").write_text("taste\n")
            blocked = self.run_hook(repo / "src", "gh issue comment 1 -b x")
            self.assertEqual(blocked.returncode, 2)
            self.assertIn("gh issue comment", blocked.stderr)
            self.assertEqual(self.run_hook(repo, "gh issue view 1").returncode, 0)

    def test_bad_input_is_allowed_not_crashed(self):
        self.assertEqual(ghguard.main(io.StringIO("not json")), 0)


if __name__ == "__main__":
    unittest.main()
