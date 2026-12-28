"""SPEC-182: an upload is read only for a signed-in client that holds one of the upload slots."""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import credentials
from backend.app_factory import create_app
from backend.middleware import MAX_CONCURRENT_UPLOADS, UploadLimitMiddleware
from backend.models import User
from backend.settings import settings
from unit_tests.token_helpers import create_access_token, token_for

SECRET = "synthetic-upload-key" * 2
UPLOAD_PATHS = [
    "/api/runs/import/strava",
    "/api/runs/import/strava/preview",
    "/api/account-restore/preview",
]
LAST_PART = {"type": "http.request", "body": b"{}", "more_body": False}


def bearer(token: str) -> str:
    return f"Bearer {token}"


def signed(**claims) -> str:
    return create_access_token({"sub": "runner", **claims}, secret_key=SECRET)


def expired() -> str:
    long_ago = datetime.now(UTC) - timedelta(days=60)
    return credentials.create_access_token({"sub": "runner"}, secret_key=SECRET, now=long_ago)


def upload_scope(path: str = UPLOAD_PATHS[0], authorization: str | None = None) -> dict:
    headers = [] if authorization is None else [(b"authorization", authorization.encode())]
    app = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(secret_key=SECRET)))
    return {"type": "http", "method": "POST", "path": path, "headers": headers, "app": app}


class Client:
    """One ASGI connection: ``receive`` hands out queued messages, then stalls like a slow client."""

    def __init__(self, *messages):
        self.messages = list(messages)
        self.reads = 0
        self.sent: list[dict] = []

    async def receive(self):
        self.reads += 1
        if not self.messages:
            await asyncio.Event().wait()
        return self.messages.pop(0)

    async def send(self, message):
        self.sent.append(message)

    @property
    def status(self) -> int | None:
        return self.sent[0]["status"] if self.sent else None

    @property
    def headers(self) -> dict[bytes, bytes]:
        return dict(self.sent[0]["headers"])

    @property
    def error(self) -> dict:
        return json.loads(self.sent[1]["body"])["error"]


async def accept(_scope, receive, send):
    """A route that reads its body and answers 200."""
    await receive()
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b""})


def guard(route=accept, **options) -> UploadLimitMiddleware:
    return UploadLimitMiddleware(route, max_bytes=100, max_backup_bytes=100, **options)


async def upload(middleware, client, authorization=None):
    scope = upload_scope(authorization=authorization or bearer(signed()))
    await middleware(scope, client.receive, client.send)
    return client


def free_slots(middleware) -> int:
    """How many more uploads would be let in right now."""
    taken = 0
    while middleware.upload_slots.acquire(blocking=False):
        taken += 1
    for _ in range(taken):
        middleware.upload_slots.release()
    return taken


@pytest.mark.parametrize("path", UPLOAD_PATHS)
@pytest.mark.parametrize("authorization", [
    None,
    "Basic cnVubmVyOnNlY3JldA==",
    "Bearer ",
    "Bearer not.a.token",
    bearer(create_access_token({"sub": "runner"}, secret_key="another-signing-key" * 2)),
    bearer(expired()),
], ids=["missing", "basic", "empty", "malformed", "foreign key", "expired"])
def test_an_upload_without_a_valid_token_is_refused_before_reading(path, authorization):
    async def unreachable(_scope, _receive, _send):
        raise AssertionError("the upload must not reach the route")

    client = Client(LAST_PART)
    asyncio.run(guard(unreachable)(upload_scope(path, authorization), client.receive, client.send))
    assert client.status == 401 and client.error["code"] == "unauthorized"
    assert client.headers[b"www-authenticate"] == b"Bearer"
    assert client.reads == 0


def test_uploads_beyond_the_slots_are_refused_before_reading():
    async def scenario():
        middleware = guard()
        stalled = [Client({"type": "http.request", "body": b"x", "more_body": True})
                   for _ in range(MAX_CONCURRENT_UPLOADS)]
        tasks = [asyncio.create_task(upload(middleware, client)) for client in stalled]
        await asyncio.sleep(0)
        refused = await upload(middleware, Client(LAST_PART))
        assert refused.status == 429 and refused.error["code"] == "rate_limited"
        assert refused.headers[b"retry-after"] == b"5"
        assert refused.reads == 0
        # Small JSON writes do not need a slot.
        other = Client(LAST_PART)
        await middleware(upload_scope("/api/goals"), other.receive, other.send)
        assert other.status == 200
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        assert (await upload(middleware, Client(LAST_PART))).status == 200

    asyncio.run(scenario())


