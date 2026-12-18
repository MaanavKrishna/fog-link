from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from foglink.adapters.aviationweather import (
    BOOTSTRAP_HOURS,
    HISTORY_FETCH_HOURS,
    HISTORY_KEEP_HOURS,
    AviationWeather,
    read_history,
    record_history,
)
from foglink.adapters.http import USER_AGENT, make_client
from foglink.store.base import Store
from foglink.store.local import SqliteStore

NOW = datetime(2026, 12, 18, 18, 0, tzinfo=UTC)


def report(icao: str, t: datetime) -> dict[str, Any]:
    return {"icaoId": icao, "obsTime": int(t.timestamp()), "rawOb": f"METAR {icao} {t:%d%H%M}Z 0800 BR"}


class Upstream:
    """Answers like aviationweather.gov: every half hour for each asked airport over the asked hours."""

    def __init__(self, now: datetime) -> None:
        self.now = now
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        ids, hours = request.url.params["ids"].split(","), int(request.url.params["hours"])
        rows = [report(i, self.now - timedelta(minutes=30 * k)) for i in ids for k in range(hours * 2)]
        return httpx.Response(200, json=rows[:400])


def make(now: datetime, store: Store | None = None) -> tuple[AviationWeather, Upstream]:
    upstream = Upstream(now)
    return AviationWeather(make_client(httpx.MockTransport(upstream)), store or SqliteStore(":memory:")), upstream


def test_cold_start_fetches_each_airport_alone_over_seven_days() -> None:
    weather, upstream = make(NOW)
    assert record_history(weather, ["vidp", "VILK"], NOW) == ["VIDP", "VILK"]
    assert [(r.url.params["ids"], r.url.params["hours"]) for r in upstream.seen] == [
        ("VIDP", str(BOOTSTRAP_HOURS)),
        ("VILK", str(BOOTSTRAP_HOURS)),
    ]
    assert all(r.headers["User-Agent"] == USER_AGENT for r in upstream.seen)
    history = read_history(weather._store, "VIDP")
    assert len(history.reports) == BOOTSTRAP_HOURS * 2
    times = [t for t, _ in history.reports]
    assert times == sorted(times)
    assert history.refreshedAt == "2026-12-18T18:00:00+00:00"


def test_refresh_is_hourly_and_later_refreshes_ask_in_small_groups() -> None:
    weather, _ = make(NOW)
    airports = ["VIDP", "VILK", "VIJP", "VIAR", "VEBN", "VEPT", "VICG", "VECC", "VOBL"]
    record_history(weather, airports, NOW)
    assert record_history(weather, airports, NOW) == []  # inside the hour: nothing asked
    later = NOW + timedelta(hours=1)
    weather2, upstream2 = make(later, weather._store)
    record_history(weather2, airports, later, force=True)
    asked = [r.url.params["ids"].split(",") for r in upstream2.seen]
    assert all(r.url.params["hours"] == str(HISTORY_FETCH_HOURS) for r in upstream2.seen)
    assert sorted(i for ids in asked for i in ids) == sorted(airports)
    assert all(len(ids) * HISTORY_FETCH_HOURS * 2 <= 300 for ids in asked)  # far under the 400-row cap
    assert len(read_history(weather._store, "VIDP").reports) == BOOTSTRAP_HOURS * 2 + 2


def test_reports_older_than_the_window_are_dropped() -> None:
    weather, _ = make(NOW - timedelta(hours=HISTORY_KEEP_HOURS))
    record_history(weather, ["VIDP"], NOW - timedelta(hours=HISTORY_KEEP_HOURS))
    weather2, _ = make(NOW, weather._store)
    record_history(weather2, ["VIDP"], NOW, force=True)
    oldest = read_history(weather._store, "VIDP").reports[0][0]
    assert oldest >= NOW.timestamp() - HISTORY_KEEP_HOURS * 3600


def test_a_gap_since_the_last_report_is_refilled_over_seven_days() -> None:
    weather, _ = make(NOW)
    record_history(weather, ["VIDP"], NOW)
    later = NOW + timedelta(hours=48)  # the job did not run for two days
    weather2, upstream2 = make(later, weather._store)
    record_history(weather2, ["VIDP"], later, force=True)
    assert upstream2.seen[0].url.params["hours"] == str(BOOTSTRAP_HOURS)


def test_backfill_marks_reports_and_is_idempotent() -> None:
    """A backfill fetches 168 h per airport; reports up to then count as backfilled, later refreshes as live."""
    from foglink.adapters.aviationweather import history_status

    weather, upstream = make(NOW)
    store = weather._store
    record_history(weather, ["VIDP"], NOW, force=True, backfill=True)
    assert upstream.seen[0].url.params["hours"] == str(BOOTSTRAP_HOURS)
    first = history_status(store, "VIDP")
    assert first["reports"] == BOOTSTRAP_HOURS * 2 and first["backfilled"] == first["reports"] and first["live"] == 0
    record_history(weather, ["VIDP"], NOW, force=True, backfill=True)  # re-run: same reports, nothing doubled
    assert history_status(store, "VIDP")["reports"] == first["reports"]
    later = NOW + timedelta(hours=2)
    weather2, upstream2 = make(later, store)
    record_history(weather2, ["VIDP"], later, force=True)
    assert upstream2.seen[0].url.params["hours"] == str(HISTORY_FETCH_HOURS)  # ordinary refresh, not a backfill
    after = history_status(store, "VIDP")
    assert after["backfilled"] == first["reports"] and after["live"] == 4 and after["liveSince"] is not None
