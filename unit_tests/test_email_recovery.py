"""SPEC-079: email binding and password reset with one-time codes; no real mail is ever sent."""

import re
import smtplib
import ssl
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from backend import models
from backend.credentials import get_password_hash
from backend.database import configure_sqlite_connection
from backend.dependencies import get_db
from backend.mailer import MailError, smtp_mailer
from backend.main import app
from backend.migrations import run_startup_migrations, schema_version
from backend.services import accounts, email_codes
from backend.services.errors import Conflict
from backend.settings import Settings

PASSWORD = "pass1234"


class Outbox:
    def __init__(self):
        self.messages: list[tuple[str, str, str]] = []
        self.fail = False

    def __call__(self, to: str, subject: str, body: str) -> None:
        if self.fail:
            raise MailError("寄信失敗，請稍後再試")
        self.messages.append((to, subject, body))

    def code(self) -> str:
        return re.search(r"\b(\d{6})\b", self.messages[-1][1])[1]


@pytest.fixture
def outbox(monkeypatch):
    box = Outbox()
    monkeypatch.setattr(app.state, "mailer", box)
    return box


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: (yield db)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _account(client, name):
    assert client.post("/api/auth/register", json={"username": name, "password": PASSWORD}).status_code == 200
    token = client.post("/api/auth/login", json={"username": name, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _bind(client, outbox, headers, email):
    assert client.post("/api/auth/email/request", headers=headers, json={"email": email}).status_code == 200
    return client.post("/api/auth/email/confirm", headers=headers, json={"code": outbox.code()})


def test_settings_enable_mail_only_with_both_credentials():
    assert not Settings.from_env({}).mail_enabled
    assert not Settings.from_env({"SMTP_USERNAME": "a@gmail.com"}).mail_enabled
    config = Settings.from_env({"SMTP_USERNAME": " a@gmail.com ", "SMTP_PASSWORD": "abcd efgh ijkl mnop"})
    assert config.mail_enabled and config.smtp_password == "abcdefghijklmnop" and config.smtp_username == "a@gmail.com"
    assert smtp_mailer(Settings.from_env({})) is None


def test_smtp_sender_uses_starttls_login_and_hides_failures(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context=None):
            sent.append(("starttls",))

        def login(self, user, password):
            sent.append(("login", user, password))

        def send_message(self, message):
            sent.append(("send", message["To"], message["Subject"]))

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    send = smtp_mailer(Settings.from_env({"SMTP_USERNAME": "bot@gmail.com", "SMTP_PASSWORD": "secret"}))
    send("me@example.com", "跑鞋追蹤驗證碼：123456", "body")
    assert sent == [("connect", "smtp.gmail.com", 587), ("starttls",), ("login", "bot@gmail.com", "secret"),
                    ("send", "me@example.com", "跑鞋追蹤驗證碼：123456")]

    def broken(*args, **kwargs):
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials secret")
    monkeypatch.setattr(smtplib, "SMTP", broken)
    with pytest.raises(MailError) as error:
        send("me@example.com", "s", "b")
    assert "secret" not in str(error.value)


def test_email_is_bound_only_after_the_emailed_code_is_confirmed(client, db, outbox):
    headers = _account(client, "Binder")
    assert client.get("/api/auth/registration").json()["mail_enabled"] is True
    assert client.post("/api/auth/email/request", headers=headers, json={"email": "not-an-email"}).status_code == 400
    assert client.post("/api/auth/email/request", headers=headers, json={"email": " Me@Example.COM "}).status_code == 200
    to, _subject, body = outbox.messages[-1]
    assert to == "me@example.com" and "綁定 email" in body
    assert client.get("/api/auth/me", headers=headers).json()["email"] is None, "not bound before the code"
    code_row = db.query(models.EmailCode).one()
    assert outbox.code() not in code_row.code_hash, "only an HMAC is stored"
    wrong = client.post("/api/auth/email/confirm", headers=headers, json={"code": "000000" if outbox.code() != "000000" else "111111"})
    assert wrong.json()["detail"] == "Incorrect or expired code"
    assert client.post("/api/auth/email/confirm", headers=headers, json={"code": outbox.code()}).json() == {"email": "me@example.com"}
    assert client.get("/api/auth/me", headers=headers).json()["email"] == "me@example.com"
    assert db.query(models.EmailCode).count() == 0

    other = _account(client, "Other")
    taken = client.post("/api/auth/email/request", headers=other, json={"email": "ME@example.com"})
    assert taken.status_code == 409 and taken.json()["detail"] == "Email already in use"
    assert client.post("/api/auth/email/remove", headers=headers).json() == {"email": None}
    assert client.get("/api/auth/me", headers=headers).json()["email"] is None


def test_codes_expire_and_lock_after_five_wrong_attempts(client, db, outbox):
    headers = _account(client, "Locker")
    client.post("/api/auth/email/request", headers=headers, json={"email": "lock@example.com"})
    code = outbox.code()
    wrong = "123456" if code != "123456" else "654321"
    for _ in range(5):
        client.post("/api/auth/email/confirm", headers=headers, json={"code": wrong})
    assert client.post("/api/auth/email/confirm", headers=headers, json={"code": code}).status_code == 400, "locked"

    client.post("/api/auth/email/request", headers=headers, json={"email": "lock@example.com"})
    db.query(models.EmailCode).update({"expires_at": datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)})
    db.commit()
    assert client.post("/api/auth/email/confirm", headers=headers, json={"code": outbox.code()}).status_code == 400


def test_password_reset_by_username_or_email_ends_old_sessions(client, outbox):
    headers = _account(client, "Forgetful")
    assert _bind(client, outbox, headers, "forget@example.com").status_code == 200
    for identifier in ("forgetful", "FORGET@example.com"):
        assert client.post("/api/auth/password-reset/request", json={"identifier": identifier}).json() == {"ok": True}
        assert outbox.messages[-1][0] == "forget@example.com" and "重設密碼" in outbox.messages[-1][2]
    code = outbox.code()
    short = client.post("/api/auth/password-reset/confirm",
                        json={"identifier": "Forgetful", "code": code, "new_password": "short"})
    assert short.status_code == 400
    done = client.post("/api/auth/password-reset/confirm",
                       json={"identifier": "Forgetful", "code": code, "new_password": "brand-new-pass"})
    assert done.json() == {"ok": True}
    assert client.get("/api/auth/me", headers=headers).status_code == 401, "old sessions end"
    assert client.post("/api/auth/login", json={"username": "Forgetful", "password": "brand-new-pass"}).status_code == 200
    again = client.post("/api/auth/password-reset/confirm",
                        json={"identifier": "Forgetful", "code": code, "new_password": "another-pass"})
    assert again.status_code == 400, "a code works once"


def test_reset_requests_never_reveal_whether_an_account_or_email_exists(client, outbox):
    _account(client, "NoEmail")
    answers = [client.post("/api/auth/password-reset/request", json={"identifier": name}).json()
               for name in ("ghost", "NoEmail", "nobody@example.com")]
    assert answers == [{"ok": True}] * 3
    assert outbox.messages == []
    bad = client.post("/api/auth/password-reset/confirm",
                      json={"identifier": "ghost", "code": "123456", "new_password": "whatever-pass"})
    assert bad.json()["detail"] == "Incorrect or expired code"


def test_reset_mail_failure_keeps_the_same_answer(client, outbox):
    headers = _account(client, "Unlucky")
    _bind(client, outbox, headers, "unlucky@example.com")
    outbox.fail = True
    assert client.post("/api/auth/password-reset/request", json={"identifier": "Unlucky"}).json() == {"ok": True}
    failed = client.post("/api/auth/email/request", headers=headers, json={"email": "new@example.com"})
    assert failed.status_code == 503 and failed.json()["detail"] == "寄信失敗，請稍後再試"


def test_mail_routes_are_off_without_smtp_and_rate_limited(client, db, monkeypatch, outbox):
    headers = _account(client, "Limited")
    for _ in range(3):
        assert client.post("/api/auth/email/request", headers=headers, json={"email": "l@example.com"}).status_code == 200
    limited = client.post("/api/auth/email/request", headers=headers, json={"email": "l@example.com"})
    assert limited.status_code == 429, "three codes per account every 10 minutes"
    monkeypatch.setattr(app.state, "mailer", None)
    assert client.get("/api/auth/registration").json()["mail_enabled"] is False
    off = client.post("/api/auth/password-reset/request", json={"identifier": "Limited"})
    assert off.status_code == 503


def test_deleting_an_account_removes_its_email_codes(client, db, outbox):
    headers = _account(client, "Leaving")
    client.post("/api/auth/email/request", headers=headers, json={"email": "leave@example.com"})
    assert client.post("/api/auth/delete-account", headers=headers, json={"password": PASSWORD}).status_code == 200
    db.expire_all()
    assert db.query(models.EmailCode).count() == 0


def _engine(tmp_path, name):
    engine = create_engine(f"sqlite:///{tmp_path / name}", connect_args={"check_same_thread": False})
    event.listen(engine, "connect", lambda connection, _: configure_sqlite_connection(connection))
    return engine, sessionmaker(bind=engine, autoflush=False)


def test_schema_twelve_adds_email_and_codes_then_rolls_back(tmp_path):
    engine, sessions = _engine(tmp_path, "schema12.sqlite")
    run_startup_migrations(engine, sessions)
    assert schema_version(engine) == 17
    with engine.connect() as connection:
        assert connection.execute(text("SELECT 1 FROM sqlite_master WHERE name = 'uq_users_email_lower'")).first()
        assert connection.execute(text("SELECT 1 FROM sqlite_master WHERE name = 'email_codes'")).first()
    script = Path("scripts/rollback_schema_twelve.sql").read_text(encoding="utf-8")
    connection = engine.raw_connection()
    try:
        connection.executescript(Path("scripts/rollback_schema_seventeen.sql").read_text(encoding="utf-8"))
        connection.executescript(Path("scripts/rollback_schema_sixteen.sql").read_text(encoding="utf-8"))
        connection.executescript(Path("scripts/rollback_schema_fifteen.sql").read_text(encoding="utf-8"))
        connection.executescript(Path("scripts/rollback_schema_fourteen.sql").read_text(encoding="utf-8"))
        connection.executescript(Path("scripts/rollback_schema_thirteen.sql").read_text(encoding="utf-8"))
        connection.executescript(script)
        with pytest.raises(Exception, match="CHECK constraint failed"):
            connection.executescript(script)
        connection.rollback()
    finally:
        connection.close()
    assert schema_version(engine) == 11
    run_startup_migrations(engine, sessions)
    assert schema_version(engine) == 17
    engine.dispose()


def test_settings_replace_keeps_mail_flag_consistent():
    config = replace(Settings.from_env({}), smtp_username="x@gmail.com", smtp_password="y")
    assert config.mail_enabled


def _notices(outbox):
    return [message for message in outbox.messages if message[1] == "跑鞋追蹤：你的密碼已變更"]


def test_every_password_change_notifies_the_bound_email(client, db, outbox, monkeypatch):
    """SPEC-083: changing, resetting by email or by the admin all send a notice to the bound address."""
    headers = _account(client, "Noticed")
    _bind(client, outbox, headers, "noticed@example.com")

    assert client.post("/api/auth/change-password", json={
        "username": "noticed", "old_password": PASSWORD, "new_password": "second-pass"}).status_code == 200
    to, _subject, body = _notices(outbox)[-1]
    assert to == "noticed@example.com" and "「Noticed」" in body and "輸入目前密碼後更改" in body
    assert "忘記密碼？" in body and "台灣時間" in body

    client.post("/api/auth/password-reset/request", json={"identifier": "Noticed"})
    client.post("/api/auth/password-reset/confirm",
                json={"identifier": "noticed@example.com", "code": outbox.code(), "new_password": "third-pass1"})
    assert "email 驗證碼重設" in _notices(outbox)[-1][2]

    db.add(models.User(username="Boss", hashed_password=get_password_hash(PASSWORD)))
    db.commit()
    monkeypatch.setattr(app.state, "settings", replace(app.state.settings, admin_usernames=frozenset({"boss"})))
    boss = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"username": "Boss", "password": PASSWORD}).json()["access_token"]}
    assert client.post("/api/admin/reset-password", headers=boss, json={"username": "Noticed"}).status_code == 200
    assert "管理員產生臨時密碼" in _notices(outbox)[-1][2]
    assert len(_notices(outbox)) == 3


