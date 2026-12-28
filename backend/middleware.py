"""Application middleware that is independent from the composition root."""

import asyncio
import logging
import threading
import time
from collections import OrderedDict
from ipaddress import IPv6Address, IPv6Network, ip_address
from typing import ClassVar, NamedTuple

from fastapi.responses import JSONResponse
from fastapi.security.utils import get_authorization_scheme_param
from jwt import InvalidTokenError
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend import credentials
from backend.settings import Settings, megabytes_label

logger = logging.getLogger("running_shoes.http")

# Applied to every HTTP response (SPEC-054). The page's script/style policy is a
# build-time <meta> CSP in index.html because it carries hashes of the shell's
# inline scripts; these header-only directives cannot be delivered by <meta>.
SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"content-security-policy", b"frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    # SPEC-071: browsers only honour this over HTTPS; Fly already redirects HTTP.
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
)

# SPEC-182: an upload of up to 11 MB is held in memory whole and copied while it is parsed;
# production has 256 MB. The time limit matches the client's TRANSFER_TIMEOUT_MS.
MAX_CONCURRENT_UPLOADS = 2
UPLOAD_TIMEOUT_SECONDS = 90.0
UPLOAD_BUSY_DETAIL = "目前有其他檔案正在上傳，請稍後再試。"
UPLOAD_TIMEOUT_DETAIL = "上傳逾時，請確認網路後再試一次。"


class SecurityHeadersMiddleware:
    """Add browser hardening headers without overriding ones a response already set."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _value in headers}
                headers.extend(item for item in SECURITY_HEADERS if item[0] not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_security_headers)


class UnhandledErrorMiddleware:
    """Answer an unhandled exception from inside the header middlewares.

    Starlette's own 500 comes from outside every ``add_middleware()`` layer, even with an
    ``Exception`` handler registered, so it would carry neither the hardening headers nor
    X-Request-ID. The exception goes to the server log only, never into the response.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        response_started = False

        async def track_start(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, track_start)
        except Exception:
            # A response that is already streaming cannot become a 500: let the server cut it off.
            if response_started:
                raise
            logger.exception("Unhandled error (request_id=%s)", scope.get("state", {}).get("request_id"))
            detail = "伺服器發生錯誤，請稍後再試。"
            response = JSONResponse(
                {"detail": detail, "error": {"code": "internal_error", "message": detail}}, status_code=500,
            )
            await response(scope, receive, send)


def _client_network(value: str) -> str | None:
    """The part of an address its user cannot change at will; None when it is not an IP address.

    An IPv6 customer gets at least a /64 and may use any address in it, so the whole prefix is
    one client (TENG-82). IPv4-mapped addresses stay the IPv4 address they carry; otherwise
    every IPv4 client would share one prefix.
    """
    try:
        address = ip_address(value)
    except ValueError:
        return None
    if not isinstance(address, IPv6Address):
        return str(address)
    if address.ipv4_mapped is not None:
        return str(address.ipv4_mapped)
    return str(IPv6Network((int(address), 64), strict=False))


def client_address(fly_client_ip: str | None, peer_host: str | None, settings: Settings) -> str:
    """The key of every per-address limit; trusts Fly's client-IP header only behind Fly's proxy."""
    fly_client = _client_network((fly_client_ip or "").strip()) if settings.is_fly_runtime else None
    peer = peer_host or "unknown"
    return fly_client or _client_network(peer) or peer[:64]


