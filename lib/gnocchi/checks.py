"""Run a brief's setup command and checks in a fresh shell.

Commands come from the approved brief, never from the code under test. They get a
short list of environment variables (no tokens from the environment), an empty gh
config folder (so `gh` isn't logged in), stdin closed, and a timeout that kills the
whole process group. This is not a sandbox: they run as you, with your files.
"""
import os
import re
import signal
import subprocess
import tempfile

SAFE_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "SHELL", "TERM")
DEFAULT_TIMEOUT = 300
SETUP_TIMEOUT = 1800


def clean_env(gh_config_dir):
    env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
    env["GH_CONFIG_DIR"] = gh_config_dir
    return env


def run_shell(command, cwd, timeout):
    """Return (exit_code, stdout, stderr, timed_out). exit_code is None on timeout."""
    with tempfile.TemporaryDirectory(prefix="gnocchi-run-") as tmp:
        gh_config_dir = os.path.join(tmp, "gh")
        os.mkdir(gh_config_dir)
        with open(os.path.join(tmp, "out"), "w+") as out, open(os.path.join(tmp, "err"), "w+") as err:
            proc = subprocess.Popen(["bash", "-c", command], cwd=cwd, env=clean_env(gh_config_dir),
                                    stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
            try:
                code, timed_out = proc.wait(timeout=timeout), False
            except subprocess.TimeoutExpired:
                code, timed_out = None, True
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # also ends anything it left running in the background
            except ProcessLookupError:
                pass
            proc.wait()
            out.seek(0)
            err.seek(0)
            return code, out.read(), err.read(), timed_out


def passes(pass_when, code, stdout):
    (key, value), = pass_when.items()
    if key == "exit":
        return code == value
    if code is None:
        return False
    if key == "stdout_contains":
        return value in stdout
    return re.search(value, stdout) is not None


def run_check(check, cwd):
    command = check.get("run") or check.get("script")
    code, out, err, timed_out = run_shell(command, cwd, check.get("timeout_s", DEFAULT_TIMEOUT))
    return {
        "id": check["id"],
        "passed": (not timed_out) and passes(check["pass_when"], code, out),
        "exit": code,
        "timed_out": timed_out,
        "log": f"$ {command}\n--- stdout\n{out}\n--- stderr\n{err}\n--- exit {code}{' (timed out)' if timed_out else ''}\n",
    }


def run_setup(command, cwd):
    """Return (ok, log). No command means nothing to do, which counts as success."""
    if not command:
        return True, "(no setup command)\n"
    code, out, err, timed_out = run_shell(command, cwd, SETUP_TIMEOUT)
    ok = code == 0 and not timed_out
    return ok, f"$ {command}\n--- stdout\n{out}\n--- stderr\n{err}\n--- exit {code}{' (timed out)' if timed_out else ''}\n"
