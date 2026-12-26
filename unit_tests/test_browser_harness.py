"""Browser test harness invariants that keep E2E waits meaningful."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASYNC_WAIT = re.compile(r"waitForFunction\(\s*async\b")


def test_browser_waits_never_pass_async_predicates_to_wait_for_function():
    # Playwright treats the Promise returned by an async predicate as truthy and resolves
    # immediately, which let offline-queue checks race their IndexedDB writes (flaky WebKit CI).
    offenders = [
        f"{path.relative_to(ROOT)}:{number}"
        for folder in ("unit_tests", "scripts")
        for path in sorted((ROOT / folder).glob("*.cjs"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if ASYNC_WAIT.search(line)
    ]
    assert offenders == [], "use waitForAsync from unit_tests/browser_waits.cjs: " + ", ".join(offenders)


def test_offline_suites_refuse_connections_instead_of_dropping_them():
    """SPEC-173: WebKit retries a dropped connection and can hang on the last one; a refused one fails at once."""
    for name in ("frontend_workspace.cjs", "frontend_pwa.cjs"):
        source = (ROOT / "unit_tests" / name).read_text(encoding="utf-8")
        assert "await transport.setOffline(offline);" in source, name
        assert not re.search(r"\.destroy\(|closeAllConnections|\.listen\(", source), f"{name} goes offline only through offline_origin.cjs"
