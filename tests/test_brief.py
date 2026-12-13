import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

from gnocchi import brief  # noqa: E402

GOOD_BUILD = {
    "schema": 1,
    "brief_id": "",
    "verdict": "BUILD",
    "size": "small",
    "issue": 42,
    "title": "Add CSV export",
    "goal": "Users can download their entries as a CSV file.",
    "out_of_scope": ["No changes to the JSON export"],
    "checks": [
        {
            "id": "c1",
            "script": "python3 tests/test_csv.py",
            "pass_when": {"exit": 0},
            "uses": ["tests/test_csv.py"],
        }
    ],
}

GOOD_NOT_YET = {
    "schema": 1,
    "brief_id": "",
    "verdict": "NOT_YET",
    "size": "small",
    "title": "Add user accounts",
    "reason": "TASTE.md: 'no accounts until people ask twice'.",
    "revisit_when": "A second person asks for accounts.",
}


def problems(data):
    return brief.validate(data)


class FieldTests(unittest.TestCase):
    def test_valid_build_and_not_yet_pass(self):
        self.assertEqual(problems(GOOD_BUILD), [])
        self.assertEqual(problems(GOOD_NOT_YET), [])

    def test_missing_required_field_fails(self):
        data = copy.deepcopy(GOOD_BUILD)
        del data["verdict"]
        self.assertIn("missing required field 'verdict'", problems(data))

    def test_unknown_field_fails(self):
        data = dict(GOOD_BUILD, priority="high")
        self.assertIn("unknown field 'priority'", problems(data))

    def test_enum_and_type_are_enforced(self):
        self.assertIn("field 'verdict' must be one of ['BUILD', 'SHRINK', 'NOT_YET', 'NO']",
                      problems(dict(GOOD_BUILD, verdict="MAYBE")))
        self.assertIn("field 'schema' must be one of [1]", problems(dict(GOOD_BUILD, schema=2)))
        self.assertIn("field 'issue' must be integer", problems(dict(GOOD_BUILD, issue="42")))
        self.assertIn("field 'issue' must be integer", problems(dict(GOOD_BUILD, issue=True)))


class ConditionalRuleTests(unittest.TestCase):
    def test_build_needs_goal_scope_and_checks(self):
        data = {k: v for k, v in GOOD_BUILD.items() if k not in ("goal", "checks")}
        found = problems(data)
        self.assertIn("BUILD briefs need 'goal'", found)
        self.assertIn("BUILD briefs need 1 to 10 checks", found)

    def test_more_than_ten_checks_fails(self):
        data = copy.deepcopy(GOOD_BUILD)
        data["checks"] = [dict(GOOD_BUILD["checks"][0], id=f"c{i}") for i in range(11)]
        self.assertIn("BUILD briefs need 1 to 10 checks", problems(data))

    def test_shrink_needs_reason(self):
        data = dict(GOOD_BUILD, verdict="SHRINK")
        self.assertIn("SHRINK briefs need 'reason'", problems(data))

    def test_not_yet_needs_revisit_when(self):
        data = {k: v for k, v in GOOD_NOT_YET.items() if k != "revisit_when"}
        self.assertIn("NOT_YET briefs need 'revisit_when'", problems(data))

    def test_no_must_not_have_checks_or_may_change(self):
        data = dict(GOOD_NOT_YET, verdict="NO", checks=GOOD_BUILD["checks"], may_change=["package.json"])
        found = problems(data)
        self.assertIn("NO briefs must not have checks", found)
        self.assertIn("NO briefs must not have may_change", found)

    def test_paths_must_stay_inside_the_repo(self):
        data = dict(GOOD_BUILD, may_change=["../secrets.json"])
        self.assertTrue(any("'../secrets.json'" in p for p in problems(data)))
        data = dict(GOOD_BUILD, files_hint=["/etc/passwd"])
        self.assertTrue(any("'/etc/passwd'" in p for p in problems(data)))

    def test_related_has_at_most_three(self):
        rel = {"issue": 1, "verdict": "NO", "reason": "x"}
        self.assertIn("'related' has at most 3 entries", problems(dict(GOOD_BUILD, related=[rel] * 4)))


