import io
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scripts import claude_stop_hook, runtime_support


def test_layout_checks_only_run_for_layout_files():
    assert claude_stop_hook.needs_layout_check({"frontend/index.html"}) is True
    assert claude_stop_hook.needs_layout_check({"frontend/app.js"}) is True
    assert claude_stop_hook.needs_layout_check({"frontend/app-runs.js"}) is True
    assert claude_stop_hook.needs_layout_check({"frontend/app-shoes.js"}) is True
    assert claude_stop_hook.needs_layout_check({"frontend/styles.css"}) is True
    assert claude_stop_hook.needs_layout_check({"backend/main.py"}) is False
    # Newer scripts, editable sources and native modules count too.
    for path in ("frontend/app-race-results.js", "frontend/templates/index.html", "frontend/css/08-responsive.css",
                 "frontend/assets.json", "frontend/runtime/race-plan-view.mjs"):
        assert claude_stop_hook.needs_layout_check({path}) is True, path
    assert claude_stop_hook.needs_layout_check({"frontend/vendor/README"}) is False


def test_a_broken_task_runner_still_blocks_the_turn(tmp_path):
    """The hook imports scripts/task.py, so a turn that breaks it must not end unverified."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("claude_stop_hook.py", "browser_runner.py", "runtime_support.py"):
        shutil.copy(claude_stop_hook.ROOT / "scripts" / name, scripts / name)
    (scripts / "task.py").write_text("def broken(\n", encoding="utf-8")

    result = subprocess.run(
        (sys.executable, str(scripts / "claude_stop_hook.py")),
        cwd=tmp_path, input="{}", capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )

    assert result.returncode == 2
    assert "could not load the repository harness: SyntaxError" in result.stderr


def test_cache_path_sanitizes_the_session_id(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_stop_hook, "CACHE_ROOT", tmp_path)
    path = claude_stop_hook.cache_path("session/../../unsafe")
    assert path.parent == tmp_path
    assert "/" not in path.name
    assert ".." not in path.name


def test_project_stop_hook_uses_local_launcher():
    settings_path = claude_stop_hook.ROOT / ".claude" / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    hook = settings["hooks"]["Stop"][0]["hooks"][0]

    assert "claude_stop_hook_launcher.cjs" in hook["command"]
    assert claude_stop_hook.HOOK_TIMEOUT_SECONDS == hook["timeout"]
    assert claude_stop_hook.HOOK_BUDGET_SECONDS < hook["timeout"]
    assert (
        claude_stop_hook.LAYOUT_WATCHDOG_SECONDS
        < claude_stop_hook.CHECK_TIMEOUT_SECONDS
        < claude_stop_hook.HOOK_BUDGET_SECONDS
    )


def test_blocking_payload_returns_a_stop_decision():
    payload = json.loads(claude_stop_hook.blocking_payload("tests failed"))
    assert payload["decision"] == "block"
    assert "tests failed" in payload["reason"]


def test_main_allows_a_clean_worktree(monkeypatch):
    monkeypatch.setattr(claude_stop_hook, "changed_files", lambda: set())
    monkeypatch.setattr(claude_stop_hook.sys, "stdin", io.StringIO('{"session_id":"clean"}'))
    assert claude_stop_hook.main() == 0


def test_main_blocks_a_failed_verification(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(claude_stop_hook, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(claude_stop_hook, "changed_files", lambda: {"backend/main.py"})
    monkeypatch.setattr(claude_stop_hook, "worktree_fingerprint", lambda _files: "fingerprint")
    monkeypatch.setattr(claude_stop_hook, "run_verification", lambda _files: (False, "pytest failed"))
    monkeypatch.setattr(claude_stop_hook.sys, "stdin", io.StringIO('{"session_id":"failed"}'))

    assert claude_stop_hook.main() == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["decision"] == "block"
    assert "pytest failed" in payload["reason"]


def test_main_reuses_a_cached_success(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_stop_hook, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(claude_stop_hook, "changed_files", lambda: {"backend/main.py"})
    monkeypatch.setattr(claude_stop_hook, "worktree_fingerprint", lambda _files: "same")
    monkeypatch.setattr(
        claude_stop_hook,
        "run_verification",
        lambda _files: (_ for _ in ()).throw(AssertionError("verification should be cached")),
    )
    cache = claude_stop_hook.cache_path("cached")
    claude_stop_hook.save_cache(cache, "same", True, "")
    monkeypatch.setattr(claude_stop_hook.sys, "stdin", io.StringIO('{"session_id":"cached"}'))

    assert claude_stop_hook.main() == 0


def test_main_retries_a_cached_failure_and_never_reblocks_an_active_stop(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(claude_stop_hook, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(claude_stop_hook, "changed_files", lambda: {"backend/main.py"})
    monkeypatch.setattr(claude_stop_hook, "worktree_fingerprint", lambda _files: "same")
    cache = claude_stop_hook.cache_path("retry")
    claude_stop_hook.save_cache(cache, "same", False, "pip-audit could not reach PyPI")
    runs: list[set[str]] = []

    def verify(files: set[str]) -> tuple[bool, str]:
        runs.append(files)
        return True, ""

    monkeypatch.setattr(claude_stop_hook, "run_verification", verify)
    monkeypatch.setattr(claude_stop_hook.sys, "stdin", io.StringIO('{"session_id":"retry","stop_hook_active":true}'))
    assert claude_stop_hook.main() == 0
    assert capsys.readouterr().out == "" and runs == [], "an unchanged failure is not replayed in a loop"

    monkeypatch.setattr(claude_stop_hook.sys, "stdin", io.StringIO('{"session_id":"retry"}'))
    assert claude_stop_hook.main() == 0
    assert capsys.readouterr().out == "" and len(runs) == 1, "a later stop re-runs a transient failure"
    assert claude_stop_hook.load_cache(cache)["passed"] is True


def test_read_event_decodes_utf8_regardless_of_the_console_code_page(monkeypatch):
    message = "已推上去 ✅ ⏸ 部署 \\ \"引號\""
    payload = json.dumps({"session_id": "utf8", "last_assistant_message": message}, ensure_ascii=False)
    # Windows wraps stdin with the locale code page; the hook must still read UTF-8 bytes.
    stdin = io.TextIOWrapper(io.BytesIO(payload.encode("utf-8")), encoding="cp950", errors="replace")
    monkeypatch.setattr(claude_stop_hook.sys, "stdin", stdin)

    assert claude_stop_hook.read_event()["last_assistant_message"] == message


def test_layout_check_is_skipped_when_browsers_cannot_launch(monkeypatch):
    commands: list[tuple[tuple[str, ...], float]] = []
    monkeypatch.setattr(runtime_support.shutil, "which", lambda _name: "/usr/bin/node")
    monkeypatch.setattr(
        claude_stop_hook,
        "_run_process",
        lambda command, *, timeout, env=None: (commands.append((command, timeout)) or (1, "", "missing lib")),
    )
    assert claude_stop_hook.layout_dependencies_available() is False
    assert commands == [(("node", "scripts/browser_probe.cjs"), claude_stop_hook.BROWSER_PROBE_TIMEOUT_SECONDS)]

    monkeypatch.setattr(claude_stop_hook, "run_check", lambda check, **_kwargs: (True, ""))
    assert claude_stop_hook.run_verification({"frontend/styles.css"}) == (True, "")


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_a_second_signal_does_not_interrupt_the_cleanup():
    before = signal.getsignal(signal.SIGTERM)
    cleaned = False
    with pytest.raises(SystemExit) as stopped, claude_stop_hook._termination_handlers():
        try:
            signal.raise_signal(signal.SIGTERM)
        finally:
            signal.raise_signal(signal.SIGTERM)
            cleaned = True
    assert cleaned and stopped.value.code == 128 + signal.SIGTERM
    assert signal.getsignal(signal.SIGTERM) == before


def test_layout_check_runs_through_the_browser_watchdog(monkeypatch):
    checks: list[tuple[claude_stop_hook.Check, float]] = []
    monkeypatch.setattr(claude_stop_hook, "verification_checks", list)
    monkeypatch.setattr(claude_stop_hook, "layout_dependencies_available", lambda **_kwargs: True)
    monkeypatch.setattr(
        claude_stop_hook,
        "run_check",
        lambda check, *, timeout=claude_stop_hook.CHECK_TIMEOUT_SECONDS: (
            checks.append((check, timeout)) or (True, "")
        ),
    )

    assert claude_stop_hook.run_verification({"frontend/styles.css"}) == (True, "")
    check, timeout = checks[0]
    command = check.command
    runner = command.index("scripts/browser_runner.py")
    assert command[runner + 1:runner + 3] == ("--timeout", str(claude_stop_hook.LAYOUT_WATCHDOG_SECONDS))
    assert command[-3:] == ("--", "node", "unit_tests/frontend_layout.cjs")
    # The watchdog must fire before run_check's own timeout so it can reap the browser tree.
    assert claude_stop_hook.LAYOUT_WATCHDOG_SECONDS < timeout <= claude_stop_hook.CHECK_TIMEOUT_SECONDS


def test_layout_check_is_skipped_when_verify_uses_most_of_hook_budget(monkeypatch):
    now = [100.0]
    probe_calls: list[float] = []
    check_calls: list[tuple[str, float]] = []

    def fake_run_check(check: claude_stop_hook.Check, *, timeout: float) -> tuple[bool, str]:
        check_calls.append((check.label, timeout))
        now[0] += 500.0
        return True, ""

    monkeypatch.setattr(claude_stop_hook, "run_check", fake_run_check)
    monkeypatch.setattr(
        claude_stop_hook,
        "layout_dependencies_available",
        lambda *, timeout: (probe_calls.append(timeout) or True),
    )

    passed, detail = claude_stop_hook.run_verification({"frontend/styles.css"}, clock=lambda: now[0])
    assert passed is True
    assert "skipped" in detail.lower()
    assert "frontend-layout" in detail
    assert len(check_calls) == 1
    assert check_calls[0][1] <= claude_stop_hook.CHECK_TIMEOUT_SECONDS
    assert probe_calls == []
    assert now[0] - 100.0 < claude_stop_hook.HOOK_TIMEOUT_SECONDS


def test_layout_check_is_skipped_when_browser_probe_leaves_insufficient_budget(monkeypatch):
    now = [0.0]
    probe_timeouts: list[float] = []
    check_labels: list[str] = []

    def fake_run_check(check: claude_stop_hook.Check, *, timeout: float) -> tuple[bool, str]:
        check_labels.append(check.label)
        now[0] += 450.0
        return True, ""

    def fake_probe(*, timeout: float) -> bool:
        probe_timeouts.append(timeout)
        now[0] += 40.0
        return True

    monkeypatch.setattr(claude_stop_hook, "run_check", fake_run_check)
    monkeypatch.setattr(claude_stop_hook, "layout_dependencies_available", fake_probe)

    passed, detail = claude_stop_hook.run_verification({"frontend/styles.css"}, clock=lambda: now[0])
    assert passed is True
    assert "skipped" in detail.lower()
    assert probe_timeouts == [120.0]
    assert check_labels == ["Repository harness"]
    assert now[0] < claude_stop_hook.HOOK_TIMEOUT_SECONDS


def test_layout_check_shortens_watchdog_and_timeout_to_remaining_hook_budget(monkeypatch):
    now = [10.0]
    probe_timeouts: list[float] = []
    recorded: list[tuple[claude_stop_hook.Check, float]] = []

    def fake_run_check(check: claude_stop_hook.Check, *, timeout: float) -> tuple[bool, str]:
        recorded.append((check, timeout))
        if check.label == "Repository harness":
            now[0] += 300.0
        return True, ""

    def fake_probe(*, timeout: float) -> bool:
        probe_timeouts.append(timeout)
        now[0] += 10.0
        return True

    monkeypatch.setattr(claude_stop_hook, "run_check", fake_run_check)
    monkeypatch.setattr(claude_stop_hook, "layout_dependencies_available", fake_probe)

    passed, detail = claude_stop_hook.run_verification({"frontend/styles.css"}, clock=lambda: now[0])
    assert (passed, detail) == (True, "")
    assert probe_timeouts == [claude_stop_hook.BROWSER_PROBE_TIMEOUT_SECONDS]
    assert len(recorded) == 2

    layout_cmd = recorded[1][0].command
    layout_timeout = recorded[1][1]
    runner = layout_cmd.index("scripts/browser_runner.py")
    watchdog = int(layout_cmd[runner + 2])

    assert layout_timeout == pytest.approx(260.0)
    assert watchdog == 230
    assert watchdog < layout_timeout
    assert (now[0] - 10.0) + layout_timeout <= claude_stop_hook.HOOK_BUDGET_SECONDS < 600


def test_main_writes_layout_skip_notice_to_stderr_without_blocking(monkeypatch, tmp_path, capsys):
    skip_note = "Frontend layout tests skipped: only 40s remained in the 570s Stop hook budget."
    monkeypatch.setattr(claude_stop_hook, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(claude_stop_hook, "changed_files", lambda: {"frontend/styles.css"})
    monkeypatch.setattr(claude_stop_hook, "worktree_fingerprint", lambda _files: "fp-skip")
    monkeypatch.setattr(claude_stop_hook, "run_verification", lambda _files: (True, skip_note))
    monkeypatch.setattr(claude_stop_hook.sys, "stdin", io.StringIO('{"session_id":"skip"}'))

    assert claude_stop_hook.main() == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert skip_note in captured.err
    cached = claude_stop_hook.load_cache(claude_stop_hook.cache_path("skip"))
    assert cached == {"fingerprint": "fp-skip", "passed": True, "reason": skip_note}


def _wait_process_dead(pid: int, timeout_seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            if Path("/proc").is_dir() and Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z":
                return True
            os.kill(pid, 0)
        except (FileNotFoundError, ProcessLookupError):
            return True
        time.sleep(0.02)
    return False


@pytest.mark.skipif(os.name == "nt", reason="POSIX detached descendant ancestry")
def test_run_check_terminates_detached_descendants_on_timeout(tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    source = (
        "import subprocess, sys, time; from pathlib import Path; "
        "p = subprocess.Popen([sys.executable, '-c', "
        "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'], "
        "start_new_session=True); "
        f"Path({str(pid_file)!r}).write_text(str(p.pid), encoding='utf-8'); time.sleep(60)"
    )
    check = claude_stop_hook.Check("Synthetic hang", (sys.executable, "-c", source))
    passed, detail = claude_stop_hook.run_check(check, timeout=0.5)
    assert passed is False
    assert "Synthetic hang could not run" in detail
    grandchild_pid = int(pid_file.read_text(encoding="utf-8"))
    assert _wait_process_dead(grandchild_pid), f"grandchild {grandchild_pid} survived timeout"


def _launcher_find_python(script: str) -> object:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    launcher = claude_stop_hook.ROOT / "scripts" / "claude_stop_hook_launcher.cjs"
    program = f"const launcher = require({json.dumps(str(launcher))});\n{script}"
    result = subprocess.run((node, "-e", program), capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


def test_launcher_falls_back_to_a_python_command_that_runs():
    found = _launcher_find_python(
        "const runs = name => name === 'python';\n"
        "const exists = () => false;\n"
        "process.stdout.write(JSON.stringify(launcher.findPython("
        "launcher.pythonCandidates('linux'), { exists, runs }) ?? null));"
    )
    assert found == "python"


def test_launcher_reports_no_python_when_nothing_runs():
    found = _launcher_find_python(
        "const runs = () => false;\n"
        "const exists = () => false;\n"
        "process.stdout.write(JSON.stringify(launcher.findPython("
        "launcher.pythonCandidates('linux'), { exists, runs }) ?? null));"
    )
    assert found is None


def test_launcher_probes_bare_commands_on_path():
    found = _launcher_find_python(
        "process.stdout.write(JSON.stringify(["
        "launcher.commandRuns('definitely-not-a-real-python-command'), "
        "launcher.commandRuns(process.execPath)]));"
    )
    assert found == [False, True]


def test_launcher_terminate_child_uses_taskkill_on_windows_and_signals_on_posix():
    result = _launcher_find_python(
        "const winCalls = [];\n"
        "launcher.terminateChild({ pid: 4321, kill() { winCalls.push(['fallback']); } }, 'SIGTERM', {\n"
        "  platform: 'win32',\n"
        "  runSync(cmd, args) { winCalls.push([cmd, args]); return { status: 0 }; },\n"
        "});\n"
        "const posixCalls = [];\n"
        "launcher.terminateChild({ pid: 9876 }, 'SIGTERM', {\n"
        "  platform: 'linux',\n"
        "  kill(target, sig) { posixCalls.push([target, sig]); },\n"
        "  group: false,\n"
        "});\n"
        "launcher.terminateChild({ pid: 9876 }, 'SIGKILL', {\n"
        "  platform: 'linux',\n"
        "  kill(target, sig) { posixCalls.push([target, sig]); },\n"
        "  group: true,\n"
        "});\n"
        "process.stdout.write(JSON.stringify({ winCalls, posixCalls }));"
    )
    assert result == {
        "winCalls": [["taskkill", ["/PID", "4321", "/T", "/F"]]],
        "posixCalls": [[9876, "SIGTERM"], [-9876, "SIGKILL"]],
    }


def test_launcher_forwards_stdin_stdout_and_exit_code(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    echo_hook = tmp_path / "echo_hook.py"
    echo_hook.write_text(
        "import sys\n"
        "data = sys.stdin.buffer.read().decode('utf-8')\n"
        "sys.stdout.write(f'echo:{data}')\n"
        "sys.stderr.write('warn:ok')\n"
        "raise SystemExit(3)\n",
        encoding="utf-8",
    )
    launcher = claude_stop_hook.ROOT / "scripts" / "claude_stop_hook_launcher.cjs"
    runner_js = (
        f"const launcher = require({json.dumps(str(launcher))});\n"
        f"launcher.runHook({json.dumps(sys.executable)}, {json.dumps(str(echo_hook))})"
        ".then(code => process.exit(code));\n"
    )
    result = subprocess.run(
        (node, "-e", runner_js),
        input="中文✅",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert result.returncode == 3
    assert result.stdout == "echo:中文✅"
    assert result.stderr == "warn:ok"


def _kill_if_alive(*pids: int) -> None:
    sigkill = getattr(signal, "SIGKILL", None)
    if sigkill is None:
        return
    for pid in pids:
        try:
            os.kill(pid, sigkill)
        except (ProcessLookupError, PermissionError):
            pass


def _run_launcher_and_send_sigterm(
    hook_script: Path,
    ready_file: Path,
    *,
    timeout: float = 15,
) -> int:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    launcher = claude_stop_hook.ROOT / "scripts" / "claude_stop_hook_launcher.cjs"
    runner_js = (
        f"const launcher = require({json.dumps(str(launcher))});\n"
        f"launcher.runHook({json.dumps(sys.executable)}, {json.dumps(str(hook_script))})"
        ".then(code => process.exit(code));\n"
    )
    proc = subprocess.Popen((node, "-e", runner_js), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 10
        while not ready_file.exists() and time.monotonic() < deadline:
            assert proc.poll() is None, f"launcher exited early: {proc.stderr.read().decode()}"
            time.sleep(0.02)
        assert ready_file.exists(), "synthetic hook did not become ready"
        proc.send_signal(signal.SIGTERM)
        return proc.wait(timeout=timeout)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()


def test_launcher_terminate_grace_exceeds_hook_child_cleanup_grace(monkeypatch):
    launcher_grace_ms = _launcher_find_python(
        "process.stdout.write(JSON.stringify(launcher.TERMINATE_GRACE_MS));"
    )
    assert isinstance(launcher_grace_ms, (int, float))
    child_grace_ms = claude_stop_hook.CHILD_TERMINATE_GRACE_SECONDS * 1000
    assert child_grace_ms > 0
    # Leave at least 2s of headroom for ps snapshots, SIGKILL escalation, and Python exit.
    assert launcher_grace_ms >= child_grace_ms + 2000
    assert launcher_grace_ms / 1000 < claude_stop_hook.HOOK_KILL_HEADROOM_SECONDS

    recorded_grace: list[float] = []
    real_stop = claude_stop_hook.stop_process_tree

    def spy_stop(process: subprocess.Popen[str], *, grace_seconds: float = 3) -> None:
        recorded_grace.append(grace_seconds)
        real_stop(process, grace_seconds=grace_seconds)

    monkeypatch.setattr(claude_stop_hook, "stop_process_tree", spy_stop)
    returncode, _stdout, _stderr = claude_stop_hook._run_process(
        (sys.executable, "-c", "pass"),
        timeout=10,
    )
    assert returncode == 0
    assert recorded_grace == [claude_stop_hook.CHILD_TERMINATE_GRACE_SECONDS]


@pytest.mark.skipif(os.name == "nt", reason="POSIX signal forwarding to hook child")
def test_launcher_forwards_sigterm_and_reaps_hook_descendants(tmp_path):
    pid_file = tmp_path / "descendant.pid"
    ready_file = tmp_path / "ready.flag"
    child_script = tmp_path / "child.py"
    child_script.write_text(
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "grandchild = subprocess.Popen(\n"
        "    [sys.executable, '-c', "
        "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'],\n"
        "    start_new_session=True,\n"
        ")\n"
        f"Path({str(pid_file)!r}).write_text(str(grandchild.pid), encoding='utf-8')\n"
        f"Path({str(ready_file)!r}).write_text('ok', encoding='utf-8')\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    hook_script = tmp_path / "synthetic_hook.py"
    hook_script.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(claude_stop_hook.ROOT)!r})\n"
        "from scripts import claude_stop_hook\n"
        "with claude_stop_hook._termination_handlers():\n"
        f"    claude_stop_hook._run_process((sys.executable, {str(child_script)!r}), timeout=60)\n",
        encoding="utf-8",
    )
    exit_code = _run_launcher_and_send_sigterm(hook_script, ready_file)
    descendant_pid = int(pid_file.read_text(encoding="utf-8"))
    try:
        assert exit_code == 143
        assert _wait_process_dead(descendant_pid), f"descendant {descendant_pid} survived SIGTERM"
    finally:
        _kill_if_alive(descendant_pid)


@pytest.mark.skipif(os.name == "nt", reason="POSIX signal forwarding to SIGTERM-ignoring hook child")
def test_launcher_forwards_sigterm_and_reaps_sigterm_ignoring_child(tmp_path):
    child_pid_file = tmp_path / "child.pid"
    grandchild_pid_file = tmp_path / "grandchild.pid"
    ready_file = tmp_path / "ready.flag"
    child_script = tmp_path / "stubborn_child.py"
    child_script.write_text(
        "import os, signal, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "grandchild = subprocess.Popen(\n"
        "    [sys.executable, '-c', "
        "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'],\n"
        "    start_new_session=True,\n"
        ")\n"
        f"Path({str(child_pid_file)!r}).write_text(str(os.getpid()), encoding='utf-8')\n"
        f"Path({str(grandchild_pid_file)!r}).write_text(str(grandchild.pid), encoding='utf-8')\n"
        f"Path({str(ready_file)!r}).write_text('ok', encoding='utf-8')\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    hook_script = tmp_path / "synthetic_hook.py"
    hook_script.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(claude_stop_hook.ROOT)!r})\n"
        "from scripts import claude_stop_hook\n"
        "with claude_stop_hook._termination_handlers():\n"
        f"    claude_stop_hook._run_process((sys.executable, {str(child_script)!r}), timeout=60)\n",
        encoding="utf-8",
    )
    exit_code = _run_launcher_and_send_sigterm(hook_script, ready_file)
    child_pid = int(child_pid_file.read_text(encoding="utf-8"))
    grandchild_pid = int(grandchild_pid_file.read_text(encoding="utf-8"))
    try:
        assert exit_code == 143
        assert _wait_process_dead(child_pid), f"direct child {child_pid} survived SIGTERM"
        assert _wait_process_dead(grandchild_pid), f"grandchild {grandchild_pid} survived SIGTERM"
    finally:
        _kill_if_alive(child_pid, grandchild_pid)
