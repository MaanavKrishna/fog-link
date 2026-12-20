"""Protection around the API: body size limit, per-client rate limits, security headers.

Rate limits are counted in the shared store, so they hold across Lambda instances. The client is identified by
a salted hash of its address (rotated daily); no address is stored.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import secrets
from collections.abc import Awaitable, Callable, MutableMapping
from datetime import UTC, datetime
from typing import Any

from foglink.store.base import Store

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

MAX_BODY_BYTES = 64 * 1024
MAX_EXPLAIN_BODY_BYTES = 512 * 1024  # an assessment echoed back for /explain is larger
MAX_MEDIA_BODY_BYTES = 4 * 1024 * 1024  # a ticket photo, PDF or voice clip (v2); Lambda's 6 MB payload fits it base64
MEDIA_UPLOAD_PATHS = {"/api/v2/parse/upload", "/api/v2/parse/voice"}
# Requests per client per minute, by route group. A client is one IPv4 address or one IPv6 /64 (see client_key).
# - read: static data plus cached airport weather (aviationweather.gov is free, cached 5 minutes per airport, and kept
#   warm by the weather job; the pulse polls adsb.fi at most once a minute per tracked airport whatever the traffic).
#   Sized for one person dragging the delay slider and flipping day, route and language quickly, with headroom.
# - assess: can call RailRadar or AeroDataBox. Their quotas are protected by the cache and the monthly, daily and
#   per-client daily budgets in the adapters; this cap only bounds the Lambda work of a fast slider.
# - text: can call the text model (also capped per client per day). Called on demand, not on every change.
# - watch: creates schedules and sends email.
# - media: v2 upload and voice parsing and speech (Amazon Textract, Transcribe, Polly are paid per use).
# - preview: the web server's link previews, many visitors behind one address (see PREVIEW_HEADER).
LIMITS = {"read": 240, "assess": 120, "text": 20, "watch": 20, "media": 10, "preview": 300}
# All groups together, per client per minute (not for previews): one visitor can use at most this share of the
# stage-wide API Gateway throttle (infra API_THROTTLE, 25 requests/s), so one visitor cannot lock out everyone else.
CLIENT_TOTAL_PER_MINUTE = 300
# The web server's link previews (server-side, many visitors behind one address) send this header with a secret from
# its own configuration; they get their own, larger per-minute bucket. Daily allowances still apply to them.
PREVIEW_HEADER = b"x-foglink-preview"
ASSESS_PATHS = {"/api/trip/assess", "/api/v2/assess", "/api/v2/alternatives"}
# v2 reads that can reach RailRadar (cached and budgeted) count with assessments.
ASSESS_PREFIXES = ("/api/v2/stations/", "/api/v2/search/", "/api/v2/share")
MEDIA_PREFIXES = ("/api/v2/speak/",)  # GET /api/v2/parse/voice/<job> (polling) is a read
TEXT_PATHS = {"/api/ticket/parse", "/api/explain", "/api/v2/chat"}


def route_group(path: str) -> str:
    """The rate-limit group of a request path (previews are decided by header, not path)."""
    if path in ASSESS_PATHS or path.startswith(ASSESS_PREFIXES):
        return "assess"
    if path in MEDIA_UPLOAD_PATHS or path.startswith(MEDIA_PREFIXES):
        return "media"
    if path in TEXT_PATHS:
        return "text"
    if path in ("/api/watch", "/api/v2/watch") or path.startswith(("/api/watch/", "/api/v2/watch/")):
        return "watch"
    return "read"


CSP = b"content-security-policy"
DOCS_PATHS = {"/api/docs", "/api/docs/oauth2-redirect"}  # the docs page loads its script from a CDN
SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (CSP, b"default-src 'none'; frame-ancestors 'none'"),
    (b"strict-transport-security", b"max-age=31536000"),
    (b"cache-control", b"no-store"),
]


log = logging.getLogger("foglink.api")


def client_key(address: str) -> str:
    """The unit a limit applies to: one IPv4 address, or one IPv6 /64 (what a single subscriber usually holds)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6:
        return str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address)
    return str(ip)


