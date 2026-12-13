"""Brief parsing, validation and fingerprinting.

The field list lives in brief.schema.json (the single source of truth). The
conditional rules that a field list can't express live in `_check_rules`, each
covered by a unit test.
"""
import hashlib
import json
import re
from pathlib import Path

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "brief.schema.json"
BRIEF_ID_RE = re.compile(r'("brief_id"\s*:\s*)"[^"]*"')
FENCE_RE = re.compile(r"```json[ \t]*\n(.*?)\n```", re.DOTALL)
PASS_WHEN_KEYS = ("exit", "stdout_contains", "stdout_matches")
BUILDABLE = ("BUILD", "SHRINK")


class BriefError(ValueError):
    """A brief that can't be read at all (not JSON, no fenced block, not an object)."""


def load_schema(path=SCHEMA_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def extract_block(text):
    """Return the brief's JSON text: the first ```json block if present, else the whole text."""
    match = FENCE_RE.search(text)
    block = match.group(1) if match else text
    return block.replace("\r\n", "\n").strip()


def replace_block(text, new_block):
    """Put new_block where the brief's JSON was: inside the first ```json fence, or the whole text."""
    match = FENCE_RE.search(text)
    if not match:
        return new_block + "\n"
    return text[:match.start(1)] + new_block + text[match.end(1):]


def parse(block):
    try:
        data = json.loads(block)
    except json.JSONDecodeError as exc:
        raise BriefError(f"brief is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise BriefError("brief must be a JSON object")
    return data


def compute_id(block):
    """SHA-256 of the block text with LF line endings, UTF-8, and the brief_id value blanked."""
    normalized = block.replace("\r\n", "\n").strip()
    if not BRIEF_ID_RE.search(normalized):
        raise BriefError('brief has no "brief_id" field')
    blanked = BRIEF_ID_RE.sub(r'\1""', normalized, count=1)
    return hashlib.sha256(blanked.encode("utf-8")).hexdigest()


def render(data):
    """The canonical pretty-printed text gnocchi writes and posts."""
    return json.dumps(data, indent=2, ensure_ascii=False)


def stamp(data):
    """Return canonical text with brief_id filled in."""
    draft = dict(data)
    draft["brief_id"] = ""
    text = render(draft)
    draft["brief_id"] = compute_id(text)
    return render(draft)


def _type_ok(value, type_name):
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "object":
        return isinstance(value, dict)
    if type_name.startswith("list[") and type_name.endswith("]"):
        inner = type_name[5:-1]
        return isinstance(value, list) and all(_type_ok(v, inner) for v in value)
    raise ValueError(f"unknown schema type {type_name!r}")


def _check_fields(data, spec, where, errors):
    for name, rule in spec.items():
        if name not in data:
            if rule.get("required"):
                errors.append(f"{where}missing required field '{name}'")
            continue
        value = data[name]
        if not _type_ok(value, rule["type"]):
            errors.append(f"{where}field '{name}' must be {rule['type']}")
            continue
        if "enum" in rule and value not in rule["enum"]:
            errors.append(f"{where}field '{name}' must be one of {rule['enum']}")
    for name in data:
        if name not in spec:
            errors.append(f"{where}unknown field '{name}'")


def _list(value):
    """The value if it's a list, else empty: a wrong type is reported by _check_fields, not crashed on."""
    return value if isinstance(value, list) else []


def _bad_path(path):
    return path.startswith("/") or ".." in Path(path).parts


def _check_rules(data, errors):
    verdict = data.get("verdict")
    checks = data.get("checks")
    if verdict in BUILDABLE:
        for name in ("goal", "out_of_scope"):
            if not data.get(name):
                errors.append(f"{verdict} briefs need '{name}'")
        if not isinstance(checks, list) or not 1 <= len(checks) <= 10:
            errors.append(f"{verdict} briefs need 1 to 10 checks")
    elif verdict in ("NOT_YET", "NO"):
        if checks:
            errors.append(f"{verdict} briefs must not have checks")
        if data.get("may_change"):
            errors.append(f"{verdict} briefs must not have may_change")
    if verdict in ("SHRINK", "NOT_YET", "NO") and not data.get("reason"):
        errors.append(f"{verdict} briefs need 'reason'")
    if verdict == "NOT_YET" and not data.get("revisit_when"):
        errors.append("NOT_YET briefs need 'revisit_when'")
    for name in ("uses", "files_hint", "may_change"):
        for path in _list(data.get(name)):
            if isinstance(path, str) and _bad_path(path):
                errors.append(f"path '{path}' in '{name}' must be relative to the repo root without '..'")
    if len(_list(data.get("related"))) > 3:
        errors.append("'related' has at most 3 entries")


def _check_checks(data, schema, errors):
    seen = set()
    for i, check in enumerate(_list(data.get("checks"))):
        where = f"check #{i + 1}: "
        if not isinstance(check, dict):
            errors.append(f"{where}must be an object")
            continue
        _check_fields(check, schema["check_fields"], where, errors)
        has_run, has_script = "run" in check, "script" in check
        if has_run == has_script:
            errors.append(f"{where}needs exactly one of 'run' or 'script'")
        pass_when = check.get("pass_when")
        if isinstance(pass_when, dict):
            keys = [k for k in pass_when if k in PASS_WHEN_KEYS]
            if len(pass_when) != 1 or len(keys) != 1:
                errors.append(f"{where}pass_when needs exactly one of {list(PASS_WHEN_KEYS)}")
            elif keys[0] == "exit" and not _type_ok(pass_when["exit"], "integer"):
                errors.append(f"{where}pass_when.exit must be an integer")
            elif keys[0] != "exit" and not isinstance(pass_when[keys[0]], str):
                errors.append(f"{where}pass_when.{keys[0]} must be a string")
            elif keys[0] == "stdout_matches":
                try:
                    re.compile(pass_when["stdout_matches"])
                except re.error as exc:
                    errors.append(f"{where}pass_when.stdout_matches is not a valid regex: {exc}")
        for path in _list(check.get("uses")):
            if isinstance(path, str) and _bad_path(path):
                errors.append(f"{where}path '{path}' in 'uses' must be relative without '..'")
        check_id = check.get("id")
        if not isinstance(check_id, str):
            continue
        if check_id in seen:
            errors.append(f"{where}duplicate id '{check_id}'")
        seen.add(check_id)


def validate(data, schema=None, block=None):
    """Return a list of human-readable problems; empty means the brief is valid.

    When `block` (the posted text) is given and brief_id is non-empty, the
    fingerprint is re-checked against it.
    """
    schema = schema or load_schema()
    errors = []
    _check_fields(data, schema["fields"], "", errors)
    _check_rules(data, errors)
    _check_checks(data, schema, errors)
    if block is not None and data.get("brief_id"):
        if compute_id(block) != data["brief_id"]:
            errors.append("brief_id doesn't match the brief's contents (edited after stamping?)")
    return errors
