"""Shared HTTP plumbing: one client setup, response caching, monthly budgets, and recorded responses for tests."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from foglink.store.base import Store

log = logging.getLogger("foglink.budget")

USER_AGENT = "foglink-student-project"
# Bounded: no retries, a short connect timeout, and a read timeout well inside the API's own limit.
TIMEOUT = httpx.Timeout(8.0, connect=3.0)


class SourceUnavailable(RuntimeError):
    """An outside source failed or is out of budget. The message is safe to show."""


def make_client(transport: httpx.BaseTransport | None = None, headers: dict[str, str] | None = None) -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT, **(headers or {})},
        timeout=TIMEOUT,
        transport=transport,
        follow_redirects=True,
        event_hooks={"request": [_mark_start], "response": [_record_call]},
    )


ERROR_TTL_SECONDS = 300


def _mark_start(request: httpx.Request) -> None:
    request.extensions["foglink_started"] = time.perf_counter()


def _record_call(response: httpx.Response) -> None:
    """Time to the response headers of each outside call, for the slow-request log (no query string: no data)."""
    from foglink import timing

    started = response.request.extensions.get("foglink_started")
    if isinstance(started, float):
        url = response.request.url
        timing.add(f"call {url.host}{url.path[:40]} {response.status_code}", time.perf_counter() - started)


def cached[T](store: Store, namespace: str, key: str, ttl_seconds: int, fetch: Callable[[], T]) -> tuple[T, str]:
    """Return (value, fetched_at ISO UTC), calling `fetch` only when the cache has no live entry.

    Failures are cached too (for at most ERROR_TTL_SECONDS), so a failing or refusing source is not asked again (and
    charged again) on every request.
    """
    hit = store.get(namespace, key)
    if hit is not None:
        if "error" in hit:
            raise SourceUnavailable(hit["error"])
        return hit["value"], hit["fetchedAt"]
    fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        value = fetch()
    except BudgetExhausted:
        raise  # an allowance is not a property of the source: another caller may still have one
    except SourceUnavailable as e:
        # A failure is remembered for at most ERROR_TTL_SECONDS, however long a success would be kept: one timeout
        # on a 7-day schedule read must not hide the schedule for a week.
        store.put(namespace, key, {"error": str(e), "fetchedAt": fetched_at}, min(ttl_seconds, ERROR_TTL_SECONDS))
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


class Budget:
    """Units a capped source may spend per calendar month and per day (UTC). Fails closed.

    The counters are incremented before the call and the call is refused when either total passes its limit, so
    two instances racing can never both slip under the cap; a refused attempt still counts, which only errs on the
    side of spending less.
    """

    def __init__(self, store: Store, name: str, monthly: int, daily: int, per_client_daily: int | None = None) -> None:
        self._store, self._name, self.monthly, self.daily = store, name, monthly, daily
        self.per_client_daily = per_client_daily

    def _keys(self) -> tuple[str, str]:
        now = datetime.now(UTC)
        return f"{self._name}:{now:%Y-%m}", f"{self._name}:{now:%Y-%m-%d}"

    def spent(self) -> int:
        """Units counted this month."""
        return int(self._store.get("budget", self._keys()[0]) or 0)

    def spend(self, units: int, client: str | None = None) -> None:
        """Count `units` for a call about to be sent, or raise BudgetExhausted. With a client id, that client's daily
        share is checked first, so one caller cannot use up the day for everyone.

        Each counter is incremented before the check (so two instances racing cannot both slip under a cap) and a
        refused attempt is taken back off every counter it touched: only calls actually sent are counted, the same
        event on the client, day and month counters, so a client's count can never exceed the day's. Windows: the
        UTC calendar day (resets 00:00 UTC = 05:30 IST) and the UTC calendar month."""
        month_key, day_key = self._keys()
        two_days, forty_days = 2 * 24 * 3600, 40 * 24 * 3600
        added: list[tuple[str, int]] = []

        def refuse(scope: str, limit: int) -> BudgetExhausted:
            for key, ttl in added:
                self._store.incr("budget", key, -units, ttl_seconds=ttl)  # the attempt was not sent: take it back
            log.warning("budget %s blocked a call: %s limit (%s) reached", self._name, scope, limit)
            what = "for this client is used up for today" if scope == "client" else "is used up"
            return BudgetExhausted(f"{self._name} allowance {what}", scope)

        if client is not None and self.per_client_daily is not None:
            client_key = f"{day_key}:{client}"
            mine = self._store.incr("budget", client_key, units, ttl_seconds=two_days)
            added.append((client_key, two_days))
            if mine > self.per_client_daily:
                raise refuse("client", self.per_client_daily)
        day = self._store.incr("budget", day_key, units, ttl_seconds=two_days)
        added.append((day_key, two_days))
        if day > self.daily:
            raise refuse("day", self.daily)
        month = self._store.incr("budget", month_key, units, ttl_seconds=forty_days)
        added.append((month_key, forty_days))
        if month > self.monthly:
            raise refuse("month", self.monthly)

    def usage(self) -> dict[str, Any]:
        """Counts for /api/health: no client ids, only totals and limits."""
        month_key, day_key = self._keys()
        return {
            "day": {"used": int(self._store.get("budget", day_key) or 0), "limit": self.daily},
            "month": {"used": int(self._store.get("budget", month_key) or 0), "limit": self.monthly},
            "perClientDaily": self.per_client_daily,
            "resets": "daily at 00:00 UTC (05:30 IST); monthly on the 1st at 00:00 UTC",
        }

    def remaining(self, client: str | None = None) -> int:
        """Calls this client could still make today (the smallest of its share, the day and the month)."""
        month_key, day_key = self._keys()
        left = [
            self.daily - int(self._store.get("budget", day_key) or 0),
            self.monthly - int(self._store.get("budget", month_key) or 0),
        ]
        if client is not None and self.per_client_daily is not None:
            left.append(self.per_client_daily - int(self._store.get("budget", f"{day_key}:{client}") or 0))
        return max(0, min(left))


class BudgetExhausted(SourceUnavailable):
    """A capped source's daily or monthly allowance is spent; callers fall back to schedule data. `scope` says which
    allowance: "client" (this caller's daily share), "day" or "month"."""

    def __init__(self, message: str, scope: str = "day") -> None:
        super().__init__(message)
        self.scope = scope


def next_reset(scope: str, now: datetime | None = None) -> datetime:
    """When an allowance opens again: the next 00:00 UTC, or the 1st of next month 00:00 UTC."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    if scope == "month":
        year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
        return datetime(year, month, 1, tzinfo=UTC)
    return datetime(now.year, now.month, now.day, tzinfo=UTC) + timedelta(days=1)


def env_int(name: str, default: int) -> int:
    """A positive whole number from the environment (set by infra from CDK context), else the default."""
    raw = os.environ.get(name, "")
    return int(raw) if raw.isdigit() and int(raw) > 0 else default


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
