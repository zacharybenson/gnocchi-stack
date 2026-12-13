"""The diff guard: which changed files a build may not touch (eng D7, D9; CEO D19).

A build must not be able to pass by changing how it's tested. So it refuses:
- protected paths (.github/, vendor/, skills/judge/, .gnocchi/, TASTE.md, .gnocchi.json)
- the files a check runs or reads: its `uses`, and any file its `run` or `script` names
- test runner config files (jest/vitest/pytest/tox/... config, conftest.py)
- the test parts of manifests: package.json scripts and test keys; in pyproject.toml and
  setup.cfg, any section that isn't a dependency table (a [tool.*] table can change how tests
  run); Makefile test targets, and its variables, includes and rules unless may_change names it
- any other dependency-manifest change, unless the brief's `may_change` names the file
- a lockfile change, unless its manifest is in `may_change`
- anything the brief's `forbid` list names

`guard()` returns a list of (reason, message). Empty means the diff is allowed.
"""
import fnmatch
import json
import posixpath
import re

from .brief import check_files

PROTECTED_PREFIXES = (".github/", "vendor/", "skills/judge/", ".gnocchi/")
PROTECTED_FILES = ("TASTE.md", ".gnocchi.json")
TEST_CONFIG_PATTERNS = (
    "jest.config.*", "jest.setup.*", "vitest.config.*", "vitest.workspace.*", "vitest.setup.*", "vite.config.*",
    "babel.config.*", ".babelrc*", ".swcrc", "setupTests.*", "pytest.ini", "tox.ini", "noxfile.py",
    ".mocharc*", "karma.conf.*", "playwright.config.*", "cypress.config.*", "conftest.py",
    ".nycrc*", ".c8rc*", "phpunit.xml*", ".rspec", "spec_helper.rb", "rails_helper.rb", ".pytest.ini",
)
PACKAGE_JSON_TEST_KEYS = ("scripts", "jest", "vitest", "mocha", "ava", "c8", "nyc", "babel", "browserslist",
                          "type", "imports", "exports", "main", "module")
PYPROJECT_DEPENDENCY_TABLES = ("project", "build-system", "dependency-groups", "tool.poetry.dependencies",
                               "tool.poetry.dev-dependencies", "tool.poetry.group", "tool.uv.sources")
SETUP_CFG_DEPENDENCY_SECTIONS = ("metadata", "options")
MAKEFILES = ("Makefile", "makefile", "GNUmakefile")
MAKE_TEST_TARGET = re.compile(r"^(test|tests|check|spec|ci)([-_:.].*)?$")
MANIFESTS = ("package.json", "pyproject.toml", "Pipfile", "Gemfile", "go.mod", "Cargo.toml",
             "composer.json", "setup.py", "setup.cfg")
LOCKFILES = {
    "package-lock.json": "package.json", "npm-shrinkwrap.json": "package.json", "yarn.lock": "package.json",
    "pnpm-lock.yaml": "package.json", "bun.lockb": "package.json", "bun.lock": "package.json",
    "poetry.lock": "pyproject.toml", "uv.lock": "pyproject.toml", "pdm.lock": "pyproject.toml",
    "Pipfile.lock": "Pipfile", "Gemfile.lock": "Gemfile", "go.sum": "go.mod", "Cargo.lock": "Cargo.toml",
    "composer.lock": "composer.json",
}


def _sections(text, header):
    """Split INI/TOML-ish text into {section name: lines}. Good enough to compare sections."""
    sections, current = {"": []}, ""
    for line in (text or "").splitlines():
        match = header.match(line)
        if match:
            current = match.group(1).strip().replace('"', "").replace("'", "")
            sections.setdefault(current, [])
            continue
        sections[current].append(line.rstrip())
    return sections


