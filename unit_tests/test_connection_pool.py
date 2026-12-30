"""TENG-87: no request waits for a second connection of the pool its own session holds.

The other test databases share one connection (``StaticPool``), which hides this. Here the
request pool has a single connection and gives up quickly, so needing a second one, or holding
the only one while bcrypt runs, fails instead of merely being slow.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend import llm, models
from backend.app_factory import create_app
from backend.credentials import get_password_hash
from backend.database import (
    RATE_LIMIT_POOL_SIZE,
    create_database_engine,
    create_rate_limit_engine,
)
from backend.routers import agent as agent_routes
from backend.routers import reports as report_routes
from backend.services import accounts
from backend.settings import settings
from unit_tests.token_helpers import token_for

SECRET = "synthetic-connection-pool-key-over-32-bytes"
PASSWORD = "pass1234"
SIMULTANEOUS = 8
STRAVA_CSV = "Activity ID,Activity Date,Activity Name,Activity Type,Distance,Activity Gear\n"


@pytest.fixture
def one_connection(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>shell</title>", encoding="utf-8")
    config = replace(settings, seed_data=False, frontend_dir=tmp_path, secret_key=SECRET,
                     admin_usernames=frozenset({"admin"}))
    engine = create_database_engine(f"sqlite:///{tmp_path / 'pool.sqlite'}",
                                    pool_size=1, max_overflow=0, pool_timeout=1)
    sessions = sessionmaker(bind=engine, autoflush=False)
    app = create_app(config, db_engine=engine, session_factory=sessions)
    app.state.mailer = lambda *_message: None
    with TestClient(app, raise_server_exceptions=False) as client:
        with sessions() as db:
            users = [models.User(username=name, hashed_password=get_password_hash(PASSWORD),
                                 email=f"{name}@example.com") for name in ("runner", "admin")]
            db.add_all(users)
            db.commit()
            runner, admin = ({"Authorization": f"Bearer {token_for(user, secret_key=SECRET)}"} for user in users)
        yield SimpleNamespace(client=client, sessions=sessions, runner=runner, admin=admin)


def failures(app, account: str) -> int:
    with app.sessions() as db:
        return db.query(models.RateLimitBucket.event_count).filter_by(
            scope="auth-failure-account", bucket_key=account).scalar() or 0


ROUTES = [
    ("/api/auth/login", {"username": "runner", "password": "wrong-password"}, 401),
    ("/api/auth/login", {"username": "nobody", "password": "wrong-password"}, 401),
    ("/api/auth/login", {"username": "runner", "password": PASSWORD}, 200),
    ("/api/auth/change-password",
     {"username": "runner", "old_password": "wrong-password", "new_password": "pass12345"}, 401),
    ("/api/auth/change-password",
     {"username": "nobody", "old_password": "wrong-password", "new_password": "pass12345"}, 401),
    ("/api/auth/change-password",
     {"username": "runner", "old_password": PASSWORD, "new_password": "pass12345"}, 200),
    ("/api/auth/delete-account", {"password": "wrong-password"}, 400),
    ("/api/auth/delete-account", {"password": PASSWORD}, 200),
    ("/api/auth/email/request", {"email": "new@example.com"}, 200),
    ("/api/auth/email/confirm", {"code": "000000"}, 400),
    ("/api/auth/password-reset/request", {"identifier": "runner"}, 200),
    ("/api/auth/password-reset/confirm",
     {"identifier": "runner", "code": "000000", "new_password": "pass12345"}, 400),
    ("/api/admin/reset-password", {"username": "runner"}, 200),
]


@pytest.mark.parametrize(("path", "payload", "status"), ROUTES)
def test_account_routes_need_only_one_request_connection(one_connection, path, payload, status):
    headers = one_connection.admin if path.startswith("/api/admin/") else one_connection.runner
    response = one_connection.client.post(path, json=payload, headers=headers)
    assert response.status_code == status, response.text


def test_the_readiness_check_needs_only_one_request_connection(one_connection):
    ready = one_connection.client.get("/health/ready")
    assert ready.status_code == 200, ready.text


def test_ai_routes_need_only_one_request_connection(one_connection, monkeypatch):
    monkeypatch.setattr(llm, "resolve_allowed_model", lambda _provider, _model: "synthetic/model:free")
    monkeypatch.setattr(llm, "list_providers", lambda **_options: [])
    monkeypatch.setattr(agent_routes.agent_service, "run_agent_stream", lambda **_options: iter(["data: {}\n\n"]))
    monkeypatch.setattr(report_routes, "stream_report_text", lambda _model, _stats: iter(["報告"]))
    post = one_connection.client.post
    assert post("/api/agent/models/refresh", headers=one_connection.runner).status_code == 200
    chat = post("/api/agent/chat/stream", headers=one_connection.runner, json={"user_message": "嗨"})
    assert chat.status_code == 200
    report = post("/api/reports/generate", headers=one_connection.runner, json={"year": 2026, "month": 1})
    assert report.status_code == 200
    assert '"type": "done"' in report.text


def test_upload_routes_need_only_one_request_connection(one_connection):
    post = one_connection.client.post
    files = {"file": ("activities.csv", STRAVA_CSV, "text/csv")}
    for path in ("/api/runs/import/strava/preview", "/api/runs/import/strava"):
        response = post(path, headers=one_connection.runner, files=files)
        assert response.status_code == 200, response.text
    # Not an archive: refused by the parser, after the limit was counted.
    refused = post("/api/account-restore/preview", headers=one_connection.runner, content=json.dumps({}))
    assert refused.status_code == 400, refused.text


def simultaneously(monkeypatch, request):
    """Send SIMULTANEOUS requests that all sit in the password check at the same moment."""
    everyone_checking = Barrier(SIMULTANEOUS)
    verify = accounts.verify_password

    def checked_together(*arguments):
        everyone_checking.wait(timeout=5)
        return verify(*arguments)

    monkeypatch.setattr(accounts, "verify_password", checked_together)
    with ThreadPoolExecutor(SIMULTANEOUS) as pool:
        return [response.status_code for response in pool.map(lambda _index: request(), range(SIMULTANEOUS))]


@pytest.mark.parametrize("username", ["runner", "nobody"])
def test_simultaneous_failed_logins_all_answer_and_are_all_counted(one_connection, monkeypatch, username):
    """More failed logins than connections: each used to hold one while waiting for another."""
    statuses = simultaneously(monkeypatch, lambda: one_connection.client.post(
        "/api/auth/login", json={"username": username, "password": "wrong-password"}))
    assert statuses == [401] * SIMULTANEOUS
    assert failures(one_connection, username) == SIMULTANEOUS
    assert one_connection.client.get("/health/ready").status_code == 200


@pytest.mark.parametrize(("path", "payload", "status"), [
    ("/api/auth/change-password",
     {"username": "runner", "old_password": "wrong-password", "new_password": "pass12345"}, 401),
    ("/api/auth/delete-account", {"password": "wrong-password"}, 400),
])
def test_other_password_checks_hold_no_connection_either(one_connection, monkeypatch, path, payload, status):
    statuses = simultaneously(monkeypatch, lambda: one_connection.client.post(
        path, json=payload, headers=one_connection.runner))
    assert statuses == [status] * SIMULTANEOUS
    assert failures(one_connection, "runner") == SIMULTANEOUS


def test_throttling_has_its_own_small_pool_on_the_same_database(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'limits.sqlite'}")
    limits = create_rate_limit_engine(engine)
    assert limits is not engine
    assert limits.pool is not engine.pool
    assert limits.url == engine.url
    assert limits.pool.size() == RATE_LIMIT_POOL_SIZE
    with limits.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 30_000


def test_an_in_memory_database_keeps_one_engine():
    """A second engine would open a different, empty in-memory database."""
    for url in ("sqlite://", "sqlite:///:memory:"):
        engine = create_engine(url)
        assert create_rate_limit_engine(engine) is engine


def test_ai_routes_hold_no_connection_while_the_model_list_is_fetched(one_connection, monkeypatch):
    """SPEC-192: OpenRouter may take 30 seconds; every other request would wait for the pool."""
    fetches = []

    def fetch(*_arguments, **_options):
        with one_connection.sessions() as other_request:  # waits one second, then fails
            fetches.append(other_request.query(models.User.id).count())
        return "synthetic/model:free"

    monkeypatch.setattr(llm, "resolve_allowed_model", fetch)
    monkeypatch.setattr(llm, "list_providers", lambda **options: [fetch(**options)])
    monkeypatch.setattr(agent_routes.agent_service, "run_agent_stream", lambda **_options: iter(["data: {}\n\n"]))
    monkeypatch.setattr(report_routes, "stream_report_text", lambda _model, _stats: iter(["報告"]))
    headers = one_connection.runner
    answers = [
        one_connection.client.get("/api/agent/providers", headers=headers),
        one_connection.client.post("/api/agent/models/refresh", headers=headers),
        one_connection.client.post("/api/agent/chat/stream", headers=headers, json={"user_message": "嗨"}),
        one_connection.client.post("/api/reports/generate", headers=headers, json={"year": 2026, "month": 1}),
    ]
    assert [answer.status_code for answer in answers] == [200] * 4
    assert fetches == [2] * 4
