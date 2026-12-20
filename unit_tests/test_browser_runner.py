"""SPEC-024 watchdogs use synthetic child processes and temporary artifacts."""
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from scripts import browser_runner
from scripts.browser_runner import run_browser_command

ROOT = Path(__file__).resolve().parents[1]


def _wait_for_pid_file(pid_file: Path, *, timeout: float = 5.0) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pid_file.exists():
            text = pid_file.read_text(encoding='utf-8').strip()
            if text:
                return int(text)
        time.sleep(0.01)
    raise AssertionError(f'timed out waiting for {pid_file}')


def _assert_pid_terminated(pid: int, *, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if not Path('/proc').is_dir() or Path(f'/proc/{pid}/stat').read_text().split()[2] != 'Z':
                os.kill(pid, 0)
            else:
                break
        except (FileNotFoundError, ProcessLookupError):
            break
        time.sleep(0.01)
    if Path(f'/proc/{pid}/stat').exists():
        assert Path(f'/proc/{pid}/stat').read_text().split()[2] == 'Z'
    else:
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


def test_browser_watchdog_propagates_success_and_failure_without_artifacts(tmp_path):
    assert run_browser_command([sys.executable, '-c', 'pass'], timeout_seconds=5,
                               label='success', artifact_dir=tmp_path) == 0
    assert run_browser_command([sys.executable, '-c', 'raise SystemExit(7)'], timeout_seconds=5,
                               label='failure', artifact_dir=tmp_path) == 7
    assert list(tmp_path.iterdir()) == []


def test_browser_watchdog_records_timeout_and_returns_failure(tmp_path):
    result = run_browser_command([sys.executable, '-c', 'import time; time.sleep(60)'],
                                 timeout_seconds=0.2, label='synthetic hang', artifact_dir=tmp_path)
    assert result == 124
    files = list(tmp_path.glob('watchdog-*.txt'))
    assert len(files) == 1
    assert 'synthetic hang exceeded' in files[0].read_text()


@pytest.mark.skipif(os.name == 'nt', reason='POSIX detached browser ancestry')
def test_browser_watchdog_terminates_detached_descendants(tmp_path):
    pid_file = tmp_path / 'child.pid'
    source = (
        "import subprocess,sys,time; from pathlib import Path; "
        "p=subprocess.Popen([sys.executable,'-c','import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'], start_new_session=True); "
        f"Path({str(pid_file)!r}).write_text(str(p.pid)); time.sleep(60)"
    )
    assert run_browser_command([sys.executable, '-c', source], timeout_seconds=0.5,
                               label='detached', artifact_dir=tmp_path) == 124
    _assert_pid_terminated(int(pid_file.read_text()))


@pytest.mark.skipif(os.name == 'nt', reason='POSIX SIGTERM process-tree cleanup')
def test_browser_runner_reaps_process_tree_on_sigterm(tmp_path):
    root_pid_file = tmp_path / 'root.pid'
    grandchild_pid_file = tmp_path / 'grandchild.pid'
    source = (
        "import os,subprocess,sys,time; from pathlib import Path; "
        "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
        f"Path({str(grandchild_pid_file)!r}).write_text(str(p.pid)); "
        f"Path({str(root_pid_file)!r}).write_text(str(os.getpid())); "
        "time.sleep(60)"
    )
    runner = subprocess.Popen(
        [sys.executable, str(ROOT / 'scripts' / 'browser_runner.py'),
         '--timeout', '30', '--label', 'sigterm-test', '--', sys.executable, '-c', source],
        cwd=tmp_path,
    )
    try:
        root_pid = _wait_for_pid_file(root_pid_file)
        grandchild_pid = _wait_for_pid_file(grandchild_pid_file)
        runner.send_signal(signal.SIGTERM)
        assert runner.wait(timeout=10) == 128 + signal.SIGTERM
    finally:
        if runner.poll() is None:
            runner.kill()
            runner.wait(timeout=5)
    _assert_pid_terminated(root_pid)
    _assert_pid_terminated(grandchild_pid)


@pytest.mark.skipif(os.name == 'nt', reason='POSIX process-group cleanup after early exit')
def test_browser_runner_reaps_process_group_after_early_root_exit(tmp_path):
    child_pid_file = tmp_path / 'child.pid'
    source = (
        "import subprocess,sys; from pathlib import Path; "
        "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
        f"Path({str(child_pid_file)!r}).write_text(str(p.pid)); "
        "raise SystemExit(1)"
    )
    assert run_browser_command([sys.executable, '-c', source], timeout_seconds=5,
                               label='early-exit', artifact_dir=tmp_path) == 1
    _assert_pid_terminated(int(child_pid_file.read_text()))


@pytest.mark.skipif(os.name == 'nt', reason='POSIX SIGKILL escalation after early exit')
def test_stop_process_tree_sigkills_sigterm_ignoring_group_survivor_after_early_exit(tmp_path):
    child_pid_file = tmp_path / 'stubborn.pid'
    child_source = (
        "import os,signal,time; from pathlib import Path; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f"Path({str(child_pid_file)!r}).write_text(str(os.getpid()), encoding='utf-8'); "
        "time.sleep(60)"
    )
    source = (
        "import subprocess,sys; "
        f"subprocess.Popen([sys.executable, '-c', {child_source!r}]); "
        "raise SystemExit(1)"
    )
    process = subprocess.Popen([sys.executable, '-c', source], start_new_session=True)
    assert process.wait(timeout=5) == 1
    child_pid = _wait_for_pid_file(child_pid_file)
    browser_runner.stop_process_tree(process, grace_seconds=0.1)
    _assert_pid_terminated(child_pid)


def test_signal_helpers_continue_after_permission_error(monkeypatch):
    signaled: list[tuple[int, int]] = []

    def fake_kill(pid: int, signum: int) -> None:
        if pid == 2002:
            raise PermissionError('owned by another user')
        signaled.append((pid, signum))

    monkeypatch.setattr(browser_runner.os, 'kill', fake_kill)
    owned = {
        1001: (1, 'Mon Jan  1 00:00:00 2026'),
        2002: (1001, 'Mon Jan  1 00:00:01 2026'),
    }
    browser_runner._signal_owned(owned, signal.SIGTERM)
    assert signaled == [(1001, signal.SIGTERM)]

    signaled.clear()
    monkeypatch.setattr(browser_runner, 'process_snapshot', lambda: owned)
    kill_signal = getattr(signal, 'SIGKILL', signal.SIGTERM)
    if hasattr(signal, 'SIGKILL'):
        browser_runner._kill_survivors({2002: owned[2002], 1001: owned[1001]})
        assert signaled == [(1001, kill_signal)]


def test_browser_runner_restores_sigterm_handler_and_runs_in_worker_thread(tmp_path):
    if os.name != 'nt':
        def sentinel(_signum: int, _frame: object) -> None:
            return None

        previous = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGTERM, sentinel)
        try:
            assert run_browser_command([sys.executable, '-c', 'pass'], timeout_seconds=5,
                                       label='restore-handler', artifact_dir=tmp_path) == 0
            assert signal.getsignal(signal.SIGTERM) is sentinel
        finally:
            signal.signal(signal.SIGTERM, previous)

    results: list[int] = []
    worker = threading.Thread(
        target=lambda: results.append(
            run_browser_command([sys.executable, '-c', 'pass'], timeout_seconds=5,
                                label='worker-thread', artifact_dir=tmp_path),
        ),
    )
    worker.start()
    worker.join(timeout=10)
    assert results == [0]