def test_notice_goes_to_the_changed_account_when_its_name_looks_like_another_email(client, db, outbox, monkeypatch):
    """TENG-18: a username containing "@" is still that account, never the owner of a same-looking email."""
    victim = _account(client, "bob@example.com")
    _bind(client, outbox, victim, "a-real@example.org")
    bystander = _account(client, "bob")
    _bind(client, outbox, bystander, "bob@example.com")

    assert client.post("/api/auth/change-password", json={
        "username": "bob@example.com", "old_password": PASSWORD, "new_password": "second-pass"}).status_code == 200
    to, _subject, body = _notices(outbox)[-1]
    assert to == "a-real@example.org" and "「bob@example.com」" in body

    db.add(models.User(username="Boss", hashed_password=get_password_hash(PASSWORD)))
    db.commit()
    monkeypatch.setattr(app.state, "settings", replace(app.state.settings, admin_usernames=frozenset({"boss"})))
    boss = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"username": "Boss", "password": PASSWORD}).json()["access_token"]}
    assert client.post("/api/admin/reset-password", headers=boss, json={"username": "bob@example.com"}).status_code == 200
    to, _subject, body = _notices(outbox)[-1]
    assert to == "a-real@example.org" and "管理員產生臨時密碼" in body
    assert all(message[0] != "bob@example.com" for message in _notices(outbox))

    # The bound email still wins for reset codes: "bob@example.com" names Bob's address.
    client.post("/api/auth/password-reset/request", json={"identifier": "bob@example.com"})
    assert outbox.messages[-1][0] == "bob@example.com"
    client.post("/api/auth/password-reset/confirm",
                json={"identifier": "bob@example.com", "code": outbox.code(), "new_password": "third-pass1"})
    to, _subject, body = _notices(outbox)[-1]
    assert to == "bob@example.com" and "「bob」" in body and "email 驗證碼重設" in body


