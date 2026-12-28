"""TENG-88: a successful password reset lifts the account's login lockout, and nothing else does."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from backend import models, rate_limits
from backend.credentials import get_password_hash
from backend.dependencies import get_db
from backend.main import app
from backend.services import accounts

PASSWORD = "pass1234"
NEW_PASSWORD = "brand-new-pass"
FAILURE_SCOPES = ("auth-failure-client", "auth-failure-account")


@pytest.fixture
def outbox(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr(app.state, "mailer", lambda to, subject, body: sent.append(subject))
    return sent


@pytest.fixture
def client(db, monkeypatch):
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as test_client:
        monkeypatch.setattr(app.state, "settings", replace(
            app.state.settings, admin_usernames=frozenset({"boss"}), fly_app_name="running-shoes",
            auth_rate_limit_per_minute=1000, auth_global_rate_limit_per_minute=1000))
        yield test_client
    app.dependency_overrides.clear()


def _add_user(db, username, email=None):
    db.add(models.User(username=username, email=email, hashed_password=get_password_hash(PASSWORD)))
    db.commit()


def _login(client, username, password, address="198.51.100.61"):
    return client.post("/api/auth/login", headers={"Fly-Client-IP": address},
                       json={"username": username, "password": password})


def _lock(client, username, address="198.51.100.61"):
    for _ in range(rate_limits.LOGIN_FAILURE_LIMIT):
        assert _login(client, username, "wrong-pass", address).status_code == 401
    assert _login(client, username, PASSWORD, address).status_code == 429


def _emailed_code(client, outbox, identifier):
    assert client.post("/api/auth/password-reset/request", json={"identifier": identifier}).status_code == 200
    return outbox[-1][-6:]


def _confirm(client, identifier, code):
    return client.post("/api/auth/password-reset/confirm",
                       json={"identifier": identifier, "code": code, "new_password": NEW_PASSWORD})


def _failures(db):
    db.expire_all()
    rows = db.query(models.RateLimitBucket).filter(models.RateLimitBucket.scope.in_(FAILURE_SCOPES))
    return {(row.scope, row.bucket_key): row.event_count for row in rows}


@pytest.mark.parametrize("identifier", ["RUNNER", "runner@example.com"])
def test_an_email_reset_lifts_the_lockout_from_every_address(client, db, outbox, identifier):
    _add_user(db, "Runner", "runner@example.com")
    _lock(client, "runner")
    _lock(client, "RUNNER", "2001:db8:0:1::1")
    assert _confirm(client, identifier, _emailed_code(client, outbox, identifier)).status_code == 200
    assert _failures(db) == {}
    for address in ("198.51.100.61", "2001:db8:0:1::1"):
        assert _login(client, "runner", NEW_PASSWORD, address).status_code == 200


def test_an_admin_reset_lifts_an_account_wide_lockout(client, db, monkeypatch):
    monkeypatch.setattr(rate_limits, "ACCOUNT_FAILURE_LIMIT", rate_limits.LOGIN_FAILURE_LIMIT)
    _add_user(db, "Runner")
    _add_user(db, "boss")
    admin = {"Authorization": f"Bearer {_login(client, 'boss', PASSWORD).json()['access_token']}"}
    _lock(client, "runner")
    assert _login(client, "runner", PASSWORD, "198.51.100.62").status_code == 429, "locked everywhere"
    reset = client.post("/api/admin/reset-password", headers=admin, json={"username": "runner"})
    assert reset.status_code == 200
    assert _login(client, "runner", reset.json()["temporary_password"]).status_code == 200


def test_a_refused_reset_keeps_the_lockout(client, db, outbox):
    _add_user(db, "runner", "runner@example.com")
    _lock(client, "runner")
    before = _failures(db)
    code = _emailed_code(client, outbox, "runner")
    wrong = "000000" if code != "000000" else "111111"
    assert _confirm(client, "runner", wrong).status_code == 400
    # The right code no longer counts once the address it was sent to is not the account's.
    db.query(models.User).filter_by(username="runner").update({models.User.email: "new@example.com"})
    db.commit()
    assert _confirm(client, "runner", code).status_code == 400
    assert _failures(db) == before
    assert _login(client, "runner", PASSWORD).status_code == 429


@pytest.mark.parametrize("reset_name", ["a_b", "a%b", "b", "a|b"])
def test_a_reset_leaves_the_failures_of_similar_names_alone(client, db, reset_name):
    """Names may hold "|" and LIKE wildcards; only the exact account is cleared."""
    names = ["a_b", "a%b", "axb", "b", "a|b", "x|a|b"]
    for name in names:
        _add_user(db, name)
        assert _login(client, name, "wrong-pass").status_code == 401
    before = _failures(db)
    assert len(before) == 2 * len(names)
    accounts.admin_reset_password(db, reset_name)
    cleared = {("auth-failure-account", reset_name), ("auth-failure-client", f"198.51.100.61|{reset_name}")}
    assert set(before) - set(_failures(db)) == cleared
