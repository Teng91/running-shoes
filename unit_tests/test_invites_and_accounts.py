"""SPEC-075: invite-only registration, admin help, case-insensitive names and account deletion."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker

from backend import models
from backend.credentials import decode_access_token, get_password_hash
from backend.database import configure_sqlite_connection
from backend.dependencies import get_db
from backend.main import app
from backend.migrations import run_startup_migrations, schema_version
from backend.services import accounts
from backend.settings import Settings
from unit_tests.token_helpers import create_access_token

PASSWORD = "pass1234"


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _settings(monkeypatch, **values):
    monkeypatch.setattr(app.state, "settings", replace(app.state.settings, **values))


def _login(client, username, password=PASSWORD):
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _register(client, username, invite_code=""):
    return client.post("/api/auth/register",
                       json={"username": username, "password": PASSWORD, "invite_code": invite_code})


def _admin(client, db, monkeypatch, name="Demo"):
    db.add(models.User(username=name, hashed_password=get_password_hash(PASSWORD)))
    db.commit()
    _settings(monkeypatch, admin_usernames=frozenset({name.casefold()}))
    return _login(client, name)


def test_settings_default_to_invite_only_and_fail_closed():
    assert Settings.from_env({}).registration_mode == "invite"
    assert Settings.from_env({"REGISTRATION_MODE": " OPEN "}).registration_mode == "open"
    assert Settings.from_env({"REGISTRATION_MODE": "typo"}).registration_mode == "closed"
    admins = Settings.from_env({"ADMIN_USERNAMES": "Demo, ,Friend"})
    assert admins.is_admin("demo") and admins.is_admin("FRIEND") and not admins.is_admin("other")
    assert Settings.from_env({}).agent_daily_limit_per_user == 20


def test_invite_only_registration_spends_one_use_and_rejects_every_bad_code(client, db, monkeypatch):
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite")
    assert client.get("/api/auth/registration").json()["mode"] == "invite"
    assert _register(client, "nocode").json()["detail"] == "Invalid invite code"

    created = client.post("/api/admin/invites", headers=headers, json={"note": "給跑友", "max_uses": 1, "days": 7})
    assert created.status_code == 200
    code = created.json()["code"]
    assert len(code) == 9 and code[4] == "-"
    assert "code" not in client.get("/api/admin/invites", headers=headers).json()[0], "codes are shown only once"
    assert db.query(models.Invite).one().code_hash != code

    assert _register(client, "Demo", code).json()["detail"] == "Username already registered"
    assert db.query(models.Invite).one().used_count == 0, "a failed sign-up does not spend the invite"
    assert _register(client, "Friend", code.lower().replace("-", " ")).status_code == 200, "codes ignore case and spacing"
    assert _register(client, "third", code).json()["detail"] == "Invalid invite code", "single use"
    listed = client.get("/api/admin/invites", headers=headers).json()[0]
    assert (listed["used_count"], listed["active"], listed["note"]) == (1, False, "給跑友")


def test_revoked_and_expired_invites_are_rejected(client, db, monkeypatch):
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite")
    revoked = client.post("/api/admin/invites", headers=headers, json={"max_uses": 5}).json()
    assert client.delete(f"/api/admin/invites/{revoked['id']}", headers=headers).json()["revoked"] is True
    assert _register(client, "late", revoked["code"]).status_code == 400
    expired = client.post("/api/admin/invites", headers=headers, json={"max_uses": 5}).json()
    db.query(models.Invite).filter_by(id=expired["id"]).update(
        {"expires_at": datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)})
    db.commit()
    assert _register(client, "late", expired["code"]).status_code == 400
    assert client.delete("/api/admin/invites/999", headers=headers).status_code == 404


def test_closed_registration_and_open_mode(client, monkeypatch):
    _settings(monkeypatch, registration_mode="closed")
    assert client.get("/api/auth/registration").json()["mode"] == "closed"
    assert _register(client, "anyone").json()["detail"] == "Registration is closed"
    _settings(monkeypatch, registration_mode="open")
    assert _register(client, "anyone").status_code == 200


def test_only_admins_reach_admin_routes_and_me_says_who_is_admin(client, db, monkeypatch):
    admin = _admin(client, db, monkeypatch)
    _register(client, "member")
    member = _login(client, "member")
    for method, path in (("get", "/api/admin/invites"), ("post", "/api/admin/invites"),
                         ("delete", "/api/admin/invites/1"), ("post", "/api/admin/reset-password")):
        kwargs = {"json": {"username": "Demo"}} if path.endswith("reset-password") else {}
        if method == "post" and path.endswith("invites"):
            kwargs = {"json": {}}
        refused = getattr(client, method)(path, headers=member, **kwargs)
        assert refused.status_code == 403, path
        # SPEC-087: the error code says what happened; it used to call every 403 "capacity".
        assert refused.json()["error"] == {"code": "forbidden", "message": "Admin only"}, path
    assert client.get("/api/admin/invites").status_code == 401
    assert client.get("/api/auth/me", headers=admin).json()["is_admin"] is True
    assert client.get("/api/auth/me", headers=member).json()["is_admin"] is False


def test_admin_reset_gives_a_temporary_password_and_ends_old_sessions(client, db, monkeypatch):
    admin = _admin(client, db, monkeypatch)
    _register(client, "Forgetful")
    old_session = _login(client, "Forgetful")
    reset = client.post("/api/admin/reset-password", headers=admin, json={"username": "forgetful"})
    assert reset.status_code == 200 and reset.json()["username"] == "Forgetful"
    temporary = reset.json()["temporary_password"]
    assert len(temporary) >= 12
    assert client.get("/api/auth/me", headers=old_session).status_code == 401
    assert client.post("/api/auth/login", json={"username": "Forgetful", "password": PASSWORD}).status_code == 401
    _login(client, "Forgetful", temporary)
    missing = client.post("/api/admin/reset-password", headers=admin, json={"username": "ghost"})
    assert missing.status_code == 404


def test_usernames_are_case_insensitive_for_sign_up_login_and_lockout(client, db):
    assert _register(client, "Runner").status_code == 200
    assert _register(client, "RUNNER").json()["detail"] == "Username already registered"
    headers = _login(client, "rUnNeR")
    assert client.get("/api/auth/me", headers=headers).json()["username"] == "Runner"
    for variant in ("runner", "RUNNER", "Runner"):
        client.post("/api/auth/login", json={"username": variant, "password": "wrong-pass"})
    bucket = db.query(models.RateLimitBucket).filter_by(scope="auth-failure-account", bucket_key="runner").one()
    assert bucket.event_count == 3, "changing case does not dodge the lockout"


def test_deleting_an_account_removes_every_row_it_owns_and_nothing_else(client, db):
    _register(client, "leaver")
    _register(client, "stayer")
    leaver, stayer = _login(client, "leaver"), _login(client, "stayer")
    for headers in (leaver, stayer):
        shoe = client.post("/api/shoes", headers=headers, json={"brand": "A", "model": "B", "date": "2026-01-01"}).json()
        assert client.post("/api/runs", headers=headers, json={"date": "2026-02-01", "km": 5, "shoe_id": shoe["id"]}).status_code == 200
        assert client.put("/api/running-goal", headers=headers, json={"start_year": 2026, "monthly_km": 100, "yearly_km": 1200}).status_code == 200
    leaver_id = db.query(models.User).filter_by(username="leaver").one().id

    wrong = client.post("/api/auth/delete-account", headers=leaver, json={"password": "wrong-pass"})
    assert wrong.status_code == 400 and wrong.json()["detail"] == "Incorrect password"
    assert client.post("/api/auth/delete-account", headers=leaver, json={"password": PASSWORD}).status_code == 200

    db.expire_all()
    assert db.query(models.User).filter_by(id=leaver_id).first() is None
    for table in accounts._account_tables():
        count = db.execute(text(f"SELECT count(*) FROM {table.name} WHERE user_id = :id"), {"id": leaver_id}).scalar()
        assert count == 0, table.name
    assert client.get("/api/auth/me", headers=leaver).status_code == 401
    assert len(client.get("/api/shoes/active", headers=stayer).json()) == 1
    assert client.post("/api/auth/login", json={"username": "leaver", "password": PASSWORD}).status_code == 401


def _name_index(engine) -> bool:
    # SQLAlchemy's inspector skips expression indexes, so ask SQLite directly.
    with engine.connect() as connection:
        return connection.execute(text(
            "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'uq_users_username_lower'"
        )).first() is not None


def _engine(tmp_path, name):
    engine = create_engine(f"sqlite:///{tmp_path / name}", connect_args={"check_same_thread": False})
    event.listen(engine, "connect", lambda connection, _: configure_sqlite_connection(connection))
    return engine, sessionmaker(bind=engine, autoflush=False)


def test_schema_eleven_adds_invites_and_a_case_insensitive_name_index_then_rolls_back(tmp_path):
    engine, sessions = _engine(tmp_path, "schema11.sqlite")
    run_startup_migrations(engine, sessions)
    assert schema_version(engine) == 17
    assert "invites" in inspect(engine).get_table_names()
    assert _name_index(engine)
    script = Path("scripts/rollback_schema_eleven.sql").read_text(encoding="utf-8")
    connection = engine.raw_connection()
    try:
        connection.executescript(Path("scripts/rollback_schema_seventeen.sql").read_text(encoding="utf-8"))
        connection.executescript(Path("scripts/rollback_schema_sixteen.sql").read_text(encoding="utf-8"))
        connection.executescript(Path("scripts/rollback_schema_fifteen.sql").read_text(encoding="utf-8"))
        connection.executescript(Path("scripts/rollback_schema_fourteen.sql").read_text(encoding="utf-8"))
        connection.executescript(Path("scripts/rollback_schema_thirteen.sql").read_text(encoding="utf-8"))
        connection.executescript(Path("scripts/rollback_schema_twelve.sql").read_text(encoding="utf-8"))
        connection.executescript(script)
        with pytest.raises(Exception, match="CHECK constraint failed"):
            connection.executescript(script)
        connection.rollback()
    finally:
        connection.close()
    assert schema_version(engine) == 10
    assert not _name_index(engine)
    run_startup_migrations(engine, sessions)
    assert schema_version(engine) == 17
    engine.dispose()


def test_schema_eleven_skips_the_name_index_when_old_accounts_differ_only_by_case(tmp_path):
    engine, sessions = _engine(tmp_path, "collide.sqlite")
    run_startup_migrations(engine, sessions)
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX uq_users_username_lower"))
        connection.execute(text("UPDATE schema_metadata SET value = '10' WHERE key = 'schema_version'"))
    with sessions() as db:
        db.add_all([models.User(username="Same", hashed_password="x"), models.User(username="same", hashed_password="x")])
        db.commit()
    run_startup_migrations(engine, sessions)
    assert schema_version(engine) == 17, "startup still succeeds"
    assert not _name_index(engine)
    engine.dispose()


def test_admin_can_choose_a_memorable_invite_code(client, db, monkeypatch):
    """SPEC-076: a custom code such as "RUNNER24" works case-insensitively and stays unique."""
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite")
    created = client.post("/api/admin/invites", headers=headers, json={"code": "RUNNER24", "max_uses": 2})
    assert created.status_code == 200 and created.json()["code"] == "RUNNER24"
    assert client.post("/api/admin/invites", headers=headers, json={"code": "runner24"}).json()["detail"] \
        == "Invite code already exists"
    for bad in ("ab1", "x" * 21, "跑鞋跑鞋跑鞋"):
        assert client.post("/api/admin/invites", headers=headers, json={"code": bad}).status_code == 400, bad
    assert _register(client, "friend", "runner24").status_code == 200
    assert _register(client, "friend2", " RUNNER24 ").status_code == 200
    assert _register(client, "friend3", "RUNNER24").json()["detail"] == "Invalid invite code", "two uses only"


def test_twenty_character_custom_code_registers_with_hyphens_and_spaces(client, db, monkeypatch):
    """TENG-19: sign-up accepts the same 24-character input that invite creation accepts."""
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite")
    hyphenated = "ABCD-EFGH-IJKL-MNOP-QRST"
    created = client.post("/api/admin/invites", headers=headers, json={"code": hyphenated, "max_uses": 2})
    assert created.status_code == 200 and created.json()["code"] == "ABCDEFGHIJKLMNOPQRST"
    assert _register(client, "dashes", hyphenated).status_code == 200
    assert _register(client, "spaces", "abcd efgh ijkl mnop qrst").status_code == 200
    assert _register(client, "toolong", hyphenated + "X").status_code == 422, "input bound still enforced"


def test_an_invite_cannot_claim_an_admin_name_that_is_not_registered(client, db, monkeypatch):
    """SPEC-085: admin rights follow the name, so an invitee must not be able to take a free admin name."""
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite", admin_usernames=frozenset({"demo", "boss"}))
    code = client.post("/api/admin/invites", headers=headers, json={"max_uses": 2}).json()["code"]
    claimed = _register(client, " BOSS ", code)
    assert claimed.status_code == 400 and claimed.json()["detail"] == "Username already registered", \
        "the same answer as a taken name, so sign-up does not reveal admin names"
    assert db.query(models.Invite).one().used_count == 0, "a refused sign-up does not spend the invite"
    assert db.query(models.User).filter(models.User.username.ilike("boss")).first() is None
    assert _register(client, "Friend", code).status_code == 200

    # SPEC-093: once any account exists, not even open registration hands out a free admin name.
    _settings(monkeypatch, registration_mode="open")
    assert _register(client, "Boss").json()["detail"] == "Username already registered"
    # A later admin registers an ordinary name first and is then listed in ADMIN_USERNAMES.
    _settings(monkeypatch, admin_usernames=frozenset({"demo", "boss", "friend"}))
    assert client.get("/api/auth/me", headers=_login(client, "friend")).json()["is_admin"] is True


def test_an_admin_account_cannot_be_deleted(client, db, monkeypatch):
    """SPEC-085: deleting an admin would free its name for the next person who registers it."""
    headers = _admin(client, db, monkeypatch)
    refused = client.post("/api/auth/delete-account", headers=headers, json={"password": PASSWORD})
    assert refused.status_code == 400 and refused.json()["detail"] == "Admin accounts cannot be deleted"
    db.expire_all()
    assert db.query(models.User).filter_by(username="Demo").one()
    assert client.get("/api/auth/me", headers=headers).status_code == 200, "a refusal does not sign the admin out"

    _settings(monkeypatch, admin_usernames=frozenset())
    assert client.post("/api/auth/delete-account", headers=headers, json={"password": PASSWORD}).status_code == 200


def test_a_deleted_accounts_token_never_opens_a_new_account_with_the_same_name(client, db):
    """SPEC-087: the new account can get the same id and token version, so tokens name the account itself."""
    _register(client, "leaver")
    old_session = _login(client, "leaver")
    old_id = db.query(models.User).filter_by(username="leaver").one().id
    assert client.post("/api/auth/delete-account", headers=old_session, json={"password": PASSWORD}).status_code == 200

    # User ids are no longer reused; forget the allocator so the token check is tested on its own.
    db.query(models.EntitySequence).filter_by(name="users").delete()
    db.commit()
    assert _register(client, "leaver").status_code == 200
    db.expire_all()
    newcomer = db.query(models.User).filter_by(username="leaver").one()
    assert (newcomer.id, newcomer.token_version) == (old_id, 0), "same id and token version as the deleted account"
    refused = client.get("/api/auth/me", headers=old_session)
    assert refused.status_code == 401 and refused.json()["detail"] == "Session expired; please log in again"
    assert client.get("/api/auth/me", headers=_login(client, "leaver")).json()["id"] == old_id


def test_a_token_names_its_account_and_one_without_it_is_refused(client, db):
    """SPEC-087: a token names its account. SPEC-093: the pre-v4.24.2 form without it has expired."""
    _register(client, "veteran")
    user = db.query(models.User).filter_by(username="veteran").one()
    token = _login(client, "veteran")["Authorization"].removeprefix("Bearer ")
    assert decode_access_token(token, secret_key=app.state.settings.secret_key)["aid"] == user.backup_id
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200

    legacy = create_access_token({"sub": "veteran", "token_version": 0}, secret_key=app.state.settings.secret_key)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {legacy}"}).status_code == 401
    stranger = create_access_token({"sub": "veteran", "token_version": 0, "aid": "another-account"},
                                   secret_key=app.state.settings.secret_key)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {stranger}"}).status_code == 401


def test_without_a_valid_invite_sign_up_does_not_reveal_taken_names(client, db, monkeypatch):
    """SPEC-088: the invite is checked before the name; a refusal never spends the invite."""
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite")
    for name in ("Demo", "nobody-has-this"):
        refused = _register(client, name, "WRONG-CODE")
        assert refused.status_code == 400 and refused.json()["detail"] == "Invalid invite code", name
    code = client.post("/api/admin/invites", headers=headers, json={"max_uses": 1}).json()["code"]
    assert _register(client, "Demo", code).json()["detail"] == "Username already registered"
    assert db.query(models.Invite).one().used_count == 0, "a taken name rolls back the invite"
    assert _register(client, "newcomer", code).status_code == 200


def test_logging_out_everywhere_ends_every_session_and_keeps_the_password(client, db):
    """SPEC-088: every device, this one included, must log in again with the same password."""
    _register(client, "traveller")
    phone, laptop = _login(client, "traveller"), _login(client, "traveller")
    assert client.post("/api/auth/logout-all", headers=phone).json() == {"ok": True}
    for headers in (phone, laptop):
        refused = client.get("/api/auth/me", headers=headers)
        assert refused.status_code == 401 and refused.json()["detail"] == "Session expired; please log in again"
    assert client.get("/api/auth/me", headers=_login(client, "traveller")).status_code == 200, "same password"
    assert client.post("/api/auth/logout-all").status_code == 401, "needs a signed-in account"


def test_admin_can_delete_revoked_spent_and_expired_invites(client, db, monkeypatch):
    """SPEC-166 AC-1: admins can permanently delete revoked, spent, or expired invites."""
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite")

    revoked = client.post("/api/admin/invites", headers=headers, json={"note": "revoked", "max_uses": 2}).json()
    assert client.delete(f"/api/admin/invites/{revoked['id']}", headers=headers).status_code == 200

    spent = client.post("/api/admin/invites", headers=headers, json={"note": "spent", "max_uses": 1}).json()
    assert _register(client, "runner_spent", spent["code"]).status_code == 200

    expired = client.post("/api/admin/invites", headers=headers, json={"note": "expired", "max_uses": 2}).json()
    db.query(models.Invite).filter_by(id=expired["id"]).update(
        {"expires_at": datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)}
    )
    db.commit()

    for invite_id in (revoked["id"], spent["id"], expired["id"]):
        response = client.post(f"/api/admin/invites/{invite_id}/delete", headers=headers)
        assert response.status_code == 200
        assert response.json() == {"id": invite_id, "deleted": True}

    assert client.get("/api/admin/invites", headers=headers).json() == []


def test_admin_can_delete_active_invite_and_it_immediately_stops_working(client, db, monkeypatch):
    """SPEC-166 AC-2: deleting an active invite removes it immediately and blocks sign-up."""
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite")

    active = client.post("/api/admin/invites", headers=headers, json={"note": "leaked", "max_uses": 5}).json()
    response = client.post(f"/api/admin/invites/{active['id']}/delete", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"id": active["id"], "deleted": True}
    assert client.get("/api/admin/invites", headers=headers).json() == []

    refused = _register(client, "latecomer", active["code"])
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Invalid invite code"


def test_admin_can_delete_all_inactive_invites_while_keeping_active_ones(client, db, monkeypatch):
    """SPEC-166 AC-3: bulk cleanup removes only inactive invites and returns 0 when none remain."""
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite")

    active = client.post("/api/admin/invites", headers=headers, json={"note": "active", "max_uses": 2}).json()
    revoked = client.post("/api/admin/invites", headers=headers, json={"note": "revoked", "max_uses": 2}).json()
    assert client.delete(f"/api/admin/invites/{revoked['id']}", headers=headers).status_code == 200

    spent = client.post("/api/admin/invites", headers=headers, json={"note": "spent", "max_uses": 1}).json()
    assert _register(client, "runner_used", spent["code"]).status_code == 200

    expired = client.post("/api/admin/invites", headers=headers, json={"note": "expired", "max_uses": 2}).json()
    db.query(models.Invite).filter_by(id=expired["id"]).update(
        {"expires_at": datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)}
    )
    db.commit()

    before = client.get("/api/admin/invites", headers=headers).json()
    assert sum(1 for item in before if not item["active"]) == 3

    cleaned = client.post("/api/admin/invites/delete-inactive", headers=headers)
    assert cleaned.status_code == 200
    assert cleaned.json() == {"deleted": 3}

    remaining = client.get("/api/admin/invites", headers=headers).json()
    assert [item["id"] for item in remaining] == [active["id"]]
    assert remaining[0]["active"] is True

    again = client.post("/api/admin/invites/delete-inactive", headers=headers)
    assert again.status_code == 200
    assert again.json() == {"deleted": 0}
    assert _register(client, "still_valid", active["code"]).status_code == 200


def test_delete_invite_returns_404_for_missing_id_and_403_for_non_admins(client, db, monkeypatch):
    """SPEC-166 AC-4: missing invite returns 404; non-admin access to either delete route returns 403."""
    admin = _admin(client, db, monkeypatch)
    active = client.post("/api/admin/invites", headers=admin, json={"note": "keep", "max_uses": 2}).json()
    assert _register(client, "member").status_code == 200
    member = _login(client, "member")

    missing = client.post("/api/admin/invites/99999/delete", headers=admin)
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Invite not found"

    for path in (f"/api/admin/invites/{active['id']}/delete", "/api/admin/invites/delete-inactive"):
        refused = client.post(path, headers=member)
        assert refused.status_code == 403, path
        assert refused.json()["error"] == {"code": "forbidden", "message": "Admin only"}, path
        assert client.post(path).status_code == 401, path

    assert [item["id"] for item in client.get("/api/admin/invites", headers=admin).json()] == [active["id"]]


def test_deleting_invite_preserves_registered_account_and_frees_custom_code(client, db, monkeypatch):
    """SPEC-166 AC-5: deleting an invite keeps registered accounts working and allows reusing custom codes."""
    headers = _admin(client, db, monkeypatch)
    _settings(monkeypatch, registration_mode="invite")

    created = client.post("/api/admin/invites", headers=headers, json={"code": "RUNNER26", "max_uses": 1}).json()
    assert _register(client, "earlybird", created["code"]).status_code == 200

    deleted = client.post(f"/api/admin/invites/{created['id']}/delete", headers=headers)
    assert deleted.status_code == 200

    earlybird = _login(client, "earlybird")
    assert client.get("/api/auth/me", headers=earlybird).json()["username"] == "earlybird"

    recreated = client.post("/api/admin/invites", headers=headers, json={"code": "RUNNER26", "max_uses": 1})
    assert recreated.status_code == 200
    assert recreated.json()["code"] == "RUNNER26"
    assert _register(client, "secondrunner", recreated.json()["code"]).status_code == 200


def test_a_stale_admin_page_never_reaches_a_newer_invite(client, monkeypatch):
    """SPEC-184 AC-3: a deleted invite's id is not given to the next invite."""
    _settings(monkeypatch, admin_usernames=frozenset({"boss"}))
    client.post("/api/auth/register", json={"username": "boss", "password": PASSWORD})
    headers = _login(client, "boss")
    old = client.post("/api/admin/invites", headers=headers, json={"note": "old", "max_uses": 1}).json()
    client.delete(f"/api/admin/invites/{old['id']}", headers=headers)
    assert client.post(f"/api/admin/invites/{old['id']}/delete", headers=headers).status_code == 200

    new = client.post("/api/admin/invites", headers=headers, json={"note": "new", "max_uses": 1}).json()
    assert new["id"] > old["id"]
    # The other tab still lists the deleted invite.
    assert client.delete(f"/api/admin/invites/{old['id']}", headers=headers).status_code == 404
    assert [(row["note"], row["revoked"]) for row in client.get("/api/admin/invites", headers=headers).json()] == [("new", False)]
