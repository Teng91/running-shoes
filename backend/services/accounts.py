"""Account use cases; transport adapters supply configuration and credentials."""
import secrets
from functools import cache

from sqlalchemy import and_, delete, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import clock, models
from backend.credentials import (
    create_access_token,
    get_password_hash,
    session_started_at,
    verify_password,
)
from backend.database import Base
from backend.services import invites
from backend.services.errors import CapacityExceeded, Conflict, Invalid, NotFound, Unauthorized
from backend.services.identifiers import allocate_id
from backend.services.transactions import write_transaction
from backend.settings import account_name_key

MIN_PASSWORD_LENGTH = 8
REGISTRATION_CLOSED = "Registration is closed"
USERNAME_TAKEN = "Username already registered"
ADMIN_CANNOT_DELETE = "Admin accounts cannot be deleted"
INCORRECT_PASSWORD = "Incorrect password"
CREDENTIALS_CHANGED = "密碼已被更新，請重新登入後再試"


def username_key(username: str) -> str:
    """The account identity of a typed name: trimmed, with ASCII letters lowered.

    SPEC-093: SQLite's lower(), which backs the unique uq_users_username_lower index, only
    folds A–Z. Python's lower() also folds letters such as "Ä", so "Ärger" could not log in
    with the name it registered. Matching SQLite keeps lookup, uniqueness and lockouts one rule.
    """
    return account_name_key(username)


def find_user(db: Session, username: str) -> models.User | None:
    """Usernames are case-insensitive (SPEC-075): "Runner" and "runner" are one account."""
    return db.query(models.User).filter(func.lower(models.User.username) == username_key(username)).first()


@cache
def _unknown_user_hash() -> str:
    # Unknown usernames still pay one bcrypt check, so response time does not
    # reveal which accounts exist.
    return get_password_hash("unknown-user-timing-equalizer")


