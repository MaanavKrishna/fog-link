"""Shared HTTP plumbing: one client setup, response caching, monthly budgets, and recorded responses for tests."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from foglink.store.base import Store

USER_AGENT = "foglink-student-project"
TIMEOUT_SECONDS = 12.0


class SourceUnavailable(RuntimeError):
    """An outside source failed or is out of budget. The message is safe to show."""


def make_client(transport: httpx.BaseTransport | None = None, headers: dict[str, str] | None = None) -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT, **(headers or {})},
        timeout=TIMEOUT_SECONDS,
        transport=transport,
        follow_redirects=True,
    )


def cached[T](store: Store, namespace: str, key: str, ttl_seconds: int, fetch: Callable[[], T]) -> tuple[T, str]:
    """Return (value, fetched_at ISO UTC), calling `fetch` only when the cache has no live entry.

    Failures are cached for the same time, so a failing or refusing source is not asked again (and charged again)
    on every request.
    """
    hit = store.get(namespace, key)
    if hit is not None:
        if "error" in hit:
            raise SourceUnavailable(hit["error"])
        return hit["value"], hit["fetchedAt"]
    fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        value = fetch()
    except SourceUnavailable as e:
        store.put(namespace, key, {"error": str(e), "fetchedAt": fetched_at}, ttl_seconds)
        raise
    store.put(namespace, key, {"value": value, "fetchedAt": fetched_at}, ttl_seconds)
    return value, fetched_at


def json_object(response: httpx.Response, source: str) -> dict[str, Any]:
    """The response body as a JSON object, or SourceUnavailable (for example a gateway's HTML error page)."""
    try:
        body = response.json() if response.content else {}
    except ValueError as e:
        raise SourceUnavailable(f"{source} answered {response.status_code} with a body that is not JSON") from e
    if not isinstance(body, dict):
        raise SourceUnavailable(f"{source} answered {response.status_code} with an unexpected body")
    return body


class MonthlyBudget:
    """Counts units spent per calendar month (UTC) and refuses calls that would exceed the limit."""

    def __init__(self, store: Store, name: str, limit: int) -> None:
        self._store, self._name, self.limit = store, name, limit

    def _key(self) -> str:
        return f"{self._name}:{datetime.now(UTC):%Y-%m}"

    def spent(self) -> int:
        return int(self._store.get("budget", self._key()) or 0)

    def spend(self, units: int) -> None:
        if self.spent() + units > self.limit:
            raise SourceUnavailable(f"{self._name} monthly budget of {self.limit} units is used up")
        self._store.incr("budget", self._key(), units, ttl_seconds=40 * 24 * 3600)


class MinInterval:
    """Blocks so calls are at least `seconds` apart (process-wide), for sources with a per-second limit."""

    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._seconds, self._clock = seconds, clock
        self._last = -1e9
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            delay = self._last + self._seconds - self._clock()
            if delay > 0:
                time.sleep(delay)
            self._last = self._clock()


class RecordedTransport(httpx.BaseTransport):
    """Serves recorded responses from a folder, by host and path: `<dir>/<host><path>.json`.

    Lets every adapter run in tests (and offline demos) with true payloads and no network.
    """

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self.requests: list[httpx.Request] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = self._folder / f"{request.url.host}{request.url.path}.json"
        if not path.exists():
            return httpx.Response(404, json={"error": f"no recording at {path.name}"})
        body: Any = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(body, dict) and "__status__" in body:
            return httpx.Response(int(body["__status__"]), json=body.get("body"))
        return httpx.Response(200, json=body)
