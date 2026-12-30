"""Deployment and frontend guards for security-sensitive configuration."""

import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend import rate_limits
from backend.app_factory import http_exception_handler
from backend.database import configure_sqlite_connection

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_SOURCE = "\n".join(
    (PROJECT_ROOT / "frontend" / name).read_text(encoding="utf-8")
    for name in (
        "index.html",
        "styles.css",
        "app-boot.js",
        "app-state.js",
        "app-session.js",
        "app-api.js",
        "app-auth.js",
        "app-streams.js",
        "app-core.js",
        "app-agent.js",
        "app-reports.js",
        "app-runs.js",
        "app-strava.js",
        "app-run-insights.js",
        "app-shoes.js",
        "app-dashboard.js",
        "app-exports.js",
        "app-goals.js",
        "app-charts.js",
        "app-shoe-charts.js",
        "app-monthly-charts.js",
        "app-trend-charts.js",
        "app-spending.js",
        "app.js",
    )
)


def test_fly_deployment_enables_production_secret_checks():
    config = tomllib.loads((PROJECT_ROOT / "fly.toml").read_text(encoding="utf-8"))

    assert config["env"]["ENVIRONMENT"] == "production"
    assert config["env"].get("SEED_DATA") != "true"


def test_client_ip_header_is_only_trusted_on_fly():
    from dataclasses import replace

    from backend.settings import settings

    request = SimpleNamespace(
        headers={"fly-client-ip": "198.51.100.9"},
        client=SimpleNamespace(host="203.0.113.7"),
    )
    local, fly = replace(settings, fly_app_name=None), replace(settings, fly_app_name="running-shoes")
    assert rate_limits.client_key(request, local) == "203.0.113.7"
    assert rate_limits.client_key(request, fly) == "198.51.100.9"
    request.headers["fly-client-ip"] = "not-an-ip"
    assert rate_limits.client_key(request, fly) == "203.0.113.7"


@pytest.mark.parametrize(("address", "key"), [
    ("198.51.100.9", "198.51.100.9"),
    ("::ffff:198.51.100.9", "198.51.100.9"),
    ("2001:db8:0:1::1", "2001:db8:0:1::/64"),
    ("2001:0DB8:0:1:ffff:ffff:ffff:ffff", "2001:db8:0:1::/64"),
    ("2001:db8:0:2::1", "2001:db8:0:2::/64"),
    ("fe80::1%eth0", "fe80::/64"),
])
def test_ipv6_clients_are_keyed_by_their_64_prefix(address, key):
    """TENG-82: one IPv6 host picks any address in its /64; mapped IPv4 stays that IPv4 address."""
    from dataclasses import replace

    from backend.middleware import client_address
    from backend.settings import settings

    local, fly = replace(settings, fly_app_name=None), replace(settings, fly_app_name="running-shoes")
    assert client_address(address, "203.0.113.7", fly) == key
    assert client_address(None, address, local) == key, "a directly connected peer follows the same rule"


def test_docker_enables_production_secret_checks():
    source = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "ENV ENVIRONMENT=production" in source
    # SPEC-046: precompiled bytecode, since the runtime user cannot write __pycache__.
    assert source.index("RUN python -m compileall -q backend") > source.index("COPY backend backend/")


def test_sqlite_foreign_keys_are_enabled():
    test_engine = create_engine("sqlite://")
    event.listen(
        test_engine,
        "connect",
        lambda dbapi_connection, _record: configure_sqlite_connection(dbapi_connection),
    )
    with test_engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1


def test_http_exception_handler_preserves_protocol_headers():
    test_app = FastAPI()
    test_app.add_exception_handler(
        StarletteHTTPException,
        http_exception_handler,
    )

    @test_app.get("/limited")
    def limited():
        raise HTTPException(
            status_code=429,
            detail="slow down",
            headers={"Retry-After": "42"},
        )

    response = TestClient(test_app).get("/limited")
    assert response.status_code == 429
    assert response.headers["retry-after"] == "42"