def register(db: Session, username: str, password: str, *, max_users: int,
             mode: str = "open", invite_code: str = "", admin_names: frozenset[str] = frozenset()):
    """Create an account; ``admin_names`` are the ``ADMIN_USERNAMES`` keys (``account_name_key``).

    SPEC-085/093: sign-up never lets anyone claim an admin name that is not registered yet
    (or no longer is), because admin rights follow the name. The only exception is the very
    first account of a new deployment, registered while ``REGISTRATION_MODE=open``; later
    admins register an ordinary account first and are then added to ``ADMIN_USERNAMES``.
    The answer is the same as for a taken name, so sign-up does not reveal which names are admins.

    SPEC-088: in invite mode the invite is checked before the name, so without a valid
    invite sign-up cannot be used to find out which names are taken.
    """
    if mode == "closed":
        raise Invalid(REGISTRATION_CLOSED)
    if mode == "invite" and not invite_code.strip():
        raise Invalid(invites.INVALID_INVITE)
    if len(password) < MIN_PASSWORD_LENGTH:
        raise Invalid(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    username = username.strip()
    if not username:
        raise Invalid("Username cannot be empty")
    if len(username) > 50:
        raise Invalid("Username must be 50 characters or fewer")
    # Hash before taking the SQLite writer so bcrypt cannot block other writes.
    hashed_password = get_password_hash(password)
    with write_transaction(db):
        if mode == "invite":
            # Same transaction: a refused registration rolls back and never spends the invite.
            invites.redeem_invite(db, invite_code)
        user_count = db.query(models.User).count()
        bootstrap = mode == "open" and user_count == 0
        if find_user(db, username) or (username_key(username) in admin_names and not bootstrap):
            raise Invalid(USERNAME_TAKEN)
        if user_count >= max_users:
            raise CapacityExceeded("Registration capacity has been reached")
        user = models.User(id=allocate_id(db, "users"), username=username, hashed_password=hashed_password)
        db.add(user)
    db.refresh(user)
    return user


def _release_connection(db: Session) -> None:
    """Return the session's connection to the pool before bcrypt runs (TENG-87).

    bcrypt takes a good part of a second, and simultaneous password checks would otherwise hold
    the whole pool. Only reads came before it, so there is nothing to lose, but loaded rows
    expire: take plain snapshots of every needed column first. The session reconnects on demand.
    """
    db.rollback()


def login(db: Session, username: str, password: str, *, secret_key: str):
    user = find_user(db, username)
    if user is None:
        _release_connection(db)
        verify_password(password, _unknown_user_hash())
        raise Unauthorized("Incorrect username or password")
    stored_hash = user.hashed_password
    claims = {"sub": user.username, "token_version": user.token_version, "aid": user.backup_id}
    _release_connection(db)
    if not verify_password(password, stored_hash):
        raise Unauthorized("Incorrect username or password")
    token = create_access_token(claims, secret_key=secret_key)
    return {"access_token": token, "token_type": "bearer"}


def renew_session(user: models.User, claims: dict, *, secret_key: str) -> dict:
    """A fresh 7-day token for a still-valid session, capped 30 days after sign-in (SPEC-143).

    The caller has verified ``claims`` against ``user``; the sign-in time is carried over, so
    renewing never extends a session past ``SESSION_MAX_AGE_DAYS``.
    """
    token = create_access_token(
        {"sub": user.username, "token_version": user.token_version, "aid": user.backup_id,
         "auth_time": session_started_at(claims)},
        secret_key=secret_key,
    )
    return {"access_token": token, "token_type": "bearer"}


def change_password(db: Session, username: str, old_password: str, new_password: str):
    if len(new_password) < MIN_PASSWORD_LENGTH:
        raise Invalid(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    user = find_user(db, username)
    if user is None:
        _release_connection(db)
        verify_password(old_password, _unknown_user_hash())
        raise Unauthorized("Incorrect username or old password")
    user_id, previous_hash, previous_version = user.id, user.hashed_password, user.token_version
    _release_connection(db)
    if not verify_password(old_password, previous_hash):
        raise Unauthorized("Incorrect username or old password")
    # Hash before taking the SQLite writer; the conditional update detects a
    # concurrent change made after the password was verified.
    hashed_password = get_password_hash(new_password)
    with write_transaction(db):
        changed = db.query(models.User).filter(
            models.User.id == user_id,
            models.User.hashed_password == previous_hash,
            models.User.token_version == previous_version,
        ).update(
            {
                models.User.token_version: models.User.token_version + 1,
                models.User.hashed_password: hashed_password,
            },
            synchronize_session=False,
        )
        if not changed:
            raise Conflict(CREDENTIALS_CHANGED)
        _void_email_codes(db, user_id)
    return {"ok": True, "user_id": user_id}


def _void_email_codes(db: Session, user_id: int) -> None:
    """A new password voids every pending email code, or an older reset code could replace it (TENG-23)."""
    db.execute(delete(models.EmailCode).where(models.EmailCode.user_id == user_id))


def clear_login_failures(db: Session, username: str) -> None:
    """A reset password starts with no failed logins: they were guesses at the old one (TENG-88).

    Call it only in the transaction that stores the reset password, so nothing else lifts a
    lockout. `auth-failure-client` keys are `address|account`; an address holds no "|" but a
    username may, so the account is all that follows the first one, compared exactly.
    """
    account, key = username_key(username), models.RateLimitBucket.bucket_key
    db.execute(delete(models.RateLimitBucket).where(or_(
        and_(models.RateLimitBucket.scope == "auth-failure-account", key == account),
        and_(models.RateLimitBucket.scope == "auth-failure-client",
             func.substr(key, func.instr(key, "|") + 1) == account),
    )))


def _update_same_account(db: Session, user: models.User, values: dict) -> None:
    """Write ``values`` only to the account and session state the request verified (TENG-46).

    The snapshot is taken before the writer is reserved: the account may be deleted since then,
    and a sign-out everywhere or password change revokes the verifying session. User ids are
    never reused (v5.7.10); ``backup_id`` stays as a second check. ``users`` is not audited, so
    the write needs no write context that would fail its foreign key for a deleted account.
    """
    user_id, backup_id, token_version = user.id, user.backup_id, user.token_version
    with write_transaction(db):
        changed = db.query(models.User).filter(
            models.User.id == user_id,
            models.User.backup_id == backup_id,
            models.User.token_version == token_version,
        ).update(values, synchronize_session=False)
        if not changed:
            raise Conflict(CREDENTIALS_CHANGED)


def logout_everywhere(db: Session, user: models.User) -> dict:
    """SPEC-088: end every session of the account, this one included, keeping the password."""
    _update_same_account(db, user, {models.User.token_version: models.User.token_version + 1})
    return {"ok": True}


def set_timezone(db: Session, user: models.User, name: str) -> dict:
    """SPEC-147: the IANA zone that decides the account's today, months and run-date limit.

    Stored dates are calendar days and stay as they are; only what counts as today moves.
    """
    if not clock.is_timezone_name(name):
        raise Invalid("Unknown time zone")
    _update_same_account(db, user, {models.User.timezone: name})
    zone = clock.zone(name)
    return {"timezone": zone.key, "today": clock.local_today(zone).isoformat()}


_ACCOUNT_ID_SCOPES = ("agent-user", "agent-user-daily", "model-refresh-user",
                      "restore-preview-user", "strava-upload-user")


def account_rate_limit_buckets(user_id: int) -> tuple[tuple[str, str], ...]:
    """(scope, bucket key) pairs that name this account in `backend.rate_limits` windows (SPEC-093).

    Per-account windows use the bare id; mail and code-attempt windows prefix it. Each key is
    tied to its scope (TENG-46): a username such as "1" keys the `auth-failure-account`
    lockout, which deleting the account with id 1 must leave alone.
    """
    account = f"user:{user_id}"
    return (
        *((scope, str(user_id)) for scope in _ACCOUNT_ID_SCOPES),
        ("mail-account", account), ("mail-account", f"reset:{account}"),
        ("code-attempt", f"verify_email:{account}"), ("code-attempt", f"reset_password:{account}"),
    )


def _account_tables():
    """Every table holding per-account rows, children before parents (SPEC-075)."""
    return [table for table in reversed(Base.metadata.sorted_tables)
            if table.name != "users" and "user_id" in table.columns]


def _require_unchanged_account(db: Session, user_id: int, backup_id: str,
                               previous_hash: str, previous_version: int) -> None:
    """Refuse a write whose verified account changed while bcrypt ran without the writer lock.

    The account may have been deleted (SPEC-093), and a password change or sign-out everywhere
    revokes the verifying session. User ids are never reused (v5.7.10); ``backup_id`` stays as
    a second check.
    """
    unchanged = db.query(models.User.id).filter(
        models.User.id == user_id,
        models.User.backup_id == backup_id,
        models.User.hashed_password == previous_hash,
        models.User.token_version == previous_version,
    ).first()
    if unchanged is None:
        raise Conflict(CREDENTIALS_CHANGED)


def _delete_account_rows(db: Session, user_id: int) -> None:
    for table in _account_tables():
        db.execute(delete(table).where(table.c.user_id == user_id))
    # Deleting audited rows wrote fresh audit events and a write context; clear them last.
    db.execute(delete(models.AuditEvent).where(models.AuditEvent.user_id == user_id))
    db.execute(delete(models.WriteContext).where(models.WriteContext.user_id == user_id))
    # SPEC-093: per-account throttling windows are keyed by the id without a foreign key, so
    # they are removed here with the rest of the account.
    db.execute(delete(models.RateLimitBucket).where(or_(*(
        and_(models.RateLimitBucket.scope == scope, models.RateLimitBucket.bucket_key == key)
        for scope, key in account_rate_limit_buckets(user_id)))))
    db.execute(delete(models.User).where(models.User.id == user_id))


def delete_account(db: Session, user: models.User, password: str, *, is_admin: bool = False) -> dict:
    """Permanently remove the account and everything it owns, after re-checking the password.

    SPEC-085: an admin account cannot be deleted. Admin rights follow the name, so a freed
    name would let the next person who registers it manage invites and every password.
    """
    if is_admin:
        raise Invalid(ADMIN_CANNOT_DELETE)
    # Snapshot the verified account before bcrypt runs without the SQLite writer, so the
    # deletion below can prove it still removes that same account with the same credentials.
    user_id, backup_id = user.id, user.backup_id
    previous_hash, previous_version = user.hashed_password, user.token_version
    _release_connection(db)
    if not verify_password(password, previous_hash):
        # 400, not 401: a mistyped password must not look like an expired session and sign out.
        raise Invalid(INCORRECT_PASSWORD)
    try:
        with write_transaction(db, user_id, reason="account.delete"):
            _require_unchanged_account(db, user_id, backup_id, previous_hash, previous_version)
            _delete_account_rows(db, user_id)
    except (IntegrityError, Unauthorized) as error:
        # The write context cannot reference a user row that was deleted meanwhile.
        raise Conflict(CREDENTIALS_CHANGED) from error
    db.expunge_all()
    return {"ok": True}


def admin_reset_password(db: Session, username: str) -> dict:
    """Give an account a one-off temporary password and sign out its sessions (SPEC-075)."""
    user = find_user(db, username)
    if user is None:
        raise NotFound("User not found")
    user_id, backup_id, stored_name = user.id, user.backup_id, user.username
    _release_connection(db)
    temporary = secrets.token_urlsafe(9)
    hashed_password = get_password_hash(temporary)
    with write_transaction(db):
        # The account may have been deleted while bcrypt ran (SPEC-093): only the account that
        # was looked up may receive the temporary password.
        changed = db.query(models.User).filter(
            models.User.id == user_id, models.User.backup_id == backup_id,
        ).update(
            {models.User.hashed_password: hashed_password, models.User.token_version: models.User.token_version + 1},
            synchronize_session=False,
        )
        if not changed:
            raise NotFound("User not found")
        _void_email_codes(db, user_id)
        clear_login_failures(db, stored_name)
    return {"user_id": user_id, "username": stored_name, "temporary_password": temporary}