def test_the_slot_is_held_until_the_route_has_answered():
    """The route still holds the file while it parses it, so the memory is not free yet."""
    async def scenario():
        reached, finish = asyncio.Event(), asyncio.Event()

        async def slow_route(scope, receive, send):
            reached.set()
            await finish.wait()
            await accept(scope, receive, send)

        middleware = guard(slow_route, max_uploads=1)
        task = asyncio.create_task(upload(middleware, Client(LAST_PART)))
        await reached.wait()
        assert (await upload(middleware, Client(LAST_PART))).status == 429
        finish.set()
        assert (await task).status == 200
        assert free_slots(middleware) == 1

    asyncio.run(scenario())


def test_a_disconnected_or_refused_upload_gives_its_slot_back():
    async def broken_route(_scope, _receive, _send):
        raise RuntimeError("route failed")

    async def scenario():
        part = {"type": "http.request", "body": b"x", "more_body": True}
        middleware = guard(max_uploads=1)
        gone = await upload(middleware, Client(part, {"type": "http.disconnect"}))
        assert gone.sent == [] and free_slots(middleware) == 1
        oversized = await upload(middleware, Client({**part, "body": b"x" * 101}))
        assert oversized.status == 413 and free_slots(middleware) == 1
        failing = guard(broken_route, max_uploads=1)
        with pytest.raises(RuntimeError):
            await upload(failing, Client(LAST_PART))
        assert free_slots(failing) == 1

    asyncio.run(scenario())


def test_a_stalled_upload_times_out_and_gives_its_slot_back():
    async def scenario():
        middleware = guard(max_uploads=1, upload_timeout_seconds=0.01)
        stalled = await upload(middleware, Client({"type": "http.request", "body": b"x", "more_body": True}))
        assert stalled.status == 408
        assert stalled.headers[b"connection"] == b"close"
        assert free_slots(middleware) == 1

    asyncio.run(scenario())


def test_the_time_limit_covers_the_transfer_not_the_route():
    """Parsing a large import may take longer than a transfer is allowed to."""
    async def slow_route(scope, receive, send):
        await asyncio.sleep(0.05)
        await accept(scope, receive, send)

    async def scenario():
        middleware = guard(slow_route, upload_timeout_seconds=0.01)
        assert (await upload(middleware, Client(LAST_PART))).status == 200

    asyncio.run(scenario())


@pytest.fixture
def signed_in(tmp_path):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    (tmp_path / "index.html").write_text("<!doctype html><title>shell</title>", encoding="utf-8")
    sessions = sessionmaker(bind=engine)
    app = create_app(replace(settings, seed_data=False, frontend_dir=tmp_path, secret_key=SECRET),
                     db_engine=engine, session_factory=sessions)
    with TestClient(app) as client:
        with sessions() as db:
            user = User(username="runner", hashed_password="unused", backup_id="runner-backup-id")
            db.add(user)
            db.commit()
            token = token_for(user, secret_key=SECRET)
        yield client, sessions, token
    engine.dispose()


def test_the_app_answers_an_unsigned_upload_like_any_other_route(signed_in):
    client, _sessions, _token = signed_in
    for headers in ({}, {"Authorization": "Bearer not.a.token"}):
        expected = client.get("/api/shoes/active", headers=headers)
        assert expected.status_code == 401
        for path in UPLOAD_PATHS:
            refused = client.post(path, headers=headers, content=b"x" * 8192)
            assert refused.status_code == 401
            assert refused.json() == expected.json()
            assert refused.headers["www-authenticate"] == expected.headers["www-authenticate"]
            assert refused.headers["x-request-id"]


def test_signed_in_uploads_work_one_after_another_and_revoked_sessions_do_not(signed_in):
    client, sessions, token = signed_in
    headers = {"Authorization": f"Bearer {token}"}
    csv = "Activity ID,Activity Date,Activity Type,Activity Gear,Distance\n1,2026-01-05,Run,Rider,5000\n"

    def preview():
        return client.post("/api/runs/import/strava/preview", headers=headers,
                           files={"file": ("activities.csv", csv, "text/csv")})

    for _ in range(MAX_CONCURRENT_UPLOADS + 1):
        response = preview()
        assert response.status_code == 200 and response.json()["run_count"] == 1
    # The signature still holds; the account's session version is the route's check.
    with sessions() as db:
        db.query(User).update({User.token_version: User.token_version + 1})
        db.commit()
    revoked = preview()
    assert revoked.status_code == 401
    assert revoked.json()["detail"] == "Session expired; please log in again"
