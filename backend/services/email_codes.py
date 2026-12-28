"""Email binding and password reset with one-time codes (SPEC-079).

Codes are 6 digits, valid for 10 minutes and 5 attempts, and stored only as an
HMAC keyed with the app's secret, so a leaked database does not reveal them.
Password-reset requests answer the same way whether or not the account exists.
"""

import hashlib
import hmac
import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import getaddresses

from sqlalchemy import delete, func
from sqlalchemy.orm import Session

from backend import models
from backend.clock import zone_for, zone_label
from backend.credentials import get_password_hash
from backend.services.accounts import (
    CREDENTIALS_CHANGED,
    MIN_PASSWORD_LENGTH,
    clear_login_failures,
    find_user,
    username_key,
)
from backend.services.errors import Conflict, Invalid
from backend.services.transactions import write_transaction

CODE_MINUTES = 10
MAX_ATTEMPTS = 5
VERIFY_EMAIL = "verify_email"
RESET_PASSWORD = "reset_password"
BAD_CODE = "Incorrect or expired code"
BAD_EMAIL = "Invalid email address"
EMAIL_TAKEN = "Email already in use"
# TENG-84: no whitespace, control characters or characters with a meaning in a mail header.
_EMAIL_PART = r"[^@\s\x00-\x1f\x7f-\x9f,;:<>()\[\]\"\\]+"
EMAIL_PATTERN = re.compile(rf"{_EMAIL_PART}@{_EMAIL_PART}\.{_EMAIL_PART}")
PURPOSE_TEXT = {VERIFY_EMAIL: "綁定 email", RESET_PASSWORD: "重設密碼"}
# SPEC-083: how the password changed, as told in the notice.
CHANGED_BY_USER = "changed"
CHANGED_BY_EMAIL_CODE = "email_reset"
CHANGED_BY_ADMIN = "admin_reset"
NOTICE_HOW = {
    CHANGED_BY_USER: "在「資料與同步」輸入目前密碼後更改",
    CHANGED_BY_EMAIL_CODE: "在登入頁用 email 驗證碼重設",
    CHANGED_BY_ADMIN: "由管理員產生臨時密碼",
}

Send = Callable[[str, str, str], None]


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _recipients(address: str) -> list[str]:
    """Who a mail to `address` really goes to: smtplib reads them back from the parsed header."""
    message = EmailMessage()
    try:
        message["To"] = address
        return [recipient for _name, recipient in getaddresses([str(message["To"])])]
    except (IndexError, ValueError):  # the standard library's parser fails on some malformed input
        return []


def normalize_email(email: str) -> str:
    """The address to bind, only if mail to it reaches exactly that address (TENG-84).

    Otherwise the code arrives although the stored text is not the runner's address, and a
    later password reset by the real address finds no account.
    """
    value = email.strip().lower()
    if len(value) > 254 or not EMAIL_PATTERN.fullmatch(value) or _recipients(value) != [value]:
        raise Invalid(BAD_EMAIL)
    return value


CODE_KEY_LABEL = b"running-shoes/email-code/v1"


def code_key(secret_key: str) -> bytes:
    """A key used only for email codes, derived from the app secret (SPEC-093).

    The same SECRET_KEY signs session tokens; deriving a purpose-bound key keeps the two
    uses apart, so neither kind of value can stand in for the other.
    """
    return hmac.new(secret_key.encode(), CODE_KEY_LABEL, hashlib.sha256).digest()


def _digest(secret_key: str, user_id: int, purpose: str, code: str) -> str:
    message = f"{user_id}:{purpose}:{code}".encode()
    return hmac.new(code_key(secret_key), message, hashlib.sha256).hexdigest()