def test_username_with_at_that_is_no_bound_email_can_reset_and_is_notified(client, db, outbox):
    """TENG-18: "runner@taipei" is not a valid email, so it must resolve as a username."""
    headers = _account(client, "runner@taipei")
    _bind(client, outbox, headers, "runner@example.org")

    assert client.post("/api/auth/change-password", json={
        "username": "runner@taipei", "old_password": PASSWORD, "new_password": "second-pass"}).status_code == 200
    assert _notices(outbox)[-1][0] == "runner@example.org"

    client.post("/api/auth/password-reset/request", json={"identifier": "Runner@Taipei"})
    assert outbox.messages[-1][0] == "runner@example.org" and "重設密碼" in outbox.messages[-1][2]
    assert client.post("/api/auth/password-reset/confirm", json={
        "identifier": "runner@taipei", "code": outbox.code(), "new_password": "third-pass1"}).json() == {"ok": True}
    assert _notices(outbox)[-1][0] == "runner@example.org"
    assert client.post("/api/auth/login", json={"username": "runner@taipei", "password": "third-pass1"}).status_code == 200
    assert email_codes.attempt_key(db, "runner@taipei").startswith("user:")


def test_no_notice_without_an_email_and_mail_failures_do_not_block_the_change(client, outbox):
    _account(client, "Quiet")
    assert client.post("/api/auth/change-password", json={
        "username": "Quiet", "old_password": PASSWORD, "new_password": "second-pass"}).status_code == 200
    assert _notices(outbox) == []

    headers = _account(client, "Loud")
    _bind(client, outbox, headers, "loud@example.com")
    outbox.fail = True
    changed = client.post("/api/auth/change-password", json={
        "username": "Loud", "old_password": PASSWORD, "new_password": "second-pass"})
    assert changed.status_code == 200, "a failed notice never undoes or fails the change"
    wrong = client.post("/api/auth/change-password", json={
        "username": "Loud", "old_password": "wrong-pass", "new_password": "third-pass1"})
    assert wrong.status_code == 401


