"""Shared process and browser capability helpers for repository scripts."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

# Runs one command within a time limit and returns its exit code, stdout and stderr.
ProcessRunner = Callable[[tuple[str, ...], float], tuple[int, str, str]]


def browser_probe(root: Path, *, timeout: float = 120, run: ProcessRunner | None = None) -> tuple[bool, str]:
    """Launch the pinned Chromium and WebKit probe and return a concise result.

    ``run`` lets a caller that must not leave browsers behind reap the whole process tree.
    """
    if shutil.which("node") is None:
        return False, "Node.js is not installed."
    if timeout <= 0:
        return False, "browser probe time budget exhausted."
    command = ("node", "scripts/browser_probe.cjs")
    try:
        if run is not None:
            returncode, stdout, stderr = run(command, timeout)
        else:
            result = subprocess.run(
                command, cwd=root, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False,
            )
            returncode, stdout, stderr = result.returncode, result.stdout, result.stderr
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"browser probe could not run: {error}"
    lines = [line.strip() for line in (stderr + stdout).splitlines() if line.strip()]
    detail = lines[-1] if lines else "Playwright browsers are unavailable."
    return returncode == 0, detail


@contextmanager
def installed_signal_handlers(
    names: Iterable[str], handler: Callable[[int, object], None], *,
    main_thread_only: bool = False, preserve_ignored: Iterable[str] = (),
) -> Iterator[None]:
    """Temporarily install signal handlers and restore the prior handlers on exit."""
    if (os.name == "nt" and main_thread_only) or (main_thread_only and threading.current_thread() is not threading.main_thread()):
        yield
        return
    ignored = set(preserve_ignored)
    previous: list[tuple[int, object]] = []
    for name in names:
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        current = signal.getsignal(signum)
        if name in ignored and current == signal.SIG_IGN:
            continue
        previous.append((signum, current))
        signal.signal(signum, handler)
    try:
        yield
    finally:
        for signum, previous_handler in previous:
            signal.signal(signum, previous_handler)  # type: ignore[arg-type]