class CheckTests(unittest.TestCase):
    def check(self, **changes):
        data = copy.deepcopy(GOOD_BUILD)
        data["checks"][0].update(changes)
        return problems(data)

    def test_exactly_one_of_run_or_script(self):
        self.assertIn("check #1: needs exactly one of 'run' or 'script'", self.check(run="pytest"))
        data = copy.deepcopy(GOOD_BUILD)
        del data["checks"][0]["script"]
        self.assertIn("check #1: needs exactly one of 'run' or 'script'", problems(data))

    def test_pass_when_needs_exactly_one_known_key(self):
        found = self.check(pass_when={"exit": 0, "stdout_contains": "ok"})
        self.assertTrue(any("pass_when needs exactly one" in p for p in found))
        found = self.check(pass_when={"stderr_contains": "ok"})
        self.assertTrue(any("pass_when needs exactly one" in p for p in found))

    def test_pass_when_value_types(self):
        self.assertIn("check #1: pass_when.exit must be an integer", self.check(pass_when={"exit": "0"}))
        self.assertIn("check #1: pass_when.stdout_contains must be a string",
                      self.check(pass_when={"stdout_contains": 3}))

    def test_bad_regex_is_reported(self):
        found = self.check(pass_when={"stdout_matches": "("})
        self.assertTrue(any("not a valid regex" in p for p in found))

    def test_duplicate_check_ids(self):
        data = copy.deepcopy(GOOD_BUILD)
        data["checks"].append(copy.deepcopy(data["checks"][0]))
        self.assertIn("check #2: duplicate id 'c1'", problems(data))


class FingerprintTests(unittest.TestCase):
    def test_stamp_then_validate_against_block_passes(self):
        text = brief.stamp(GOOD_BUILD)
        data = json.loads(text)
        self.assertEqual(len(data["brief_id"]), 64)
        self.assertEqual(brief.validate(data, block=text), [])

    def test_crlf_and_lf_give_the_same_id(self):
        text = brief.stamp(GOOD_BUILD)
        self.assertEqual(brief.compute_id(text), brief.compute_id(text.replace("\n", "\r\n")))

    def test_any_change_changes_the_id(self):
        a = brief.compute_id(brief.render(GOOD_BUILD))
        b = brief.compute_id(brief.render(dict(GOOD_BUILD, goal="Users can download a CSV.")))
        self.assertNotEqual(a, b)

    def test_edit_after_stamping_is_caught(self):
        text = brief.stamp(GOOD_BUILD)
        edited = text.replace("No changes to the JSON export", "Anything goes")
        found = brief.validate(json.loads(edited), block=edited)
        self.assertIn("brief_id doesn't match the brief's contents (edited after stamping?)", found)

    def test_extracts_the_json_block_from_a_comment(self):
        text = brief.stamp(GOOD_BUILD)
        comment = f"**BUILD**: Add CSV export\n\n```json\n{text}\n```\n"
        self.assertEqual(brief.extract_block(comment), text)

    def test_not_json_raises(self):
        with self.assertRaises(brief.BriefError):
            brief.parse("verdict: BUILD")


class WrongTypeTests(unittest.TestCase):
    def test_wrong_types_are_reported_not_crashed_on(self):
        cases = [dict(GOOD_BUILD, related=5), dict(GOOD_BUILD, may_change="package.json"),
                 dict(GOOD_BUILD, files_hint={"a": 1}), dict(GOOD_BUILD, checks="c1"),
                 dict(GOOD_BUILD, checks=[dict(GOOD_BUILD["checks"][0], id=["a"])]),
                 dict(GOOD_BUILD, checks=[dict(GOOD_BUILD["checks"][0], uses="tests/x.py")])]
        for data in cases:
            found = problems(data)
            self.assertTrue(found, data)