class ApiRequestLimiter:
    """In-memory per-address budget for every API request (SPEC-073).

    A flood must not cost a SQLite write per request, so unlike the SQLite windows in
    rate_limits.py this one lives in process memory: production runs one Uvicorn process, and a restart
    simply starts a fresh minute. At most ``max_clients`` addresses are tracked; the
    oldest windows are dropped first, so memory stays bounded under spoofed sources.
    """

    def __init__(self, max_clients: int = 10_000, seconds: int = 60):
        self.max_clients = max_clients
        self.seconds = seconds
        self._windows: OrderedDict[str, tuple[float, int]] = OrderedDict()
        self._lock = threading.Lock()

    def take(self, key: str, limit: int, now: float | None = None) -> int | None:
        """Count one request; return the seconds to wait when the window is full, else None."""
        current = time.monotonic() if now is None else now
        with self._lock:
            started, count = self._windows.get(key, (current, 0))
            if current - started >= self.seconds:
                started, count = current, 0
            if count >= limit:
                return max(1, int(self.seconds - (current - started)) + 1)
            self._windows[key] = (started, count + 1)
            self._windows.move_to_end(key)
            while len(self._windows) > self.max_clients:
                self._windows.popitem(last=False)
            return None

    def __len__(self) -> int:
        return len(self._windows)