def test_smtp_starttls_verifies_the_server_certificate(monkeypatch):
    """SPEC-085: smtplib's default STARTTLS context accepts any certificate; ours must not."""
    contexts = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context=None):
            contexts.append(context)

        def login(self, user, password):
            pass

        def send_message(self, message):
            pass

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    smtp_mailer(Settings.from_env({"SMTP_USERNAME": "bot@gmail.com", "SMTP_PASSWORD": "secret"}))("me@example.com", "s", "b")
    [context] = contexts
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname is True


def test_an_attempt_is_counted_before_the_code_is_compared(client, db, outbox, monkeypatch):
    """SPEC-085: concurrent guesses cannot all read the same count and exceed five attempts."""
    headers = _account(client, "Racer")
    client.post("/api/auth/email/request", headers=headers, json={"email": "race@example.com"})
    code = outbox.code()
    seen = []
    real_compare = email_codes.hmac.compare_digest

    def compare(stored, given):
        if isinstance(stored, str):  # JWT signatures are compared as bytes; code HMACs as hex text
            db.expire_all()
            seen.append(db.query(models.EmailCode.attempts).scalar())
        return real_compare(stored, given)

    monkeypatch.setattr(email_codes.hmac, "compare_digest", compare)
    wrong = "123456" if code != "123456" else "654321"
    for _ in range(4):
        client.post("/api/auth/email/confirm", headers=headers, json={"code": wrong})
    assert seen == [1, 2, 3, 4], "each attempt is already stored when its code is compared"
    assert client.post("/api/auth/email/confirm", headers=headers, json={"code": code}).status_code == 200, \
        "the fifth attempt may still be the right one"

    client.post("/api/auth/email/request", headers=headers, json={"email": "race2@example.com"})
    db.query(models.EmailCode).update({"attempts": email_codes.MAX_ATTEMPTS})
    db.commit()
    seen.clear()
    assert client.post("/api/auth/email/confirm", headers=headers, json={"code": outbox.code()}).status_code == 400
    assert seen == [], "a spent code is refused without comparing"