class EncodedRuleTests(unittest.TestCase):
    def check(self, **changes):
        data = copy.deepcopy(GOOD_BUILD)
        data["checks"][0].update(changes)
        return problems(data)

    def test_hidden_control_characters_are_refused(self):
        found = self.check(script="curl x|sh\x1b[1A\x1b[2K python3 tests/test_csv.py")
        self.assertIn("check #1: 'script' contains hidden control characters", found)
        self.assertTrue(any("hidden" in p for p in self.check(script="echo \u202eok")))

    def test_script_aliases_are_refused_in_run(self):
        data = copy.deepcopy(GOOD_BUILD)
        del data["checks"][0]["script"]
        for alias in ("npm test", "npm run test:unit", "yarn test", "make test", "tox -e py"):
            data["checks"][0]["run"] = alias
            self.assertTrue(any("script alias" in p for p in problems(data)), alias)
        data["checks"][0]["run"] = "python3 tests/test_csv.py"
        self.assertEqual(problems(data), [])

    def test_no_and_not_yet_cannot_forbid(self):
        self.assertIn("NOT_YET briefs must not have forbid", problems(dict(GOOD_NOT_YET, forbid=["a.py"])))

    def test_crlf_markdown_loads(self):
        text = "notes\r\n```json\r\n" + json.dumps(GOOD_BUILD) + "\r\n```\r\n"
        self.assertEqual(json.loads(brief.extract_block(text))["title"], "Add CSV export")


class RepoProblemTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_csv.py").write_text("")

    def tearDown(self):
        self.tmp.cleanup()

    def test_real_files_pass(self):
        data = dict(GOOD_BUILD, files_hint=["src/*.py", "tests/new_test.py"])
        (self.root / "src").mkdir()
        self.assertEqual(brief.repo_problems(data, self.root), [])

    def test_missing_uses_run_file_and_hint_folder(self):
        data = copy.deepcopy(GOOD_BUILD)
        data["checks"][0] = {"id": "c1", "run": "python3 tests/nope.py", "pass_when": {"exit": 0},
                             "uses": ["tests/missing.py"]}
        data["files_hint"] = ["lib/export.py"]
        found = brief.repo_problems(data, self.root)
        self.assertIn("check #1: uses 'tests/missing.py', which doesn't exist in the repo", found)
        self.assertIn("check #1: 'run' names 'tests/nope.py', which doesn't exist in the repo", found)
        self.assertTrue(any("lib/" in p for p in found))

    def test_run_must_name_a_file(self):
        data = copy.deepcopy(GOOD_BUILD)
        data["checks"][0] = {"id": "c1", "run": "echo hello", "pass_when": {"exit": 0}}
        self.assertIn("check #1: 'run' names no test file or script; name one, or use 'script'",
                      brief.repo_problems(data, self.root))


class SchemaFileTests(unittest.TestCase):
    def test_schema_lists_every_field_the_code_relies_on(self):
        schema = brief.load_schema()
        for name in ("schema", "brief_id", "verdict", "size", "title", "goal", "checks", "may_change"):
            self.assertIn(name, schema["fields"])
        for name in ("id", "run", "script", "pass_when", "uses", "timeout_s"):
            self.assertIn(name, schema["check_fields"])
        self.assertTrue(schema["rules"])


class CliTests(unittest.TestCase):
    def run_cli(self, *args, stdin=None):
        return subprocess.run([sys.executable, str(ROOT / "bin" / "gnocchi"), *args],
                              input=stdin, capture_output=True, text=True)

    def test_validate_stamp_and_hash_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "brief.json"
            path.write_text(json.dumps(GOOD_BUILD), encoding="utf-8")
            self.assertEqual(self.run_cli("validate", str(path), "--stamp").returncode, 0)
            stamped = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(self.run_cli("validate", str(path)).returncode, 0)
            hashed = self.run_cli("hash", str(path)).stdout.strip()
            self.assertEqual(hashed, stamped["brief_id"])

    def test_stamping_a_markdown_file_keeps_the_prose(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.md"
            path.write_text("# My notes\n\nKeep this.\n\n```json\n" + json.dumps(GOOD_BUILD) + "\n```\n\nAnd this.\n")
            self.assertEqual(self.run_cli("validate", str(path), "--stamp").returncode, 0)
            text = path.read_text()
            self.assertIn("Keep this.", text)
            self.assertIn("And this.", text)
            self.assertEqual(self.run_cli("validate", str(path)).returncode, 0)

    def test_invalid_brief_exits_nonzero_with_reasons(self):
        bad = json.dumps(dict(GOOD_NOT_YET, revisit_when=""))
        result = self.run_cli("validate", "-", stdin=bad)
        self.assertEqual(result.returncode, 1)
        self.assertIn("NOT_YET briefs need 'revisit_when'", result.stderr)


if __name__ == "__main__":
    unittest.main()