TOML_HEADER = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(#.*)?$")
INI_HEADER = re.compile(r"^\s*\[([^\]]+)\]\s*$")


def _changed_sections(before, after, header, is_test):
    a, b = _sections(before, header), _sections(after, header)
    names = set(a) | set(b)
    return sorted(n for n in names if is_test(n) and a.get(n) != b.get(n))


def _matches_table(name, prefixes):
    return any(name == p or name.startswith(p + ".") or name.startswith(p + ":") for p in prefixes)


def _make_targets(text):
    targets, current = {}, []
    rule = re.compile(r"^([^\s:#=][^:=]*?)\s*::?(?!=)(.*)$")
    for line in (text or "").splitlines():
        if line.startswith("\t"):
            for name in current:
                targets[name].append(line)
            continue
        match = rule.match(line)
        if match:
            current = match.group(1).split()
            for name in current:
                targets.setdefault(name, []).append(":" + match.group(2).strip())
        elif line.strip() and not line.lstrip().startswith("#"):
            current = []
    return targets


def _make_structure(text):
    """Every non-recipe line (variables, includes, rule headers, directives), ignoring blanks and comments."""
    return [line.rstrip() for line in (text or "").splitlines()
            if line.strip() and not line.startswith("\t") and not line.lstrip().startswith("#")]


def _json(text):
    try:
        data = json.loads(text) if text else {}
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _matches_forbid(path, pattern):
    """A glob, or a folder (ending in /) that covers everything inside it."""
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return fnmatch.fnmatch(path, pattern) or path.startswith(pattern.rstrip("/") + "/")


def _requirements(base):
    return fnmatch.fnmatch(base, "requirements*.txt") or fnmatch.fnmatch(base, "requirements*.in")


def guard(changed, read_base, read_head, brief):
    """`read_base(path)` / `read_head(path)` return the file's text, or None if it doesn't exist."""
    may_change = set(brief.get("may_change") or [])
    uses = check_files(brief)
    problems = []

    def needs_may_change(path, what):
        if path not in may_change:
            problems.append(("protected_path",
                             f"{path}: {what} changed, but the brief's may_change doesn't list it"))

    forbid = [f for f in brief.get("forbid") or [] if isinstance(f, str)]
    for path in sorted(set(changed)):
        base = posixpath.basename(path)
        folder = posixpath.dirname(path)
        if any(_matches_forbid(path, f) for f in forbid):
            problems.append(("protected_path", f"{path}: the brief forbids changing this"))
        elif path in uses:
            problems.append(("test_config_changed", f"{path}: a check runs or reads this file, so the build may not change it"))
        elif path.startswith(PROTECTED_PREFIXES) or path in PROTECTED_FILES:
            problems.append(("protected_path", f"{path}: protected path"))
        elif any(fnmatch.fnmatch(base, pat) for pat in TEST_CONFIG_PATTERNS):
            problems.append(("test_config_changed", f"{path}: test runner config"))
        elif base == "package.json":
            before, after = _json(read_base(path)), _json(read_head(path))
            if before is None or after is None:
                needs_may_change(path, "package.json (not valid JSON on one side)")
                continue
            keys = [k for k in PACKAGE_JSON_TEST_KEYS if before.get(k) != after.get(k)]
            if keys:
                problems.append(("test_config_changed", f"{path}: changed {', '.join(keys)}"))
            elif before != after:
                needs_may_change(path, "dependency manifest")
        elif base == "pyproject.toml":
            tables = _changed_sections(read_base(path), read_head(path), TOML_HEADER,
                                       lambda n: not _matches_table(n, PYPROJECT_DEPENDENCY_TABLES))
            if tables:
                names = ", ".join(f"[{t}]" if t else "top-level keys" for t in tables)
                problems.append(("test_config_changed", f"{path}: changed {names} (only dependency tables may change)"))
            else:
                needs_may_change(path, "dependency manifest")
        elif base == "setup.cfg":
            sections = _changed_sections(read_base(path), read_head(path), INI_HEADER,
                                         lambda n: not _matches_table(n, SETUP_CFG_DEPENDENCY_SECTIONS))
            if sections:
                names = ", ".join(f"[{t}]" if t else "top-level lines" for t in sections)
                problems.append(("test_config_changed", f"{path}: changed {names} (only dependency sections may change)"))
            else:
                needs_may_change(path, "dependency manifest")
        elif base in MAKEFILES:
            before, after = _make_targets(read_base(path)), _make_targets(read_head(path))
            names = sorted(n for n in set(before) | set(after)
                           if MAKE_TEST_TARGET.match(n) and before.get(n) != after.get(n))
            if names:
                problems.append(("test_config_changed", f"{path}: changed test target(s) {', '.join(names)}"))
            elif _make_structure(read_base(path)) != _make_structure(read_head(path)) and path not in may_change:
                problems.append(("test_config_changed",
                                 f"{path}: changed variables, includes or rules (a test target could depend on "
                                 f"them); allowed only if the brief's may_change lists {path}"))
        elif base in MANIFESTS or _requirements(base):
            needs_may_change(path, "dependency manifest")
        elif base in LOCKFILES:
            manifest = posixpath.join(folder, LOCKFILES[base]) if folder else LOCKFILES[base]
            if manifest not in may_change:
                problems.append(("protected_path",
                                 f"{path}: lockfile changed, but its manifest {manifest} isn't in may_change"))
    return problems