def test_a_right_code_is_spent_before_the_slow_password_hash(client, db, outbox, monkeypatch):
    """Two concurrent resets with the right code: the code is gone before bcrypt runs, so one fails."""
    headers = _account(client, "Twice")
    assert _bind(client, outbox, headers, "twice@example.com").status_code == 200
    client.post("/api/auth/password-reset/request", json={"identifier": "Twice"})
    code = outbox.code()
    second, raced = [], []
    real_hash = email_codes.get_password_hash

    def hash_and_race(password):
        if not raced:  # the other request arrives while the first one hashes
            raced.append(True)
            second.append(client.post("/api/auth/password-reset/confirm",
                                      json={"identifier": "Twice", "code": code, "new_password": "other-pass-2"}))
        return real_hash(password)

    monkeypatch.setattr(email_codes, "get_password_hash", hash_and_race)
    first = client.post("/api/auth/password-reset/confirm",
                        json={"identifier": "Twice", "code": code, "new_password": "first-pass-1"})
    assert first.status_code == 200
    assert second[0].status_code == 400, "the code was already spent"
    assert client.post("/api/auth/login", json={"username": "Twice", "password": "first-pass-1"}).status_code == 200


def test_code_attempts_are_capped_per_account_and_day_across_new_codes(client, db, outbox, monkeypatch):
    """SPEC-085: requesting a new code restarts its five attempts, but not the daily budget."""
    monkeypatch.setattr(app.state, "settings", replace(
        app.state.settings, auth_rate_limit_per_minute=1000, auth_global_rate_limit_per_minute=1000))
    headers = _account(client, "Target")
    _bind(client, outbox, headers, "target@example.com")

    def guess(identifier, code):
        return client.post("/api/auth/password-reset/confirm",
                           json={"identifier": identifier, "code": code, "new_password": "taken-over-1"})

    for identifier in ("Target", "target@example.com"):
        client.post("/api/auth/password-reset/request", json={"identifier": identifier})
        wrong = "123456" if outbox.code() != "123456" else "654321"
        for _ in range(5):
            assert guess(identifier, wrong).status_code == 400
    client.post("/api/auth/password-reset/request", json={"identifier": "TARGET"})
    blocked = guess("target", outbox.code())
    assert blocked.status_code == 429, "username and email share one budget of ten attempts a day"
    assert "明天再試" in blocked.json()["detail"]
    assert client.post("/api/auth/login", json={"username": "Target", "password": PASSWORD}).status_code == 200

    answers = [guess("ghost", "123456").status_code for _ in range(11)]
    assert answers == [400] * 10 + [429], "an unknown account is limited the same way"


def _reset(client, identifier, code, password):
    return client.post("/api/auth/password-reset/confirm",
                       json={"identifier": identifier, "code": code, "new_password": password})


def test_rebinding_the_email_voids_reset_codes_sent_to_the_old_address(client, db, outbox):
    """TENG-16: a reset code mailed to the old address cannot take over the account after a rebind."""
    headers = _account(client, "Rebinder")
    assert _bind(client, outbox, headers, "old@example.com").status_code == 200
    client.post("/api/auth/password-reset/request", json={"identifier": "Rebinder"})
    assert outbox.messages[-1][0] == "old@example.com"
    old_code = outbox.code()
    assert _bind(client, outbox, headers, "new@example.com").json() == {"email": "new@example.com"}
    assert db.query(models.EmailCode).count() == 0, "the rebind removes every pending code"
    assert _reset(client, "Rebinder", old_code, "taken-over-1").status_code == 400
    assert client.post("/api/auth/login", json={"username": "Rebinder", "password": PASSWORD}).status_code == 200


