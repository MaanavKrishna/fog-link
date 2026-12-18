"""RailRadar reads for the v2 engine: schedule with stops, live run, historical delay per stop, trains between two
stations, a station's live board, and station and train search.

Every call counts against the same monthly, daily and per-client budget as the v1 live status (namespace
"railradar"), and is cached hard: live run 10 minutes, delay history 12 hours, station board 15 minutes, schedule
and search 7 days. Never called: lookup/*/ntes, reservation, seat, fare or PNR endpoints.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import httpx

from foglink.adapters.http import Budget, SourceUnavailable, cached, json_object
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
# v2 reads a few endpoints per trip (schedule, live, delay history); all are cached and shared between visitors.
PER_CLIENT_DAILY_V2 = 12
# A night watch is its own client ("nightwatch:<id>"): a recheck every 30 minutes reads at most one live run.
WATCH_CLIENT_PREFIX = "nightwatch:"
PER_WATCH_DAILY = 30
BOARD_HOURS = (2, 4, 6, 8)

__all__ = ["SOURCE", "RailRadarData"]


class RailRadarData:
    def __init__(self, client: httpx.Client, store: Store, api_key: str | None) -> None:
        self._client, self._store, self._key = client, store, api_key or None
        self.budget = Budget(store, "railradar", MONTHLY_LIMIT, DAILY_LIMIT, PER_CLIENT_DAILY_V2)
        self.watch_budget = Budget(store, "railradar", MONTHLY_LIMIT, DAILY_LIMIT, PER_WATCH_DAILY)

    @property
    def configured(self) -> bool:
        return self._key is not None

    def _get(self, path: str, params: dict[str, str], client: str | None) -> Any:
        if not self.configured:
            raise SourceUnavailable("RailRadar has no key configured")
        budget = self.watch_budget if client and client.startswith(WATCH_CLIENT_PREFIX) else self.budget
        budget.spend(1, client)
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

    def between(self, origin: str, destination: str, date: str, client: str | None = None) -> tuple[Any, str]:
        """Trains from `origin` to `destination` on `date`, each with live status at `origin`."""
        _station(origin)
        _station(destination)
        if not DATE_RE.fullmatch(date):
            raise ValueError("date must be YYYY-MM-DD")
        return self._cached(
            "rr-between",
            f"{origin}:{destination}:{date}",
            BETWEEN_LIVE_SECONDS,
            lambda: self._get(f"/trains/between/{origin}/{destination}", {"date": date, "live": "true"}, client),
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
