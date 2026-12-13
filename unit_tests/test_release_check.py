"""Release checks exercise synthetic responses, never a live origin or DB."""

import json
import mimetypes
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import pytest

from scripts import release_check, task
from scripts.build_frontend import FRONTEND, ROOT, shell_asset_paths


def fixture_fetcher():
    manifest = json.loads((FRONTEND / "assets.json").read_text(encoding="utf-8"))
    assets = {url: name for url, name in shell_asset_paths(manifest)}
    assets["/service-worker.js"] = "service-worker.js"
    contract = {}
    for entry in json.loads((ROOT / "unit_tests/api_contract.json").read_text(encoding="utf-8")):
        method, path = entry.split(" ", 1)
        contract.setdefault(path, {})[method.lower()] = {}

    def fetch(path):
        if path in assets:
            name = assets[path]
            kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
            return 200, {"Content-Type": kind}, (FRONTEND / name).read_bytes()
        if path in ("/health/live", "/health/ready"):
            return 200, {}, json.dumps({"status": "ok", "schema_version": 16}).encode()
        if path == "/openapi.json":
            return 200, {}, json.dumps({"paths": contract}).encode()
        return 401, {}, b""
    return fetch


def test_release_check_accepts_only_matching_complete_public_shell():
    result = release_check.check_release(fixture_fetcher())
    expected_version = json.loads((FRONTEND / "assets.json").read_text(encoding="utf-8"))["version"]
    assert result["version"] == expected_version
    assert result["assets"] == 61


def _break_asset(failure, status, headers, body):
    """One shell asset served altered, with the wrong MIME type or unavailable."""
    if failure == "hash":
        body += b"// altered"
    if failure == "mime":
        headers = {"Content-Type": "text/html"}
    if failure == "http":
        status = 503
    return status, headers, body


def _break_response(failure, path, response):
    """The fixture response for path, broken the way the failure case names (SPEC-110: split out)."""
    status, headers, body = response
    if path.startswith("/app-api.js"):
        return _break_asset(failure, status, headers, body)
    if failure == "schema" and path == "/health/ready":
        body = b'{"status":"ok","schema_version":1}'
    if failure == "api" and path == "/openapi.json":
        body = b'{"paths":{}}'
    if failure == "auth" and path.startswith("/api/runs/year-summary"):
        status = 200
    if failure == "version" and path == "/":
        expected_version = json.loads((FRONTEND / "assets.json").read_text(encoding="utf-8"))["version"]
        body = body.replace(f'content="{expected_version}"'.encode(), b'content="0.0.0"')
    if failure == "module-mime" and path.startswith("/runtime/feature-lifecycle.mjs"):
        headers = {"Content-Type": "text/html"}
    return status, headers, body


@pytest.mark.parametrize("failure", ["hash", "mime", "http", "schema", "api", "auth", "version", "module-mime"])
def test_release_check_fails_closed_on_broken_deployments(failure):
    good = fixture_fetcher()
    with pytest.raises(ValueError):
        release_check.check_release(lambda path: _break_response(failure, path, good(path)))


@pytest.mark.parametrize("origin", ["http://example.com", "https://user:secret@example.com", "https://example.com/path", "https://example.com?token=secret"])
def test_release_origin_rejects_insecure_or_credentialed_targets(origin):
    with pytest.raises(ValueError):
        release_check.validate_origin(origin)


def test_release_task_requires_explicit_origin_and_never_skips_browsers(monkeypatch):
    with pytest.raises(task.TaskError, match="requires --base-url"):
        task.run_task("release-check")
    monkeypatch.setattr(task, "layout_dependencies_available", lambda: False)
    monkeypatch.setattr(task, "browser_probe", lambda: (False, "webkit cannot start"))
    with pytest.raises(task.TaskError, match=r"release-check needs Playwright Chromium/WebKit .*webkit cannot start"):
        task.run_task("release-check", base_url="https://example.com")
    monkeypatch.setattr(task, "layout_dependencies_available", lambda: True)
    run = Mock()
    monkeypatch.setattr(task, "run_checked", run)
    task.run_task("release-check", base_url="https://example.com")
    assert run.call_count == 2
    assert run.call_args.args[0].arguments[-2:] == ("--base-url", "https://example.com")