@pytest.mark.parametrize("change", ["remove", "rebind"])
def test_a_reset_fails_when_the_email_changes_while_the_password_hashes(client, db, outbox, monkeypatch, change):
    """TENG-16: the password is written only while the code's address is still the account's."""
    headers = _account(client, "Hasher")
    assert _bind(client, outbox, headers, "hash@example.com").status_code == 200
    client.post("/api/auth/password-reset/request", json={"identifier": "Hasher"})
    code = outbox.code()
    real_hash = email_codes.get_password_hash

    def hash_while_email_changes(password):
        user = db.query(models.User).filter(models.User.username == "Hasher").one()
        if change == "remove":
            email_codes.remove_email(db, user)
        else:
            db.query(models.User).filter(models.User.id == user.id).update({"email": "other@example.com"})
            db.commit()
        return real_hash(password)

    monkeypatch.setattr(email_codes, "get_password_hash", hash_while_email_changes)
    assert _reset(client, "Hasher", code, "taken-over-1").status_code == 400
    assert client.post("/api/auth/login", json={"username": "Hasher", "password": PASSWORD}).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 200, "sessions stay valid"


@pytest.mark.parametrize("change", ["change-password", "admin-reset"])
def test_a_new_password_voids_pending_email_codes(client, db, outbox, monkeypatch, change):
    """TENG-23: a reset code issued before a password change cannot overwrite the new password."""
    headers = _account(client, "Rotator")
    assert _bind(client, outbox, headers, "rotator@example.com").status_code == 200
    client.post("/api/auth/password-reset/request", json={"identifier": "Rotator"})
    reset_code = outbox.code()
    client.post("/api/auth/email/request", headers=headers, json={"email": "other@example.com"})
    assert db.query(models.EmailCode).count() == 2
    if change == "change-password":
        assert client.post("/api/auth/change-password", json={
            "username": "Rotator", "old_password": PASSWORD, "new_password": "rotated-pass1"}).status_code == 200
    else:
        db.add(models.User(username="Boss", hashed_password=get_password_hash(PASSWORD)))
        db.commit()
        monkeypatch.setattr(app.state, "settings", replace(app.state.settings, admin_usernames=frozenset({"boss"})))
        boss = {"Authorization": "Bearer " + client.post(
            "/api/auth/login", json={"username": "Boss", "password": PASSWORD}).json()["access_token"]}
        assert client.post("/api/admin/reset-password", headers=boss, json={"username": "Rotator"}).status_code == 200
    db.expire_all()
    assert db.query(models.EmailCode).count() == 0, "every pending code is voided"
    assert _reset(client, "Rotator", reset_code, "hijacked-pass1").status_code == 400
    assert client.post("/api/auth/login", json={"username": "Rotator", "password": "hijacked-pass1"}).status_code == 401

def _user(db, name):
    return db.query(models.User).filter(models.User.username == name).one()


def _free_user_ids(db):
    """Forget the ID allocator, so the next sign-up reuses a freed ID as SQLite does on its own.

    The account checks these tests cover stay as a second line of defence.
    """
    db.query(models.EntitySequence).filter_by(name="users").delete()
    db.commit()


def _replace_with_new_account(client, db, name):
    """Delete the account and register another that gets the same id (SPEC-093)."""
    old = _user(db, name)
    old_id = old.id
    accounts.delete_account(db, old, PASSWORD)
    _free_user_ids(db)
    _account(client, "Innocent")
    innocent = _user(db, "Innocent")
    assert innocent.id == old_id, "the freed highest id is reused"
    return innocent


def test_a_binding_confirmed_after_the_account_was_replaced_writes_nothing(client, db, outbox, monkeypatch):
    """TENG-22: deleting the account between spending the code and binding cannot bind a new account."""
    headers = _account(client, "Binder")
    assert client.post("/api/auth/email/request", headers=headers,
                       json={"email": "binder@example.com"}).status_code == 200
    user = _user(db, "Binder")
    code = outbox.code()
    real_redeem = email_codes._redeem

    def redeem_then_replace(*args, **kwargs):
        address = real_redeem(*args, **kwargs)
        _replace_with_new_account(client, db, "Binder")
        return address

    monkeypatch.setattr(email_codes, "_redeem", redeem_then_replace)
    with pytest.raises(Conflict):
        email_codes.confirm_email_binding(db, user, code, secret_key=app.state.settings.secret_key)
    db.expire_all()
    assert _user(db, "Innocent").email is None, "the new account keeps its own (empty) email"