def _issue(db: Session, user_id: int, purpose: str, email: str, secret_key: str) -> str:
    """Replace any earlier code for this purpose; the caller sends the returned code."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    with write_transaction(db):
        db.execute(delete(models.EmailCode).where(
            models.EmailCode.user_id == user_id, models.EmailCode.purpose == purpose))
        db.add(models.EmailCode(user_id=user_id, purpose=purpose, email=email,
                                code_hash=_digest(secret_key, user_id, purpose, code),
                                expires_at=_now() + timedelta(minutes=CODE_MINUTES), attempts=0))
    return code


def _send(send: Send, email: str, purpose: str, code: str) -> None:
    send(
        email,
        f"跑鞋追蹤驗證碼：{code}",
        f"你的驗證碼是 {code}，{CODE_MINUTES} 分鐘內有效，用途：{PURPOSE_TEXT[purpose]}。\n\n"
        "如果不是你本人操作，請忽略這封信，你的帳號不會有任何變更。\n",
    )


def _redeem(db: Session, account: tuple, user_id: int, purpose: str, code: str, secret_key: str,
            *, mismatch: Exception) -> str:
    """Spend one attempt, then compare; returns the code's email or raises one generic error.

    `account` names the exact account the request verified (TENG-44): if it was deleted or its
    session revoked, `mismatch` is raised before any code is counted or spent, so a stale caller
    never touches an account's codes.

    SPEC-085: the attempt is counted by a single conditional UPDATE before the comparison,
    so concurrent guesses cannot get past MAX_ATTEMPTS by all reading the same count.
    A matching code is deleted in that same transaction, so it is spent exactly once: two
    concurrent requests with the right code cannot both pass (the writer reservation
    serializes them, and the second finds no code).
    """
    current = (models.EmailCode.user_id == user_id, models.EmailCode.purpose == purpose)
    expected = _digest(secret_key, user_id, purpose, code.strip())
    email = None
    with write_transaction(db):
        if db.query(models.User.id).filter(*account).first() is None:
            raise mismatch
        spent = db.query(models.EmailCode).filter(
            *current, models.EmailCode.expires_at > _now(), models.EmailCode.attempts < MAX_ATTEMPTS,
        ).update({models.EmailCode.attempts: models.EmailCode.attempts + 1}, synchronize_session=False)
        row = db.query(models.EmailCode.code_hash, models.EmailCode.email).filter(*current).first() if spent else None
        if row is not None and hmac.compare_digest(row.code_hash, expected):
            email = str(row.email)
            db.execute(delete(models.EmailCode).where(*current))
    # Raised after the commit, so a wrong guess still spends its attempt.
    if email is None:
        raise Invalid(BAD_CODE)
    return email


def _email_owner(db: Session, email: str) -> models.User | None:
    return db.query(models.User).filter(func.lower(models.User.email) == email).first()


def _same_account(user: models.User) -> tuple:
    """Filters naming exactly the signed-in account as it was verified (SPEC-093, TENG-22).

    The verified account may have been deleted since, and a sign-out everywhere or password
    change revokes the session that asked for the write. User ids are never reused (v5.7.10);
    `backup_id` stays as a second check.
    """
    return (models.User.id == user.id, models.User.backup_id == user.backup_id,
            models.User.token_version == user.token_version)


def _require_account(db: Session, account: tuple) -> None:
    if db.query(models.User.id).filter(*account).first() is None:
        raise Conflict(CREDENTIALS_CHANGED)


def request_email_binding(db: Session, user: models.User, email: str, *, send: Send, secret_key: str) -> dict:
    address, user_id, account = normalize_email(email), user.id, _same_account(user)
    with write_transaction(db):
        _require_account(db, account)
        owner = _email_owner(db, address)
        if owner is not None and owner.id != user_id:
            raise Conflict(EMAIL_TAKEN)
        code = _issue(db, user_id, VERIFY_EMAIL, address, secret_key)
    _send(send, address, VERIFY_EMAIL, code)
    return {"ok": True}


def confirm_email_binding(db: Session, user: models.User, code: str, *, secret_key: str) -> dict:
    # Snapshot before the code is spent: that commit releases the writer, and the account may
    # be deleted before the second transaction below starts.
    user_id, account = user.id, _same_account(user)
    address = _redeem(db, account, user_id, VERIFY_EMAIL, code, secret_key,
                      mismatch=Conflict(CREDENTIALS_CHANGED))
    with write_transaction(db):
        owner = _email_owner(db, address)
        if owner is not None and owner.id != user_id:
            raise Conflict(EMAIL_TAKEN)
        changed = db.query(models.User).filter(*account).update(
            {models.User.email: address}, synchronize_session=False)
        if changed:
            # Every pending code went to the old address (or was already spent), so none may outlive it.
            db.execute(delete(models.EmailCode).where(models.EmailCode.user_id == user_id))
    if not changed:
        raise Conflict(CREDENTIALS_CHANGED)
    return {"email": address}


def remove_email(db: Session, user: models.User) -> dict:
    user_id, account = user.id, _same_account(user)
    with write_transaction(db):
        changed = db.query(models.User).filter(*account).update(
            {models.User.email: None}, synchronize_session=False)
        if changed:
            db.execute(delete(models.EmailCode).where(models.EmailCode.user_id == user_id))
    if not changed:
        raise Conflict(CREDENTIALS_CHANGED)
    return {"email": None}


def _account(db: Session, identifier: str) -> models.User | None:
    """The account an identifier names: its bound email first, then its username.

    Usernames may contain "@" (`bob@example.com`, `runner@taipei`), so an identifier that
    is not some account's bound email still falls back to the username lookup.
    """
    value = identifier.strip()
    if "@" in value:
        # Not `normalize_email`: an address bound before TENG-84 may break today's rules.
        owner = _email_owner(db, value.lower())
        if owner is not None:
            return owner
    return find_user(db, value)


def attempt_key(db: Session, identifier: str) -> str:
    """Rate-limit key for reset-code attempts: the account when it exists (SPEC-085).

    Username and email share one budget; an unknown identifier gets its own key, so
    the limit behaves the same whether or not the account exists. An unknown identifier is
    folded like the lookup itself (emails lowered, names A–Z only, SPEC-131), so spellings the
    lookup treats as one identifier share one budget.
    """
    user = _account(db, identifier)
    if user is not None:
        return f"user:{user.id}"
    value = identifier.strip()
    return "name:" + (value.lower() if "@" in value else username_key(value))


def request_password_reset(db: Session, identifier: str, *, send: Send, secret_key: str) -> dict:
    """Always the same answer: whether the account or its email exists is never revealed."""
    target = code = None
    # TENG-44: look the account up and issue its code in one writer reservation, and mail only
    # plain snapshots taken there: the account may be deleted as soon as the commit releases
    # the writer.
    with write_transaction(db):
        user = _account(db, identifier)
        if user is not None and user.email:
            target = str(user.email)
            code = _issue(db, user.id, RESET_PASSWORD, target, secret_key)
    if target is not None and code is not None:
        _send(send, target, RESET_PASSWORD, code)
    return {"ok": True}


def redeem_password_reset(db: Session, identifier: str, code: str, new_password: str, *, secret_key: str) -> int:
    """Reset the password with an emailed code; returns the id of the account that changed."""
    if len(new_password) < MIN_PASSWORD_LENGTH:
        raise Invalid(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    user = _account(db, identifier)
    if user is None:
        raise Invalid(BAD_CODE)
    user_id, backup_id, username = user.id, user.backup_id, user.username
    account = (models.User.id == user_id, models.User.backup_id == backup_id)
    redeemed_email = _redeem(db, account, user_id, RESET_PASSWORD, code, secret_key, mismatch=Invalid(BAD_CODE))
    hashed_password = get_password_hash(new_password)
    with write_transaction(db):
        # The code proves only the address it was sent to: if that address is no longer the
        # account's (rebound or removed, even while bcrypt ran) or the account was replaced,
        # nothing is written.
        changed = db.query(models.User).filter(
            models.User.id == user_id, models.User.backup_id == backup_id,
            func.lower(models.User.email) == redeemed_email.lower(),
        ).update(
            {models.User.hashed_password: hashed_password, models.User.token_version: models.User.token_version + 1},
            synchronize_session=False)
        if changed:
            db.execute(delete(models.EmailCode).where(models.EmailCode.user_id == user_id))
            clear_login_failures(db, username)
    if not changed:
        raise Invalid(BAD_CODE)
    return user_id


def notify_password_changed(db: Session, user_id: int, how: str, *, send: Send, when: datetime) -> bool:
    """Tell the bound email that the password changed (SPEC-083); no email, no notice.

    `user_id` is the account whose password changed, never an identifier to resolve again:
    a username may look like another account's email. `when` is the instant of the change;
    the message shows it on the account's clock (SPEC-147).
    """
    user = db.get(models.User, user_id)
    if user is None or not user.email:
        return False
    zone = zone_for(user)
    send(
        user.email,
        "跑鞋追蹤：你的密碼已變更",
        f"你的跑鞋追蹤帳號「{user.username}」的密碼在 {when.astimezone(zone):%Y-%m-%d %H:%M}"
        f"（{zone_label(zone, when)}）變更了。\n"
        f"方式：{NOTICE_HOW[how]}。所有裝置上的登入都已登出。\n\n"
        "如果是你本人操作，不用理會這封信。\n"
        "如果不是你，請立刻在登入頁按「忘記密碼？」用這個 email 重設密碼，並通知管理員。\n",
    )
    return True
