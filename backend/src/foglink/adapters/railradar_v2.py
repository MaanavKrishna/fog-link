"""RailRadar reads for the v2 engine: schedule with stops, live run, historical delay per stop, trains between two
stations, a station's live board, and station and train search.

Every call counts against the same monthly, daily and per-client budget as the v1 live status (namespace
"railradar"), and is cached hard: live run 10 minutes, delay history 12 hours, station board 15 minutes, schedule
and search 7 days. Never called: lookup/*/ntes, reservation, seat, fare or PNR endpoints.
"""

from __future__ import annotations

import contextvars
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import httpx

from foglink.adapters.http import (
    ERROR_TTL_SECONDS,
    Budget,
    BudgetExhausted,
    SourceUnavailable,
    cached,
    env_int,
    json_object,
)
from foglink.adapters.railradar import BASE_URL, DAILY_LIMIT, MONTHLY_LIMIT, SOURCE
from foglink.store.base import Store

TRAIN_RE = re.compile(r"^\d{5}$")
STATION_RE = re.compile(r"^[A-Z]{1,6}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
QUERY_MAX = 60

LIVE_SECONDS = 10 * 60
DELAY_SECONDS = 12 * 3600
BOARD_SECONDS = 15 * 60
STATIC_SECONDS = 7 * 24 * 3600
BETWEEN_LIVE_SECONDS = 10 * 60
OVERLAY_SECONDS = 12 * 3600  # recorded delays and cancellations per train and station change slowly
OVERLAY_MAX_PAIRS = 40
# v2 reads a few endpoints per trip (schedule, live, delay history); all are cached and shared between visitors.
PER_CLIENT_DAILY_V2 = env_int("FOGLINK_RAILRADAR_PER_CLIENT", 20)
# A night watch is its own client ("nightwatch:<id>"): a recheck every 30 minutes reads at most one live run.
WATCH_CLIENT_PREFIX = "nightwatch:"
PER_WATCH_DAILY = env_int("FOGLINK_RAILRADAR_PER_WATCH", 30)
BOARD_HOURS = (2, 4, 6, 8)

__all__ = ["SOURCE", "RailRadarData"]


class RailRadarData:
    def __init__(self, client: httpx.Client, store: Store, api_key: str | None) -> None:
        self._client, self._store, self._key = client, store, api_key or None
        self.budget = Budget(store, "railradar", MONTHLY_LIMIT, DAILY_LIMIT, PER_CLIENT_DAILY_V2)
        self.watch_budget = Budget(store, "railradar", MONTHLY_LIMIT, DAILY_LIMIT, PER_WATCH_DAILY)

    def remaining(self, client: str | None) -> int:
        budget = self.watch_budget if client and client.startswith(WATCH_CLIENT_PREFIX) else self.budget
        return budget.remaining(client)

    def cached_value(self, namespace: str, key: str) -> Any:
        """A cached answer's value (never a call, never budget), or None."""
        hit = self._store.get(namespace, key)
        return hit.get("value") if isinstance(hit, dict) else None

    def is_cached(self, namespace: str, key: str) -> bool:
        return self._store.get(namespace, key) is not None

    @property
    def configured(self) -> bool:
        return self._key is not None

    def _get(self, path: str, params: dict[str, str], client: str | None) -> Any:
        if not self.configured:
            raise SourceUnavailable("RailRadar has no key configured")
        budget = self.watch_budget if client and client.startswith(WATCH_CLIENT_PREFIX) else self.budget
        budget.spend(1, client)
        return self._http(path, params)

    def _http(self, path: str, params: dict[str, str]) -> Any:
        """One HTTP read, no budget or cache (safe to run in a thread: httpx.Client is thread-safe)."""
        try:
            response = self._client.get(f"{BASE_URL}{path}", params=params, headers={"X-Api-Key": self._key or ""})
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise SourceUnavailable(f"RailRadar unreachable: {type(e).__name__}") from e
        body = json_object(response, "RailRadar")
        if response.status_code != 200 or not body.get("success"):
            error = body.get("error")
            code = error.get("code", response.status_code) if isinstance(error, dict) else response.status_code
            raise SourceUnavailable(f"RailRadar answered {code} for {path}")
        return body.get("data")

    def _cached(self, namespace: str, key: str, ttl: int, fetch: Callable[[], Any]) -> tuple[Any, str]:
        return cached(self._store, namespace, key, ttl, fetch)

    def prefetch(self, reads: list[tuple[str, str, int, str, dict[str, str]]], client: str | None = None) -> None:
        """Fill the cache for independent reads at once: (namespace, key, ttl, path, params). Cache lookups, budget
        counting and cache writes stay on this thread; only the HTTP calls run side by side. A later `schedule()` or
        `delay_history()` then answers from the cache."""
        if not self.configured:
            return
        budget = self.watch_budget if client and client.startswith(WATCH_CLIENT_PREFIX) else self.budget
        todo = []
        for namespace, key, ttl, path, params in reads:
            if self._store.get(namespace, key) is not None:
                continue
            try:
                budget.spend(1, client)
            except BudgetExhausted:
                continue  # the read itself will report the allowance
            todo.append((namespace, key, ttl, path, params))
        if not todo:
            return
        with ThreadPoolExecutor(max_workers=len(todo)) as pool:
            # Each thread runs in a copy of this request's context, so its call is timed with the request.
            futures = [
                pool.submit(contextvars.copy_context().run, self._http, path, params) for _, _, _, path, params in todo
            ]
        fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
        for (namespace, key, ttl, _, _), future in zip(todo, futures, strict=True):
            try:
                value = future.result()
            except SourceUnavailable as e:
                self._store.put(namespace, key, {"error": str(e), "fetchedAt": fetched_at}, min(ttl, ERROR_TTL_SECONDS))
            else:
                self._store.put(namespace, key, {"value": value, "fetchedAt": fetched_at}, ttl)

    def overlay(
        self, pairs: list[tuple[str, str]], dates: list[str], client: str | None = None, fetch: bool = True
    ) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[str, dict[str, Any]], str | None]:
        """Recorded delays per (train, station) and cancellation and diversion rates per train, for every pair at once:
        POST /journeys/overlay. Cached 12 h per train+station and per train; only the missing pairs are asked for, in
        ONE call counted as one unit. A failure (no key, allowance used, source down) returns what is cached.
        Returns (delays by pair, reliability by train, fetchedAt of the newest answer used)."""
        pairs = list(dict.fromkeys((t, st) for t, st in pairs if TRAIN_RE.fullmatch(t) and STATION_RE.fullmatch(st)))
        pairs = pairs[:OVERLAY_MAX_PAIRS]
        trains = list(dict.fromkeys(t for t, _ in pairs))
        missing = [p for p in pairs if self._store.get("rr-ovl-d", f"{p[0]}:{p[1]}") is None]
        missing_trains = [t for t in trains if self._store.get("rr-ovl-r", t) is None]
        if (missing or missing_trains) and self.configured and fetch:
            ask = missing or [p for p in pairs if p[0] in missing_trains]
            ask_trains = list(dict.fromkeys([*(t for t, _ in ask), *missing_trains]))
            body: dict[str, Any] = {
                "pairs": [{"train": t, "station": st} for t, st in ask],
                "trains": ask_trains,
                "dates": [d for d in dates if DATE_RE.fullmatch(d)][:7],
            }
            budget = self.watch_budget if client and client.startswith(WATCH_CLIENT_PREFIX) else self.budget
            try:
                budget.spend(1, client)
                data = self._post("/journeys/overlay", body)
            except (BudgetExhausted, SourceUnavailable):
                data = None
            if isinstance(data, dict):
                fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
                got: dict[tuple[str, str], dict[str, Any]] = {}
                for item in data.get("delays") or []:
                    if isinstance(item, dict):
                        key = (
                            _field(item, "train", "trainNumber", "train_number"),
                            _field(item, "station", "stationCode", "station_code", "code"),
                        )
                        got[key] = item
                for t, st in ask:
                    # An answer with no row for a pair is cached too ({}), so it is not asked for again for 12 h.
                    self._store.put(
                        "rr-ovl-d",
                        f"{t}:{st}",
                        {"value": got.get((t, st), {}), "fetchedAt": fetched_at},
                        OVERLAY_SECONDS,
                    )
                rel: dict[str, dict[str, Any]] = {}
                for item in data.get("reliability") or []:
                    if isinstance(item, dict):
                        rel[_field(item, "train", "trainNumber", "train_number")] = item
                for t in ask_trains:
                    self._store.put("rr-ovl-r", t, {"value": rel.get(t, {}), "fetchedAt": fetched_at}, OVERLAY_SECONDS)
        delays: dict[tuple[str, str], dict[str, Any]] = {}
        reliability: dict[str, dict[str, Any]] = {}
        newest: str | None = None
        for t, st in pairs:
            hit = self._store.get("rr-ovl-d", f"{t}:{st}")
            if isinstance(hit, dict) and isinstance(hit.get("value"), dict) and hit["value"]:
                delays[(t, st)] = hit["value"]
                newest = max(newest or "", str(hit.get("fetchedAt") or "")) or None
        for t in trains:
            hit = self._store.get("rr-ovl-r", t)
            if isinstance(hit, dict) and isinstance(hit.get("value"), dict) and hit["value"]:
                reliability[t] = hit["value"]
        return delays, reliability, newest

    def _post(self, path: str, body: dict[str, Any]) -> Any:
        try:
            response = self._client.post(f"{BASE_URL}{path}", json=body, headers={"X-Api-Key": self._key or ""})
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise SourceUnavailable(f"RailRadar unreachable: {type(e).__name__}") from e
        answer = json_object(response, "RailRadar")
        if response.status_code != 200 or not answer.get("success"):
            raise SourceUnavailable(f"RailRadar answered {response.status_code} for {path}")
        return answer.get("data")

    @staticmethod
    def schedule_read(number: str) -> tuple[str, str, int, str, dict[str, str]]:
        _train(number)
        return ("rr-schedule", number, STATIC_SECONDS, f"/trains/{number}", {"haltsOnly": "true"})

    @staticmethod
    def delay_read(number: str) -> tuple[str, str, int, str, dict[str, str]]:
        _train(number)
        return ("rr-delay", number, DELAY_SECONDS, f"/trains/{number}/delay", {})

    # ---------- trains ----------

    def schedule(self, number: str, client: str | None = None) -> tuple[dict[str, Any], str]:
        """Timetable with halting stops (`train`, `route[]` with station code, name, lat, lng, times, day)."""
        _train(number)
        return self._cached(
            "rr-schedule",
            number,
            STATIC_SECONDS,
            lambda: self._get(f"/trains/{number}", {"haltsOnly": "true"}, client),
        )

    def live(self, number: str, start_date: str, client: str | None = None) -> tuple[dict[str, Any], str]:
        """The run that left its source on `start_date` (YYYY-MM-DD, IST)."""
        _train(number)
        if not DATE_RE.fullmatch(start_date):
            raise ValueError("start_date must be YYYY-MM-DD")
        return self._cached(
            "rr-live",
            f"{number}:{start_date}",
            LIVE_SECONDS,
            lambda: self._get(f"/trains/{number}/live", {"date": start_date}, client),
        )

    def delay_history(self, number: str, client: str | None = None) -> tuple[dict[str, Any], str]:
        """Average arrival and departure delay per halting stop (RailRadar caches it 12 h too)."""
        _train(number)
        return self._cached("rr-delay", number, DELAY_SECONDS, lambda: self._get(f"/trains/{number}/delay", {}, client))

    def between(
        self, origin: str, destination: str, date: str, client: str | None = None, live: bool = True
    ) -> tuple[Any, str]:
        """Trains from `origin` to `destination` on `date`, each with live status at `origin` when `live` (a date
        beyond tomorrow has no live run yet: ask without it and judge running days from the timetable)."""
        _station(origin)
        _station(destination)
        if not DATE_RE.fullmatch(date):
            raise ValueError("date must be YYYY-MM-DD")
        flag = "true" if live else "false"
        return self._cached(
            "rr-between" if live else "rr-between-tt",
            f"{origin}:{destination}:{date}",
            BETWEEN_LIVE_SECONDS if live else STATIC_SECONDS,
            lambda: self._get(f"/trains/between/{origin}/{destination}", {"date": date, "live": flag}, client),
        )

    # ---------- stations ----------

    def station_board(self, code: str, hours: int = 4, client: str | None = None) -> tuple[dict[str, Any], str]:
        """Arrivals and departures from 2 h ago to `hours` ahead. One call serves every visitor for 15 minutes."""
        _station(code)
        if hours not in BOARD_HOURS:
            raise ValueError("hours must be 2, 4, 6 or 8")
        return self._cached(
            "rr-board",
            f"{code}:{hours}",
            BOARD_SECONDS,
            lambda: self._get(f"/stations/{code}/live", {"hours": str(hours)}, client),
        )

    def search_stations(self, query: str, lang: str = "en", client: str | None = None) -> tuple[Any, str]:
        q = _query(query)
        lang = "hi" if lang == "hi" else "en"
        return self._cached(
            "rr-search-stations",
            f"{lang}:{q.casefold()}",
            STATIC_SECONDS,
            lambda: self._get("/lookup/search/stations", {"q": q, "lang": lang, "limit": "10"}, client),
        )

    def search_trains(self, query: str, client: str | None = None) -> tuple[Any, str]:
        q = _query(query)
        return self._cached(
            "rr-search-trains",
            q.casefold(),
            STATIC_SECONDS,
            lambda: self._get("/lookup/search/trains", {"q": q, "limit": "10"}, client),
        )


def _field(item: dict[str, Any], *names: str) -> str:
    """The first of `names` present in an overlay row, as an upper-case string ("" when none)."""
    for name in names:
        value = item.get(name)
        if isinstance(value, str | int) and str(value):
            return str(value).strip().upper()
    return ""


def _train(number: str) -> None:
    if not TRAIN_RE.fullmatch(number):
        raise ValueError("a train number is 5 digits")


def _station(code: str) -> None:
    if not STATION_RE.fullmatch(code):
        raise ValueError("a station code is 1 to 6 capital letters")


def _query(query: str) -> str:
    q = " ".join(query.split())[:QUERY_MAX]
    if len(q) < 2:
        raise ValueError("search needs at least 2 characters")
    return q