def test_agent_frontend_handles_http_auth_and_non_sse_errors_before_streaming():
    source = FRONTEND_SOURCE

    fetch_start = source.index(
        "const res = await appApi.authenticatedFetch(appApi.API_BASE + '/agent/chat/stream'"
    )
    reader_start = source.index("readJsonEventStream(res", fetch_start)
    guarded_section = source[fetch_start:reader_start]

    adapter = (PROJECT_ROOT / "frontend/app-api.js").read_text(encoding="utf-8")
    guard = adapter[adapter.index("async function authenticatedFetch"):]
    guard = guard[:guard.index("async function readAuthenticatedBody")]
    assert guard.index("requireAuthSession(session);") < guard.index("response.status === 401")
    # SPEC-108: a 401 signs out through the event app-auth.js listens for.
    assert "window.dispatchEvent(new Event('auth-session-expired'));" in guard
    auth = (PROJECT_ROOT / "frontend/app-auth.js").read_text(encoding="utf-8")
    assert "window.addEventListener('auth-session-expired', () => { clearAuth(); showLoginView(); });" in auth
    assert "isCurrentRequest()" in guarded_section
    stream_adapter = (PROJECT_ROOT / "frontend/app-streams.js").read_text(encoding="utf-8")
    assert stream_adapter.index("!response.ok") < stream_adapter.index("response.body.getReader()")
    assert "text/event-stream" in stream_adapter
    assert "!response.body" in stream_adapter


def test_agent_frontend_distinguishes_failed_tools_from_completed_tools():
    source = FRONTEND_SOURCE

    assert "event.ok === false" in source
    assert "tool-item.failed" in source
    assert "搜尋服務暫時無法" not in source  # message comes from the backend event


def test_agent_frontend_always_discloses_web_search_usage():
    source = FRONTEND_SOURCE

    assert "webSearchAttempted" in source
    assert "webSearchSucceeded" in source
    assert "本輪已即時搜尋" in source
    assert "本輪使用近期網路搜尋快取" in source
    assert "本輪不需要網路搜尋" in source
    assert "網路搜尋失敗，本則回答沒有可驗證的即時網路資料" in source
    assert "event.type === 'source_summary'" in source
    assert "url.protocol !== 'http:' && url.protocol !== 'https:'" in source
    assert "link.rel = 'noopener noreferrer'" in source


def test_run_log_frontend_keeps_calendar_actions_and_select_state_safe():
    source = FRONTEND_SOURCE

    assert 'id="run-calendar"' in source
    assert "Array.from({length:daysInMonth}" in source
    assert 'data-click="select-calendar-date" data-date="${date}"' in source
    assert 'data-click="open-run" data-run-id="${run.id}"' in source
    assert 'id="run-shoe-legend"' in source
    assert "percentage.toFixed(1)" in source
    assert "km.toFixed(2)} km" in source
    assert "async function loadStravaHistory()" in source
    assert "appResources.store.read('strava-history'" in source
    assert "appApi.apiGet('/runs/import/strava/history')" in source
    assert "載入 Strava 匯入歷史失敗:" in source
    assert "id === 'edit-run-shoe' && selectedId !== null" in source
    assert "原鞋款已刪除，請重新選擇" in source
    assert "document.getElementById('run-date').value = appCalendar.localDateISO()" in source
    # refreshDateLimits (app-dates.js, covered by account-timezone.test.cjs) sets every date input's max.
    assert "appDates.refreshDateLimits();  // every date input's max" in source
    assert "跑步日期不可晚於今天" in source
    assert "document.getElementById('run-month').value = appCalendar.localDateISO().slice(0, 7)" in source


def test_strava_upload_lets_browser_set_multipart_content_type():
    upload_source = (PROJECT_ROOT / "frontend" / "app-api.js").read_text(
        encoding="utf-8"
    ).split("async function apiUpload", 1)[1]

    assert "new FormData()" in upload_source
    assert "headers: authHeaders()" not in upload_source
    assert "headers['Authorization']" in upload_source


def test_strava_frontend_uses_account_range_and_automatic_mileage_sync():
    source = FRONTEND_SOURCE

    # SPEC-134: the remembered range belongs to the account ID, not to the name.
    assert "strava-import-range:aid:${account}" in source
    assert "strava-import-range:${currentUser" not in source
    assert 'id="strava-start-date" type="date" value=' not in source
    assert 'id="strava-end-date" type="date" value=' not in source
    assert 'id="strava-sync-mileage"' not in source
    assert "sync_shoe_mileage" not in source
    assert "只有新活動會加入跑鞋里程與對應月份的月跑量" in source


def test_run_log_is_the_first_and_default_tab():
    source = FRONTEND_SOURCE
    tabs = source.split('<div class="tabs"', 1)[1].split("</div>", 1)[0]

    assert tabs.index('data-tab="runs"') < tabs.index('data-tab="shoes"')
    assert 'class="tab active"' in tabs
    assert 'data-tab="runs"' in tabs
    assert "tab.dataset.tab === 'runs'" in source


def test_strava_frontend_discards_stale_preview_responses():
    source = FRONTEND_SOURCE

    assert "new AbortController()" in source
    assert "!stravaController.acceptPreview(operation, preview, inputKey)" in source
    assert "key: stravaInputKey(file, startDate, endDate, includeWalks)" in source
    assert "stravaController.state.key !== key" in source
    assert "file.size > 10 * 1024 * 1024" in source


