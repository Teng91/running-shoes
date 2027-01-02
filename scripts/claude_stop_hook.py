"""Run deterministic repository checks before Claude Code finishes a changed turn.

The hook reads Claude's hook event from stdin, runs the same checks as the
repository harness, and returns a blocking JSON decision when a check fails. No
prompt, diff, source file, or test output is sent to a service. The harness's
dependency audits need network access: they send the locked package names and
versions to PyPI and the npm registry.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, "") and str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from scripts.browser_runner import stop_process_tree
    from scripts.runtime_support import browser_probe, installed_signal_handlers
    from scripts.task import TEST_SECRET_KEY, project_python
except Exception as error:
    if __name__ != "__main__":
        raise
    # The turn may have broken these modules: only exit code 2 blocks it, a traceback (exit 1) does not.
    print(f"Claude Stop hook could not load the repository harness: {error!r}", file=sys.stderr)
    raise SystemExit(2) from error

CACHE_ROOT = ROOT / ".claude" / ".hook-cache"
MAX_REASON_CHARS = 8_000

# Every frontend source or generated output can move the layout (SPEC-053 module inventory).
LAYOUT_PREFIXES = ("frontend/templates/", "frontend/css/", "frontend/runtime/")
LAYOUT_FILES = {"frontend/assets.json", "unit_tests/frontend_layout.cjs"}
HOOK_TIMEOUT_SECONDS = 600  # mirrors .claude/settings.json Stop hook timeout
HOOK_KILL_HEADROOM_SECONDS = 30  # reap child processes before Claude kills the hook
HOOK_BUDGET_SECONDS = HOOK_TIMEOUT_SECONDS - HOOK_KILL_HEADROOM_SECONDS  # shared deadline across all steps
CHECK_TIMEOUT_SECONDS = 540  # max single-check cap; verify takes ~4-5 min on Windows
BROWSER_PROBE_TIMEOUT_SECONDS = 120
# The browser watchdog must fire first so it can reap the whole Playwright process tree (SPEC-024).
WATCHDOG_HEADROOM_SECONDS = 30
LAYOUT_WATCHDOG_SECONDS = CHECK_TIMEOUT_SECONDS - WATCHDOG_HEADROOM_SECONDS
# Stay well below claude_stop_hook_launcher.cjs TERMINATE_GRACE_MS so _run_process() can
# escalate SIGKILL to start_new_session child trees before the launcher SIGKILLs this hook.
CHILD_TERMINATE_GRACE_SECONDS = 2
MIN_LAYOUT_WATCHDOG_SECONDS = 60
MIN_LAYOUT_BUDGET_SECONDS = MIN_LAYOUT_WATCHDOG_SECONDS + WATCHDOG_HEADROOM_SECONDS


@dataclass(frozen=True)
class Check:
    label: str
    command: tuple[str, ...]


def run_git(*args: str) -> bytes:
    result = subprocess.run(
        ("git", *args),
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {detail}")
    return result.stdout


def changed_files() -> set[str]:
    tracked = run_git("diff", "--name-only", "-z", "HEAD")
    untracked = run_git("ls-files", "--others", "--exclude-standard", "-z")
    return {
        item.decode("utf-8", errors="surrogateescape")
        for item in (tracked + untracked).split(b"\0")
        if item
    }


def worktree_fingerprint(files: set[str]) -> str:
    digest = hashlib.sha256()
    digest.update(run_git("diff", "--binary", "HEAD"))
    tracked = set(
        item.decode("utf-8", errors="surrogateescape")
        for item in run_git("ls-files", "-z").split(b"\0")
        if item
    )
    for relative in sorted(files - tracked):
        digest.update(relative.encode("utf-8", errors="surrogateescape"))
        path = ROOT / relative
        if path.is_symlink():
            digest.update(os.readlink(path).encode("utf-8", errors="surrogateescape"))
        elif path.is_file():
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
    return digest.hexdigest()


def verification_checks() -> list[Check]:
    python = project_python()
    return [
        Check("Repository harness", (python, "scripts/task.py", "verify")),
    ]


def needs_layout_check(files: set[str]) -> bool:
    return any(
        path in LAYOUT_FILES or path.startswith(LAYOUT_PREFIXES)
        or (path.startswith("frontend/") and "/" not in path.removeprefix("frontend/")
            and path.endswith((".js", ".html", ".css")))
        for path in files
    )


def _remaining_seconds(deadline: float, clock: Callable[[], float] = time.monotonic) -> float:
    return max(0.0, deadline - clock())


def _layout_skipped_detail(remaining: float, budget_seconds: float) -> str:
    return (
        f"Frontend layout tests skipped: only {int(remaining)}s remained in the "
        f"{int(budget_seconds)}s Stop hook budget (need at least {MIN_LAYOUT_BUDGET_SECONDS}s). "
        "Run 'python3 scripts/task.py frontend-layout' to verify layout."
    )


def _run_process(
    command: tuple[str, ...],
    *,
    timeout: float,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    isolation: dict[str, object] = (
        {"start_new_session": True}
        if os.name != "nt"
        else {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    )
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        **isolation,  # type: ignore[call-overload]
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    finally:
        stop_process_tree(process, grace_seconds=CHILD_TERMINATE_GRACE_SECONDS)
        if process.stdout is not None:
            process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()
    return process.returncode, stdout, stderr


def layout_dependencies_available(*, timeout: float = BROWSER_PROBE_TIMEOUT_SECONDS) -> bool:
    """True only when Chromium and WebKit can launch; missing host libraries skip the check."""
    # Through _run_process: a probe that runs out of time must not leave browsers behind.
    return browser_probe(ROOT, timeout=timeout,
                         run=lambda command, limit: _run_process(command, timeout=limit))[0]


def layout_check(*, watchdog_seconds: int = LAYOUT_WATCHDOG_SECONDS) -> Check:
    bounded_watchdog = max(1, min(LAYOUT_WATCHDOG_SECONDS, int(watchdog_seconds)))
    return Check(
        "Frontend layout tests",
        (project_python(), "scripts/browser_runner.py", "--timeout", str(bounded_watchdog),
         "--label", "frontend_layout", "--", "node", "unit_tests/frontend_layout.cjs"),
    )


def run_check(check: Check, *, timeout: float = CHECK_TIMEOUT_SECONDS) -> tuple[bool, str]:
    if timeout <= 0:
        return False, f"{check.label} could not run: Stop hook time budget exhausted"
    environment = os.environ.copy()
    environment["SECRET_KEY"] = TEST_SECRET_KEY
    try:
        returncode, stdout, stderr = _run_process(check.command, timeout=timeout, env=environment)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"{check.label} could not run: {error}"
    output = (stdout + stderr).strip()
    if returncode:
        detail = output[-MAX_REASON_CHARS:] if output else "no command output"
        return False, f"{check.label} failed (exit {returncode}):\n{detail}"
    return True, output


def _run_layout_within_budget(
    deadline: float,
    budget_seconds: float,
    clock: Callable[[], float],
) -> tuple[bool, str]:
    remaining = _remaining_seconds(deadline, clock)
    if remaining < MIN_LAYOUT_BUDGET_SECONDS:
        return True, _layout_skipped_detail(remaining, budget_seconds)
    probe_timeout = min(BROWSER_PROBE_TIMEOUT_SECONDS, remaining)
    if not layout_dependencies_available(timeout=probe_timeout):
        return True, ""
    remaining = _remaining_seconds(deadline, clock)
    if remaining < MIN_LAYOUT_BUDGET_SECONDS:
        return True, _layout_skipped_detail(remaining, budget_seconds)
    check_timeout = min(CHECK_TIMEOUT_SECONDS, remaining)
    watchdog = min(LAYOUT_WATCHDOG_SECONDS, int(check_timeout - WATCHDOG_HEADROOM_SECONDS))
    passed, detail = run_check(layout_check(watchdog_seconds=watchdog), timeout=check_timeout)
    return (True, "") if passed else (False, detail)


def run_verification(
    files: set[str],
    *,
    budget_seconds: float = HOOK_BUDGET_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[bool, str]:
    deadline = clock() + budget_seconds
    for check in verification_checks():
        remaining = _remaining_seconds(deadline, clock)
        if remaining <= 0:
            return False, f"{check.label} could not run: Stop hook time budget exhausted"
        passed, detail = run_check(check, timeout=min(CHECK_TIMEOUT_SECONDS, remaining))
        if not passed:
            return False, detail
    if needs_layout_check(files):
        return _run_layout_within_budget(deadline, budget_seconds, clock)
    return True, ""


def cache_path(session_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", session_id)[:120] or "unknown-session"
    return CACHE_ROOT / f"{safe_id}.json"


def load_cache(path: Path) -> dict[str, object]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(path: Path, fingerprint: str, passed: bool, reason: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        temporary.write_text(
            json.dumps(
                {"fingerprint": fingerprint, "passed": passed, "reason": reason},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError:
        # Cache failures must not change the verification result.
        return


def blocking_payload(reason: str) -> str:
    message = (
        "Repository verification failed. Fix the failure and run the relevant "
        f"harness command before finishing.\n\n{reason[:MAX_REASON_CHARS]}"
    )
    return json.dumps({"decision": "block", "reason": message}, ensure_ascii=False)


def read_event() -> dict[str, object]:
    # Claude sends UTF-8; on Windows sys.stdin decodes with the locale code page
    # (e.g. cp950), which mangles CJK/emoji text and can swallow JSON quotes.
    raw = getattr(sys.stdin, "buffer", None)
    try:
        event = json.loads(raw.read().decode("utf-8") if raw is not None else sys.stdin.read())
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise RuntimeError(f"Claude Stop hook received invalid JSON: {error}") from error
    if not isinstance(event, dict):
        raise RuntimeError("Claude Stop hook input must be a JSON object")
    return event


@contextlib.contextmanager
def _termination_handlers() -> Iterator[None]:
    def _handle(signum: int, _frame: object) -> None:
        signal.signal(signum, signal.SIG_IGN)  # a second signal must not interrupt the cleanup
        raise SystemExit(128 + signum)

    with installed_signal_handlers(("SIGTERM", "SIGINT", "SIGHUP"), _handle):
        yield


def main() -> int:
    with _termination_handlers():
        try:
            event = read_event()
            files = changed_files()
            if not files:
                return 0
            fingerprint = worktree_fingerprint(files)
            path = cache_path(str(event.get("session_id") or "unknown-session"))
            cached = load_cache(path)
            if cached.get("fingerprint") == fingerprint:
                if cached.get("passed") is True:
                    return 0
                # The agent already received this failure for the unchanged worktree; blocking
                # again would loop forever. A later stop re-runs verification, because failures
                # such as an unreachable package index can be transient.
                if event.get("stop_hook_active") is True:
                    return 0
            passed, reason = run_verification(files)
            save_cache(path, fingerprint, passed, reason)
            if not passed:
                print(blocking_payload(reason))
            elif reason:
                print(reason, file=sys.stderr)
        except RuntimeError as error:
            print(blocking_payload(str(error)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