class RateLimiter:
    def __init__(self, store: Store, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._store, self._clock = store, clock

    def _salt(self, day: str) -> str:
        salt = self._store.get("rate-salt", day)
        if salt is None:
            salt = secrets.token_hex(16)
            self._store.put("rate-salt", day, salt, ttl_seconds=2 * 24 * 3600)
        return str(salt)

    def client_id(self, address: str) -> str:
        """A salted, daily-rotating hash of the client: never the address itself."""
        day = f"{self._clock():%Y-%m-%d}"
        return hashlib.sha256(f"{self._salt(day)}:{client_key(address)}".encode()).hexdigest()[:20]

    def allow(self, who: str, bucket: str) -> bool:
        """Count this request; False when the client is over its group's limit, or over its total across groups,
        for the current minute."""
        minute = f"{self._clock():%Y%m%d%H%M}"
        count = self._store.incr("rate", f"{bucket}:{who}:{minute}", 1, ttl_seconds=120)
        if bucket == "preview":
            return count <= LIMITS[bucket]
        total = self._store.incr("rate", f"all:{who}:{minute}", 1, ttl_seconds=120)
        return count <= LIMITS[bucket] and total <= CLIENT_TOTAL_PER_MINUTE


async def _reply(send: Send, status: int, body: bytes, extra: list[tuple[bytes, bytes]] | None = None) -> None:
    headers = [(b"content-type", b"application/json"), *SECURITY_HEADERS, *(extra or [])]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class GuardMiddleware:
    """Outermost layer: refuse oversized bodies and clients over their rate, and add security headers."""

    def __init__(
        self, app: ASGIApp, limiter: Callable[[], RateLimiter | None], preview_secret: str | None = None
    ) -> None:
        self._app, self._limiter = app, limiter
        self._preview = hashlib.sha256(preview_secret.encode()).digest() if preview_secret else None

    def _is_preview(self, scope: Scope) -> bool:
        if self._preview is None:
            return False
        given = dict(scope.get("headers") or []).get(PREVIEW_HEADER)
        return given is not None and hmac.compare_digest(hashlib.sha256(given).digest(), self._preview)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path: str = scope.get("path", "")
        limit = (
            MAX_EXPLAIN_BODY_BYTES
            if path == "/api/explain"
            else MAX_MEDIA_BODY_BYTES
            if path in MEDIA_UPLOAD_PATHS
            else MAX_BODY_BYTES
        )
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > limit):
            await _reply(send, 413, b'{"error":"too-large","detail":"request body is too large"}')
            return
        limiter = self._limiter()
        if limiter is not None and scope.get("method") != "OPTIONS":
            who = limiter.client_id(str((scope.get("client") or ("unknown", 0))[0]))
            scope.setdefault("state", {})["client"] = who  # read by the app for per-client allowances
            bucket = "preview" if self._is_preview(scope) else route_group(path)
            if not limiter.allow(who, bucket):
                body = (
                    b'{"error":"rate-limited","detail":"Too many questions at once; try again in a minute."}'
                    if bucket == "text"
                    else b'{"error":"rate-limited","detail":"too many requests; try again in a minute"}'
                )
                await _reply(send, 429, body, [(b"retry-after", b"60")])
                return

        if declared is None and scope.get("method") in ("POST", "PUT", "PATCH"):
            content = await _read_capped(receive, limit)
            if content is None:
                await _reply(send, 413, b'{"error":"too-large","detail":"request body is too large"}')
                return
            receive = _replay(content)

        started = False
        docs = path in DOCS_PATHS

        async def secured_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                names = {name for name, _ in message.get("headers", [])}
                extra = [h for h in SECURITY_HEADERS if h[0] not in names and not (docs and h[0] == CSP)]
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        try:
            await self._app(scope, receive, secured_send)
        except Exception as e:
            log.error("unhandled %s on %s %s", type(e).__name__, scope.get("method"), path)
            if not started:
                await _reply(send, 500, b'{"error":"internal-error","detail":"Something went wrong on our side."}')


async def _read_capped(receive: Receive, limit: int) -> bytes | None:
    """The whole body of a request sent without Content-Length, or None once it passes `limit`."""
    chunks: list[bytes] = []
    size = 0
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return b"".join(chunks)
        chunk = message.get("body", b"")
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
        if not message.get("more_body"):
            return b"".join(chunks)


def _replay(body: bytes) -> Receive:
    sent = False

    async def receive() -> Message:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return receive