class ApiRateLimitMiddleware:
    """Per-address request budget for every /api/ route, checked before any database work (SPEC-073)."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        state = scope["app"].state
        settings = state.settings
        headers = dict(scope.get("headers") or [])
        fly_ip = headers.get(b"fly-client-ip", b"").decode("latin-1")
        peer = scope.get("client")
        key = client_address(fly_ip, peer[0] if peer else None, settings)
        retry_after = state.api_rate_limiter.take(key, settings.api_rate_limit_per_minute)
        if retry_after is None:
            await self.app(scope, receive, send)
            return
        detail = "請求過於頻繁，請稍後再試。"
        response = JSONResponse(
            {"detail": detail, "error": {"code": "rate_limited", "message": detail}},
            status_code=429, headers={"Retry-After": str(retry_after)},
        )
        await response(scope, receive, send)


class BodyLimit(NamedTuple):
    """How large a request body may be, and whether it is a file upload (SPEC-182)."""

    max_bytes: int
    detail: str
    is_upload: bool = False


class UploadLimitMiddleware:
    """Reject oversized request bodies before form or JSON parsing (SPEC-142).

    Strava CSV and backup-restore uploads keep their own limits; every other /api/ body
    (JSON commands, chat turns, sign-in forms) is capped at ``max_api_bytes`` so an
    unauthenticated request cannot make the process parse megabytes of JSON.

    An upload is held in memory whole, so none of it is read until the request carries a
    token this app signed and one of ``max_uploads`` slots is free (SPEC-182). The slot is
    kept until the response is done, and a body that takes longer than
    ``upload_timeout_seconds`` to arrive is given up, so a stalled client cannot keep it.
    """

    _paths: ClassVar[frozenset[str]] = frozenset({
        "/api/runs/import/strava",
        "/api/runs/import/strava/preview",
    })
    _body_methods: ClassVar[frozenset[str]] = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    def __init__(self, app: ASGIApp, max_bytes: int, max_backup_bytes: int,
                 max_api_bytes: int = 1024 * 1024, max_uploads: int = MAX_CONCURRENT_UPLOADS,
                 upload_timeout_seconds: float = UPLOAD_TIMEOUT_SECONDS):
        self.app = app
        self.max_bytes = max_bytes
        self.max_backup_bytes = max_backup_bytes
        self.max_api_bytes = max_api_bytes
        self.upload_timeout_seconds = upload_timeout_seconds
        self.upload_slots = threading.BoundedSemaphore(max_uploads)

    def _limit(self, scope: Scope) -> BodyLimit | None:
        """The byte limit and rejection text for this request, or None when it is not limited."""
        path = scope.get("path") or ""
        if scope["type"] != "http" or scope.get("method") not in self._body_methods:
            return None
        if path == "/api/account-restore/preview" and scope.get("method") == "POST":
            return BodyLimit(self.max_backup_bytes, f"備份不可超過 {megabytes_label(self.max_backup_bytes)}", True)
        if path in self._paths and scope.get("method") == "POST":
            return BodyLimit(self.max_bytes, f"Strava 上傳請求不可超過 {megabytes_label(self.max_bytes)}", True)
        if path.startswith("/api/"):
            return BodyLimit(self.max_api_bytes, f"請求內容不可超過 {megabytes_label(self.max_api_bytes)}")
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        limit = self._limit(scope)
        if limit is None:
            await self.app(scope, receive, send)
            return
        declared_size = _declared_size(dict(scope.get("headers", [])))
        if declared_size is not None and declared_size > limit.max_bytes:
            await _too_large(limit.detail)(scope, receive, send)
            return
        if limit.is_upload:
            await self._upload(limit, scope, receive, send)
            return
        await self._read_and_forward(limit, scope, receive, send)

    async def _upload(self, limit: BodyLimit, scope: Scope, receive: Receive, send: Send) -> None:
        """Read an upload only for a signed-in client, while holding one of the slots."""
        refusal = _token_refusal(scope)
        if refusal is not None:
            await _refused(401, "unauthorized", refusal, {"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        # Refused at once instead of queued, like the restore and Strava parsing slots.
        if not self.upload_slots.acquire(blocking=False):
            await _refused(429, "rate_limited", UPLOAD_BUSY_DETAIL, {"Retry-After": "5"})(scope, receive, send)
            return
        try:
            await self._read_and_forward(limit, scope, receive, send, self.upload_timeout_seconds)
        finally:
            self.upload_slots.release()

    async def _read_and_forward(self, limit: BodyLimit, scope: Scope, receive: Receive, send: Send,
                                timeout_seconds: float | None = None) -> None:
        try:
            async with asyncio.timeout(timeout_seconds):
                status, body = await _read_limited_body(receive, limit.max_bytes)
        except TimeoutError:
            # The rest of the body may never come, so the connection cannot be reused.
            await _refused(408, "http_error", UPLOAD_TIMEOUT_DETAIL, {"Connection": "close"})(scope, receive, send)
            return
        if status == "disconnected":
            return
        if status == "too_large":
            await _too_large(limit.detail)(scope, receive, send)
            return
        # Hand the body over once and drop this reference, so the request does not keep
        # an extra copy of an upload of up to max_bytes while it is being processed.
        pending = [bytes(body)]
        del body

        async def replay_receive() -> Message:
            if pending:
                return {"type": "http.request", "body": pending.pop(), "more_body": False}
            # After the body, wait for the real disconnect: streamed (SSE) responses
            # listen for it and must not be cancelled by a synthetic one.
            return await receive()

        await self.app(scope, replay_receive, send)


def _declared_size(headers: dict) -> int | None:
    content_length = headers.get(b"content-length", b"")
    try:
        return int(content_length) if content_length else None
    except ValueError:
        return None


def _refused(status_code: int, code: str, detail: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"detail": detail, "error": {"code": code, "message": detail}},
                        status_code=status_code, headers=headers)


def _too_large(detail: str) -> JSONResponse:
    return _refused(413, "too_large", detail)


def _token_refusal(scope: Scope) -> str | None:
    """Why the bearer token cannot belong to a session, or None when its signature and expiry hold.

    No database work: the route's ``get_current_user`` still checks the account and its
    token version. The texts are the ones that dependency answers with.
    """
    scheme, token = get_authorization_scheme_param(Headers(scope=scope).get("authorization"))
    if scheme.lower() != "bearer" or not token:
        return "Not authenticated"
    try:
        credentials.decode_access_token(token, secret_key=scope["app"].state.settings.secret_key)
    except InvalidTokenError:
        return "Could not validate credentials"
    return None


async def _read_limited_body(receive: Receive, max_bytes: int) -> tuple[str, bytearray]:
    """("ok", body), or ("too_large" / "disconnected", what arrived) as soon as either happens."""
    body = bytearray()
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return "disconnected", body
        if message["type"] != "http.request":
            continue
        body.extend(message.get("body", b""))
        if len(body) > max_bytes:
            return "too_large", body
        if not message.get("more_body", False):
            return "ok", body