@pytest.mark.parametrize("action", ["request", "confirm", "remove"])
def test_email_writes_refuse_a_session_revoked_by_sign_out_everywhere(client, db, outbox, action):
    """TENG-22: a write checked against a stale token_version leaves the account untouched."""
    headers = _account(client, "Stale")
    assert _bind(client, outbox, headers, "stale@example.com").status_code == 200
    assert client.post("/api/auth/email/request", headers=headers,
                       json={"email": "next@example.com"}).status_code == 200
    code = outbox.code()
    user = _user(db, "Stale")
    db.expunge(user)  # the request's snapshot of the account, taken before the sign-out
    db.query(models.User).filter(models.User.id == user.id).update(
        {models.User.token_version: models.User.token_version + 1})
    db.commit()
    secret_key = app.state.settings.secret_key
    with pytest.raises(Conflict):
        if action == "request":
            email_codes.request_email_binding(db, user, "third@example.com", send=outbox, secret_key=secret_key)
        elif action == "confirm":
            email_codes.confirm_email_binding(db, user, code, secret_key=secret_key)
        else:
            email_codes.remove_email(db, user)
    assert _user(db, "Stale").email == "stale@example.com"
    if action == "confirm":  # TENG-44: the stale session neither spends nor counts the pending code
        pending = db.query(models.EmailCode).filter(models.EmailCode.user_id == user.id).one()
        assert pending.attempts == 0


@pytest.mark.parametrize("reuse", [False, True])
@pytest.mark.parametrize("action", ["request", "remove"])
def test_email_writes_for_a_deleted_account_never_touch_the_account_reusing_its_id(client, db, outbox, action, reuse):
    """TENG-22: no 500 from a dangling foreign key, and no code or email change for a new account."""
    headers = _account(client, "Gone")
    assert _bind(client, outbox, headers, "gone@example.com").status_code == 200
    user = _user(db, "Gone")
    db.expunge(user)  # the request's snapshot of the account, taken before the deletion
    accounts.delete_account(db, _user(db, "Gone"), PASSWORD)
    if reuse:
        _free_user_ids(db)
        innocent = _account(client, "Innocent")
        assert _user(db, "Innocent").id == user.id, "the freed highest id is reused"
        assert _bind(client, outbox, innocent, "innocent@example.com").status_code == 200
    sent = len(outbox.messages)
    with pytest.raises(Conflict):
        if action == "request":
            email_codes.request_email_binding(db, user, "evil@example.com", send=outbox,
                                              secret_key=app.state.settings.secret_key)
        else:
            email_codes.remove_email(db, user)
    assert len(outbox.messages) == sent, "no code is mailed"
    if reuse:
        assert _user(db, "Innocent").email == "innocent@example.com"
    assert db.query(models.EmailCode).count() == 0


def _around_first_transaction(monkeypatch, *, before=None, after=None):
    """Run a concurrent change just before, or just after, the service's first transaction (TENG-44)."""
    real = email_codes.write_transaction
    fired = []

    @contextmanager
    def once(db, *args, **kwargs):
        first = not fired
        fired.append(True)
        if first and before:
            before()
        with real(db, *args, **kwargs):
            yield
        if first and after:
            after()

    monkeypatch.setattr(email_codes, "write_transaction", once)


def _codes(db, user_id):
    db.expire_all()
    return [(row.purpose, row.email, row.code_hash, row.attempts)
            for row in db.query(models.EmailCode).filter(models.EmailCode.user_id == user_id)]


@pytest.mark.parametrize("reuse", [False, True])
def test_a_reset_request_racing_a_deletion_never_fails_or_reaches_the_account_reusing_its_id(
        client, db, outbox, monkeypatch, reuse):
    """TENG-44: the account is looked up and its code issued in one transaction, before any deletion."""
    headers = _account(client, "Gone")
    assert _bind(client, outbox, headers, "gone@example.com").status_code == 200
    gone_id = _user(db, "Gone").id
    innocent_codes = []

    def replace():
        accounts.delete_account(db, _user(db, "Gone"), PASSWORD)
        if reuse:
            _free_user_ids(db)
            innocent = _account(client, "Innocent")
            assert _user(db, "Innocent").id == gone_id, "the freed highest id is reused"
            assert _bind(client, outbox, innocent, "innocent@example.com").status_code == 200
            assert client.post("/api/auth/password-reset/request",
                               json={"identifier": "Innocent"}).status_code == 200
            innocent_codes.extend(_codes(db, gone_id))

    _around_first_transaction(monkeypatch, before=replace)
    sent = len(outbox.messages)
    assert client.post("/api/auth/password-reset/request", json={"identifier": "gone@example.com"}).json() == {"ok": True}
    assert len(outbox.messages) == sent + 2 * reuse, "nothing is mailed for the deleted account"
    assert _codes(db, gone_id) == innocent_codes, "the new account keeps its own reset code"


