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


def browser_probe(root: Path, *, timeout: float = 120) -> tuple[bool, str]:
    """Launch the pinned Chromium and WebKit probe and return a concise result."""
    if shutil.which("node") is None:
        return False, "Node.js is not installed."
    if timeout <= 0:
        return False, "browser probe time budget exhausted."
    try:
        result = subprocess.run(
            ("node", "scripts/browser_probe.cjs"), cwd=root, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"browser probe could not run: {error}"
    lines = [line.strip() for line in (result.stderr + result.stdout).splitlines() if line.strip()]
    detail = lines[-1] if lines else "Playwright browsers are unavailable."
    return result.returncode == 0, detail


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