def test_docker_context_excludes_sqlite_sidecars_and_database_backups():
    from fnmatch import fnmatchcase
    from pathlib import Path

    patterns = (Path(__file__).resolve().parents[1] / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for artifact in ("shoes.db", "shoes.db-wal", "shoes.db-shm", "shoes.db.local-snapshot.bak"):
        assert any(fnmatchcase(artifact, pattern) for pattern in patterns), artifact
    assert "backups/" in patterns


def test_rate_limit_windows_never_outlive_bucket_retention():
    """v4.7.1: a cooldown longer than bucket retention would be silently cut short."""
    from backend import rate_limits
    from backend.settings import (
        DAILY_WINDOW_SECONDS,
        MAX_MODEL_REFRESH_COOLDOWN_SECONDS,
        RATE_LIMIT_BUCKET_RETENTION_SECONDS,
        Settings,
    )

    long = Settings.from_env({"MODEL_REFRESH_COOLDOWN_SECONDS": "7200"})
    assert long.model_refresh_cooldown_seconds == MAX_MODEL_REFRESH_COOLDOWN_SECONDS
    assert MAX_MODEL_REFRESH_COOLDOWN_SECONDS <= RATE_LIMIT_BUCKET_RETENTION_SECONDS
    # SPEC-071: the daily AI budget must survive the stale-bucket cleanup.
    assert DAILY_WINDOW_SECONDS <= RATE_LIMIT_BUCKET_RETENTION_SECONDS
    assert Settings.from_env({"MODEL_REFRESH_COOLDOWN_SECONDS": "90"}).model_refresh_cooldown_seconds == 90
    assert rate_limits.STALE_BUCKET_SECONDS == RATE_LIMIT_BUCKET_RETENTION_SECONDS
    assert rate_limits.LOGIN_FAILURE_WINDOW_SECONDS <= RATE_LIMIT_BUCKET_RETENTION_SECONDS


def test_an_empty_number_setting_uses_its_default_and_a_wrong_one_is_named():
    from backend.settings import Settings

    names = {"MAX_RUNS_PER_USER": "", "SMTP_PORT": " ", "LLM_MAX_OUTPUT_TOKENS": "", "MODEL_REFRESH_COOLDOWN_SECONDS": ""}
    assert Settings.from_env(names) == Settings.from_env({})
    assert Settings.from_env({"LLM_MAX_OUTPUT_TOKENS": "1"}).llm_max_output_tokens == 256
    with pytest.raises(ValueError, match=r"^SMTP_PORT must be a whole number$"):
        Settings.from_env({"SMTP_PORT": "secret-pasted-here"})


def test_fly_caps_concurrent_requests_on_the_single_small_machine():
    """SPEC-073: Fly's proxy sheds a flood before it exhausts the 256 MB machine."""
    config = tomllib.loads((PROJECT_ROOT / "fly.toml").read_text(encoding="utf-8"))
    concurrency = config["http_service"]["concurrency"]
    assert concurrency["type"] == "requests"
    assert 0 < concurrency["soft_limit"] <= concurrency["hard_limit"] <= 100


def test_fly_suspends_the_idle_machine_within_suspend_requirements():
    """SPEC-099: an idle machine is suspended (fast resume) and still starts on demand."""
    config = tomllib.loads((PROJECT_ROOT / "fly.toml").read_text(encoding="utf-8"))
    service = config["http_service"]
    assert service["auto_stop_machines"] == "suspend"
    assert service["auto_start_machines"] is True
    assert service["min_machines_running"] == 0
    # Fly only suspends machines with at most 2 GB of memory, no swap and no schedule.
    vm = config["vm"][0]
    assert int(vm["memory"].removesuffix("mb")) <= 2048
    assert "swap_size_mb" not in config
    assert "schedule" not in vm


def test_api_request_limiter_resets_each_minute_and_stays_bounded():
    from backend.middleware import ApiRequestLimiter

    limiter = ApiRequestLimiter(max_clients=3)
    assert [limiter.take("a", 2, now=0.0), limiter.take("a", 2, now=1.0)] == [None, None]
    assert limiter.take("a", 2, now=10.0) == 51, "Retry-After counts down to the window end"
    assert limiter.take("b", 2, now=10.0) is None, "addresses have separate budgets"
    assert limiter.take("a", 2, now=60.0) is None, "a new minute starts a new window"
    for key in ("c", "d", "e"):
        limiter.take(key, 2, now=61.0)
    assert len(limiter) == 3, "the oldest addresses are dropped first"