@pytest.mark.parametrize("reuse", [False, True])
def test_a_reset_code_is_mailed_to_the_address_it_was_issued_for(client, db, outbox, monkeypatch, reuse):
    """TENG-44: a deletion (or id reuse) after the code is issued neither fails nor redirects the mail."""
    headers = _account(client, "Gone")
    assert _bind(client, outbox, headers, "gone@example.com").status_code == 200
    gone_id = _user(db, "Gone").id

    def replace():
        accounts.delete_account(db, _user(db, "Gone"), PASSWORD)
        if reuse:
            _free_user_ids(db)
            innocent = _account(client, "Innocent")
            assert _user(db, "Innocent").id == gone_id, "the freed highest id is reused"
            assert _bind(client, outbox, innocent, "innocent@example.com").status_code == 200

    _around_first_transaction(monkeypatch, after=replace)
    sent = len(outbox.messages)
    assert client.post("/api/auth/password-reset/request", json={"identifier": "Gone"}).json() == {"ok": True}
    resets = [to for to, _subject, body in outbox.messages[sent:] if "用途：重設密碼" in body]
    assert resets == ["gone@example.com"], "the code goes only to the address it was issued for"


@pytest.mark.parametrize("action", ["confirm", "reset"])
def test_codes_of_the_account_reusing_an_id_are_never_counted_or_spent_by_the_old_account(
        client, db, outbox, monkeypatch, action):
    """TENG-44: redeeming checks the verified account inside the code's own transaction."""
    headers = _account(client, "Gone")
    assert _bind(client, outbox, headers, "gone@example.com").status_code == 200
    user = _user(db, "Gone")
    db.expunge(user)  # the request's snapshot of the account, taken before the deletion
    secret_key = app.state.settings.secret_key

    def replace():
        accounts.delete_account(db, _user(db, "Gone"), PASSWORD)
        _free_user_ids(db)
        innocent = _account(client, "Innocent")
        assert _user(db, "Innocent").id == user.id, "the freed highest id is reused"
        assert _bind(client, outbox, innocent, "innocent@example.com").status_code == 200
        if action == "confirm":
            assert client.post("/api/auth/email/request", headers=innocent,
                               json={"email": "next@example.com"}).status_code == 200
        else:
            assert client.post("/api/auth/password-reset/request",
                               json={"identifier": "Innocent"}).status_code == 200

    if action == "confirm":
        replace()
        before = _codes(db, user.id)
        with pytest.raises(Conflict):
            email_codes.confirm_email_binding(db, user, "000000", secret_key=secret_key)
    else:
        # The reset looks "Gone" up, then the account is replaced before its code is redeemed.
        _around_first_transaction(monkeypatch, before=replace)
        assert _reset(client, "Gone", "000000", "hijacked-pass1").status_code == 400
        before = None
    after = _codes(db, user.id)
    assert len(after) == 1 and after[0][3] == 0, "no attempt of the new account is spent"
    if before is not None:
        assert after == before


@pytest.mark.parametrize("address", [
    "runner@example.com,", "runner@example.com;", "<runner@example.com>", "x,runner@example.com",
    "(@):.com", '"runner"@example.com', "runner@[example.com]", "runner\\@example.com", "runner\x00@example.com",
    # Mail to an encoded word goes to the decoded address; an empty domain label leaves no recipient.
    "=?utf-8?q?runner?=@example.com", "runner@example..com",
])
def test_an_address_that_mail_would_not_reach_as_typed_is_refused(client, db, outbox, address):
    """TENG-84: such text used to be bound, and a reset by the real address then found no account."""
    headers = _account(client, "Typo")
    answer = client.post("/api/auth/email/request", headers=headers, json={"email": address})
    assert (answer.status_code, answer.json()["detail"]) == (400, "Invalid email address")
    assert outbox.messages == [] and db.query(models.EmailCode).count() == 0


@pytest.mark.parametrize("address", ["runner@example.com", "name+tag@example.com", "o'brien.a_b-c@sub.example.co.uk"])
def test_ordinary_addresses_can_still_be_bound(client, outbox, address):
    assert _bind(client, outbox, _account(client, "Typist"), address).json() == {"email": address}
    assert outbox.messages[-1][0] == address


def test_an_account_already_bound_to_a_malformed_address_can_still_reset(client, db, outbox):
    """TENG-84: only new bindings are checked; an address stored earlier still names its account."""
    _account(client, "Early")
    db.query(models.User).filter(models.User.username == "Early").update({models.User.email: "early@example.com,"})
    db.commit()
    for identifier in ("Early", "Early@example.com,"):
        outbox.messages.clear()
        assert client.post("/api/auth/password-reset/request", json={"identifier": identifier}).json() == {"ok": True}
        assert [message[0] for message in outbox.messages] == ["early@example.com,"]
