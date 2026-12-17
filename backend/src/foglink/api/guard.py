"""Protection around the API: body size limit, per-client rate limits, security headers.

Rate limits are counted in the shared store, so they hold across Lambda instances. The client is identified by
a salted hash of its address (rotated daily); no address is stored.
"""

from __future__ import annotations

import hashlib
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
# Requests per client per minute. "spend" endpoints can reach a paid or capped outside source.
LIMITS = {"spend": 20, "read": 120}
SPEND_PATHS = {"/api/trip/assess", "/api/ticket/parse", "/api/explain", "/api/pulse", "/api/plan", "/api/fog"}
SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
    (b"strict-transport-security", b"max-age=31536000"),
    (b"cache-control", b"no-store"),
]


class RateLimiter:
    def __init__(self, store: Store, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._store, self._clock = store, clock

    def _salt(self, day: str) -> str:
        salt = self._store.get("rate-salt", day)
        if salt is None:
            salt = secrets.token_hex(16)
            self._store.put("rate-salt", day, salt, ttl_seconds=2 * 24 * 3600)
        return str(salt)

    def allow(self, client: str, bucket: str) -> bool:
        """Count this request; False when the client is over its limit for the current minute."""
        now = self._clock()
        who = hashlib.sha256(f"{self._salt(f'{now:%Y-%m-%d}')}:{client}".encode()).hexdigest()[:20]
        count = self._store.incr("rate", f"{bucket}:{who}:{now:%Y%m%d%H%M}", 1, ttl_seconds=120)
        return count <= LIMITS[bucket]


async def _reply(send: Send, status: int, body: bytes, extra: list[tuple[bytes, bytes]] | None = None) -> None:
    headers = [(b"content-type", b"application/json"), *SECURITY_HEADERS, *(extra or [])]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class GuardMiddleware:
    """Outermost layer: refuse oversized bodies and clients over their rate, and add security headers."""

    def __init__(self, app: ASGIApp, limiter: Callable[[], RateLimiter | None]) -> None:
        self._app, self._limiter = app, limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path: str = scope.get("path", "")
        limit = MAX_EXPLAIN_BODY_BYTES if path == "/api/explain" else MAX_BODY_BYTES
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > limit):
            await _reply(send, 413, b'{"error":"too-large","detail":"request body is too large"}')
            return
        limiter = self._limiter()
        if limiter is not None and scope.get("method") != "OPTIONS":
            client = (scope.get("client") or ("unknown", 0))[0]
            bucket = "spend" if path in SPEND_PATHS else "read"
            if not limiter.allow(str(client), bucket):
                body = b'{"error":"rate-limited","detail":"too many requests; try again in a minute"}'
                await _reply(send, 429, body, [(b"retry-after", b"60")])
                return

        if declared is None and scope.get("method") in ("POST", "PUT", "PATCH"):
            content = await _read_capped(receive, limit)
            if content is None:
                await _reply(send, 413, b'{"error":"too-large","detail":"request body is too large"}')
                return
            receive = _replay(content)

        async def secured_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                names = {name for name, _ in message.get("headers", [])}
                extra = [h for h in SECURITY_HEADERS if h[0] not in names]
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        await self._app(scope, receive, secured_send)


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