def test_browser_gate_failure_makes_the_release_command_fail(monkeypatch):
    import subprocess

    monkeypatch.setattr("sys.argv", ["release_check", "--base-url", "http://127.0.0.1:8000"])
    monkeypatch.setattr(release_check, "check_release", lambda fetcher: {"version": "4.0.1", "cache": "test", "assets": 51})
    run = Mock(side_effect=subprocess.CalledProcessError(1, ["node", "release_browser.cjs"]))
    monkeypatch.setattr(release_check.subprocess, "run", run)
    assert release_check.main() == 1


@contextmanager
def _loopback_server(routes):
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            status, headers, body = routes(self.path)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", hits
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize(
    ("path", "redirect_code"),
    [
        pytest.param("/ok-200", 302, id="302-to-200"),
        pytest.param("/api-401", 302, id="302-to-401"),
        pytest.param("/api-401", 307, id="307-to-401"),
        pytest.param("/hop-to-cross", 302, id="same-origin-hop-then-cross-401"),
    ],
)
def test_fetch_public_blocks_cross_origin_redirect_before_sending_request(path, redirect_code):
    def target_routes(req_path):
        if req_path == "/ok-200":
            return 200, {"Content-Type": "text/plain"}, b"target-ok"
        return 401, {"Content-Type": "application/json"}, b'{"detail":"unauthorized"}'

    with _loopback_server(target_routes) as (target_origin, target_hits):
        def origin_routes(req_path):
            if req_path == "/hop-to-cross":
                return 302, {"Location": "/api-401"}, b""
            return redirect_code, {"Location": f"{target_origin}{req_path}"}, b""

        with _loopback_server(origin_routes) as (origin, origin_hits):
            with pytest.raises(ValueError, match="release check refused a cross-origin redirect"):
                release_check.fetch_public(origin, path)
            assert origin_hits
            assert target_hits == []


@pytest.mark.parametrize(
    "location_template",
    [
        pytest.param("http://example.com/escape", id="non-https-external"),
        pytest.param("file:///etc/passwd", id="non-http-scheme"),
        pytest.param("http://user:pass@{host_port}/ok", id="credentialed-origin"),
    ],
)
def test_fetch_public_blocks_disallowed_redirect_targets(location_template):
    location_holder: list[str] = []

    def origin_routes(_req_path):
        return 302, {"Location": location_holder[0]}, b""

    with _loopback_server(origin_routes) as (origin, _hits):
        host_port = origin.removeprefix("http://")
        location_holder.append(location_template.format(host_port=host_port))
        with pytest.raises(ValueError, match="release check refused a cross-origin redirect"):
            release_check.fetch_public(origin, "/redirect")


def test_fetch_public_allows_same_origin_redirects_and_errors():
    origin_holder: list[str] = []

    def origin_routes(req_path):
        if req_path == "/rel-ok":
            return 302, {"Location": "/final-ok"}, b""
        if req_path == "/abs-401":
            return 302, {"Location": f"{origin_holder[0]}/final-401"}, b""
        if req_path == "/final-ok":
            return 200, {"Content-Type": "text/plain"}, b"ok"
        return 401, {"Content-Type": "application/json"}, b'{"detail":"unauthorized"}'

    with _loopback_server(origin_routes) as (origin, _hits):
        origin_holder.append(origin)
        status_ok, _, body_ok = release_check.fetch_public(origin, "/rel-ok")
        assert status_ok == 200
        assert body_ok == b"ok"

        status_401, _, body_401 = release_check.fetch_public(origin, "/abs-401")
        assert status_401 == 401
        assert body_401 == b""

        direct_401, _, direct_body = release_check.fetch_public(origin, "/final-401")
        assert direct_401 == 401
        assert direct_body == b""
