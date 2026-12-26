"""Bound synthetic/anonymous browser runners and their child process trees."""
from __future__ import annotations

import argparse
import contextlib
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path


class _TerminatedBySignal(BaseException):
    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def _process_table() -> dict[int, tuple[int, int, str]]:
    output = subprocess.run(['ps', '-eo', 'pid=,ppid=,pgid=,lstart='], check=True,
                            capture_output=True, text=True, timeout=5).stdout
    return {int(parts[0]): (int(parts[1]), int(parts[2]), parts[3]) for line in output.splitlines()
            if len(parts := line.split(maxsplit=3)) == 4}


def process_snapshot() -> dict[int, tuple[int, str]]:
    return {pid: (ppid, started) for pid, (ppid, _pgid, started) in _process_table().items()}


def _signal_process_group(pgid: int, signum: int) -> bool:
    if pgid == os.getpgrp():
        return False
    try:
        os.killpg(pgid, signum)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _wait_for_process_group(pgid: int, grace_seconds: float) -> None:
    deadline = time.monotonic() + max(0.0, grace_seconds)
    while time.monotonic() < deadline:
        if not _signal_process_group(pgid, 0):
            return
        time.sleep(min(0.02, max(0.0, deadline - time.monotonic())))


def _stop_posix_tree(process: subprocess.Popen, *, grace_seconds: float) -> None:
    exited = process.poll() is not None
    if exited and not _signal_process_group(process.pid, 0):
        return
    owned = _owned_processes(process.pid)
    _signal_owned(owned, signal.SIGTERM)
    _signal_process_group(process.pid, signal.SIGTERM)
    deadline = time.monotonic() + max(0.0, grace_seconds)
    if not exited:
        try:
            process.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            pass
    _wait_for_process_group(process.pid, deadline - time.monotonic())
    _kill_survivors(owned)
    _signal_process_group(process.pid, signal.SIGKILL)


def stop_process_tree(process: subprocess.Popen, *, grace_seconds: float = 3) -> None:
    if os.name == 'nt':
        if process.poll() is not None:
            return
        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                       check=False, capture_output=True, timeout=10)
    else:
        _stop_posix_tree(process, grace_seconds=grace_seconds)
    if process.poll() is None:
        process.kill()
    process.wait(timeout=10)


def _owned_processes(root_pid: int) -> dict[int, tuple[int, str] | None]:
    """The process, any survivor in its process group, and every descendant by ancestry:
    Playwright browsers may start their own process group, so a shared group cannot be assumed."""
    table = _process_table()
    own_group = root_pid != os.getpgrp()
    owned: dict[int, tuple[int, str] | None] = {
        pid: (ppid, started) for pid, (ppid, pgid, started) in table.items()
        if pid == root_pid or (own_group and pgid == root_pid)
    }
    owned.setdefault(root_pid, None)
    while True:
        children = {pid: (ppid, started) for pid, (ppid, _pgid, started) in table.items()
                    if ppid in owned and pid not in owned}
        if not children:
            return owned
        owned.update(children)


def _signal_owned(owned: dict[int, tuple[int, str] | None], signum: int) -> None:
    for pid in reversed(owned):
        if owned[pid] is not None:
            try:
                os.kill(pid, signum)
            except (ProcessLookupError, PermissionError):
                pass


def _kill_survivors(owned: dict[int, tuple[int, str] | None]) -> None:
    """SIGKILL what is still running, but never an unrelated process that reused a PID."""
    current = process_snapshot()
    for pid, identity in owned.items():
        observed = current.get(pid)
        if identity is not None and observed is not None and observed[1] == identity[1]:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


@contextlib.contextmanager
def _termination_handlers() -> Iterator[None]:
    if os.name == 'nt' or threading.current_thread() is not threading.main_thread():
        yield
        return
    previous: list[tuple[int, object]] = []

    def _handle(signum: int, _frame: object) -> None:
        signal.signal(signum, signal.SIG_IGN)
        raise _TerminatedBySignal(signum)

    for name in ('SIGTERM', 'SIGHUP'):
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        current = signal.getsignal(signum)
        if name == 'SIGHUP' and current == signal.SIG_IGN:
            continue
        previous.append((signum, current))
        signal.signal(signum, _handle)
    try:
        yield
    finally:
        for signum, handler in previous:
            signal.signal(signum, handler)  # type: ignore[arg-type]


def _write_timeout_artifact(artifact_dir: Path, label: str, timeout_seconds: float) -> None:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    safe_label = re.sub(r'[^a-zA-Z0-9_-]', '-', label)
    output = artifact_dir / f'watchdog-{safe_label}-{time.time_ns()}.txt'
    output.write_text(f'{label} exceeded {timeout_seconds:g} seconds; browser process tree terminated.\n', encoding='utf-8')
    print(f'Browser watchdog failed: {output}', file=sys.stderr, flush=True)


def run_browser_command(arguments: list[str], *, timeout_seconds: float, label: str,
                        artifact_dir: Path = Path('.artifacts/browser')) -> int:
    if timeout_seconds <= 0:
        raise ValueError('browser timeout must be positive')
    options: dict[str, object] = {'start_new_session': True} if os.name != 'nt' else {
        'creationflags': getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0),
    }
    process: subprocess.Popen | None = None
    with _termination_handlers():
        try:
            process = subprocess.Popen(arguments, **options)  # type: ignore[call-overload]
            return process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            _write_timeout_artifact(artifact_dir, label, timeout_seconds)
            return 124
        except _TerminatedBySignal as error:
            return 128 + error.signum
        finally:
            if process is not None:
                stop_process_tree(process)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--timeout', type=float, required=True)
    parser.add_argument('--label', required=True)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('a browser command is required')
    return run_browser_command(command, timeout_seconds=args.timeout, label=args.label)


if __name__ == '__main__':
    raise SystemExit(main())
