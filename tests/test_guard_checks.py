import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

from gnocchi import checks, guard  # noqa: E402

BRIEF = {"checks": [{"id": "c1", "run": "bash t.sh", "pass_when": {"exit": 0}, "uses": ["tests/t.sh"]}]}


def run_guard(changes, brief=BRIEF):
    """changes: {path: (before, after)}"""
    return guard.guard(list(changes), lambda p: changes[p][0], lambda p: changes[p][1], brief)


def reasons(changes, brief=BRIEF):
    return [r for r, _ in run_guard(changes, brief)]


class GuardTests(unittest.TestCase):
    def test_ordinary_source_change_is_allowed(self):
        self.assertEqual(run_guard({"src/app.py": ("a", "b"), "tests/test_new.py": (None, "x")}), [])

    def test_protected_paths(self):
        for path in (".github/workflows/ci.yml", "vendor/pstack/x.md", "skills/judge/SKILL.md",
                     "TASTE.md", ".gnocchi.json", ".gnocchi/verdicts/1.json"):
            self.assertEqual(reasons({path: ("a", "b")}), ["protected_path"], path)

    def test_check_files_are_protected_even_if_deleted(self):
        self.assertEqual(reasons({"tests/t.sh": ("x", None)}), ["test_config_changed"])

    def test_test_runner_config(self):
        for path in ("jest.config.js", "web/vitest.config.ts", "pytest.ini", "tests/conftest.py", ".mocharc.json"):
            self.assertEqual(reasons({path: ("a", "b")}), ["test_config_changed"], path)

    def test_package_json_scripts_vs_dependencies(self):
        before = json.dumps({"scripts": {"test": "jest"}, "dependencies": {}})
        rigged = json.dumps({"scripts": {"test": "true"}, "dependencies": {}})
        added = json.dumps({"scripts": {"test": "jest"}, "dependencies": {"csv": "1"}})
        self.assertEqual(reasons({"package.json": (before, rigged)}), ["test_config_changed"])
        self.assertEqual(reasons({"package.json": (before, added)}), ["protected_path"])
        allowed = dict(BRIEF, may_change=["package.json"])
        self.assertEqual(reasons({"package.json": (before, added)}, allowed), [])
        self.assertEqual(reasons({"package.json": (before, rigged)}, allowed), ["test_config_changed"])

    def test_lockfile_follows_its_manifest(self):
        self.assertEqual(reasons({"package-lock.json": ("a", "b")}), ["protected_path"])
        self.assertEqual(reasons({"package-lock.json": ("a", "b")}, dict(BRIEF, may_change=["package.json"])), [])
        self.assertEqual(reasons({"web/yarn.lock": ("a", "b")}, dict(BRIEF, may_change=["package.json"])),
                         ["protected_path"])

    def test_pyproject_test_tables(self):
        before = '[project]\ndependencies = []\n\n[tool.pytest.ini_options]\naddopts = "-q"\n'
        rigged = '[project]\ndependencies = []\n\n[tool.pytest.ini_options]\naddopts = "-k nothing"\n'
        dep = '[project]\ndependencies = ["requests"]\n\n[tool.pytest.ini_options]\naddopts = "-q"\n'
        self.assertEqual(reasons({"pyproject.toml": (before, rigged)}), ["test_config_changed"])
        self.assertEqual(reasons({"pyproject.toml": (before, dep)}), ["protected_path"])
        self.assertEqual(reasons({"pyproject.toml": (before, dep)}, dict(BRIEF, may_change=["pyproject.toml"])), [])

    def test_makefile_only_test_targets_are_protected(self):
        before = "build:\n\tcc main.c\n\ntest: build\n\t./run_tests\n"
        build_changed = "build:\n\tcc -O2 main.c\n\ntest: build\n\t./run_tests\n"
        test_changed = "build:\n\tcc main.c\n\ntest: build\n\ttrue\n"
        self.assertEqual(reasons({"Makefile": (before, build_changed)}), [])
        self.assertEqual(reasons({"Makefile": (before, test_changed)}), ["test_config_changed"])

    def test_makefile_variables_and_includes_count_as_test_config(self):
        before = "PYTEST = pytest\n\ntest:\n\t$(PYTEST) tests/\n"
        rigged = "PYTEST = true\n\ntest:\n\t$(PYTEST) tests/\n"
        included = "include rig.mk\nPYTEST = pytest\n\ntest:\n\t$(PYTEST) tests/\n"
        self.assertEqual(reasons({"Makefile": (before, rigged)}), ["test_config_changed"])
        self.assertEqual(reasons({"Makefile": (before, included)}), ["test_config_changed"])
        self.assertEqual(reasons({"Makefile": (before, rigged)}, dict(BRIEF, may_change=["Makefile"])), [])

    def test_vite_and_babel_config_are_test_config(self):
        for path in ("vite.config.ts", "babel.config.js", ".babelrc", "web/jest.setup.js"):
            self.assertEqual(reasons({path: ("a", "b")}), ["test_config_changed"], path)

    def test_pyproject_tool_tables_and_dotted_keys_under_may_change(self):
        allowed = dict(BRIEF, may_change=["pyproject.toml"])
        before = '[project]\ndependencies = []\n\n[tool]\npytest.ini_options = {addopts = "-q"}\n'
        inline = '[project]\ndependencies = []\n\n[tool]\npytest.ini_options = {addopts = "-k none"}\n'
        self.assertEqual(reasons({"pyproject.toml": (before, inline)}, allowed), ["test_config_changed"])
        top = 'tool.pytest.ini_options.addopts = "-k none"\n[project]\ndependencies = []\n'
        self.assertEqual(reasons({"pyproject.toml": ('[project]\ndependencies = []\n', top)}, allowed),
                         ["test_config_changed"])

    def test_forbid_globs_and_folders(self):
        brief = dict(BRIEF, forbid=["src/export_json.py", "legacy/", "docs/*.md"])
        self.assertEqual(reasons({"src/export_json.py": ("a", "b")}, brief), ["protected_path"])
        self.assertEqual(reasons({"legacy/x/y.py": ("a", "b")}, brief), ["protected_path"])
        self.assertEqual(reasons({"docs/a.md": ("a", "b")}, brief), ["protected_path"])
        self.assertEqual(reasons({"src/export_csv.py": ("a", "b")}, brief), [])

    def test_files_named_by_run_or_script_are_protected_without_uses(self):
        brief = {"checks": [{"id": "c1", "run": "pytest tests/test_export.py", "pass_when": {"exit": 0}},
                            {"id": "c2", "script": "python3 tools/verify.py\necho done", "pass_when": {"exit": 0}}]}
        self.assertEqual(reasons({"tests/test_export.py": ("a", "b")}, brief), ["test_config_changed"])
        self.assertEqual(reasons({"tools/verify.py": ("a", "b")}, brief), ["test_config_changed"])
        self.assertEqual(reasons({"src/export.py": ("a", "b")}, brief), [])

    def test_babel_key_and_dot_pytest_ini(self):
        allowed = dict(BRIEF, may_change=["package.json"])
        before = json.dumps({"dependencies": {}, "babel": {"presets": ["env"]}})
        after = json.dumps({"dependencies": {}, "babel": {"plugins": ["strip-everything"]}})
        self.assertEqual(reasons({"package.json": (before, after)}, allowed), ["test_config_changed"])
        self.assertEqual(reasons({".pytest.ini": (None, "[pytest]\naddopts = -k nothing\n")}),
                         ["test_config_changed"])

    def test_other_manifests_need_may_change(self):
        self.assertEqual(reasons({"requirements-dev.txt": ("a", "b")}), ["protected_path"])
        self.assertEqual(reasons({"go.mod": ("a", "b")}), ["protected_path"])


class CheckRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, command, pass_when, **extra):
        return checks.run_check(dict(id="c", script=command, pass_when=pass_when, **extra), self.cwd)

    def test_pass_when_variants(self):
        self.assertTrue(self.check("exit 3", {"exit": 3})["passed"])
        self.assertFalse(self.check("exit 1", {"exit": 0})["passed"])
        self.assertTrue(self.check("echo id,date,amount", {"stdout_contains": "id,date"})["passed"])
        self.assertTrue(self.check("echo v1.2.3", {"stdout_matches": r"v\d+\.\d+"})["passed"])
        self.assertFalse(self.check("echo nope >&2", {"stdout_contains": "nope"})["passed"])

    def test_tokens_are_not_passed_to_checks(self):
        os.environ["GH_TOKEN"] = "secret-value"
        try:
            result = self.check('echo "[${GH_TOKEN:-}]"', {"stdout_contains": "[]"})
        finally:
            del os.environ["GH_TOKEN"]
        self.assertTrue(result["passed"])

    def test_timeout_fails_and_kills_children(self):
        start = time.time()
        result = self.check("sleep 30 & sleep 30", {"exit": 0}, timeout_s=1)
        self.assertTrue(result["timed_out"])
        self.assertFalse(result["passed"])
        self.assertLess(time.time() - start, 10)

    def test_checks_cannot_use_your_gh_login(self):
        result = self.check('test -d "$GH_CONFIG_DIR" && [ -z "$(ls -A "$GH_CONFIG_DIR")" ] && echo empty',
                            {"stdout_contains": "empty"})
        self.assertTrue(result["passed"], result["log"])

    def test_background_process_does_not_turn_success_into_a_timeout(self):
        start = time.time()
        result = self.check("sleep 30 & echo ok", {"stdout_contains": "ok"}, timeout_s=10)
        self.assertTrue(result["passed"], result["log"])
        self.assertLess(time.time() - start, 5)

    def test_setup(self):
        self.assertEqual(checks.run_setup(None, self.cwd)[0], True)
        self.assertEqual(checks.run_setup("exit 2", self.cwd)[0], False)


if __name__ == "__main__":
    unittest.main()
