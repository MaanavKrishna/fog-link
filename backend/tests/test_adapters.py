from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import RECORDED_AT, leg

from foglink.adapters.aerodatabox import AeroDataBox, board_window, normalise_flight_number
from foglink.adapters.aviationweather import AviationWeather
from foglink.adapters.http import USER_AGENT, Budget, RecordedTransport, SourceUnavailable, make_client
from foglink.adapters.railradar import MONTHLY_LIMIT, RailRadar, status_from_live
from foglink.service import Services
from foglink.store.local import SqliteStore

FLIGHT = leg("f", "flight", "6E 826", "DEL", "BLR", "2026-12-18T09:30:00+05:30", "2026-12-18T12:25:00+05:30")
TRAIN = leg("t", "train", "12002", "MTJ", "AGC", "2026-08-16T07:20:00+05:30", "2026-08-16T07:50:00+05:30")


def test_weather_is_fetched_once_per_airport_set_and_cached(store: SqliteStore, transport: RecordedTransport) -> None:
    weather = AviationWeather(make_client(transport), store)
    first = weather.fetch(["VILK", "VIDP"])
    weather.fetch(["VIDP", "VILK"])  # same set, other order
    assert len(transport.requests) == 2  # one METAR call and one TAF call
    assert all(r.headers["User-Agent"] == USER_AGENT for r in transport.requests)
    assert first.observations["VIDP"].startswith("METAR VIDP 171230Z")
    assert first.forecasts["VIDP"].startswith("TAF VIDP 171100Z")


def test_weather_failure_is_a_source_error(store: SqliteStore) -> None:
    down = httpx.MockTransport(lambda r: httpx.Response(503))
    with pytest.raises(SourceUnavailable, match="503"):
        AviationWeather(make_client(down), store).fetch(["VIDP"])


def test_budget_fails_closed_on_month_and_day(store: SqliteStore) -> None:
    budget = Budget(store, "x", 3, 3)
    budget.spend(2)
    with pytest.raises(SourceUnavailable, match="allowance"):
        budget.spend(2)
    assert budget.spent() == 4  # the refused attempt is counted: errs on the side of spending less
    daily = Budget(store, "y", 100, 1)
    daily.spend(1)
    with pytest.raises(SourceUnavailable):
        daily.spend(1)


# ---------- RailRadar ----------


def test_railradar_without_key_makes_no_call(store: SqliteStore, transport: RecordedTransport) -> None:
    status = RailRadar(make_client(transport), store, None).status(TRAIN, RECORDED_AT)
    assert transport.requests == []
    assert (status.freshness, status.state, status.source) == ("schedule", "unknown", None)
    assert status.note == "No live train key configured; showing the timetable only."


def test_railradar_live_maps_spec_example(store: SqliteStore, transport: RecordedTransport) -> None:
    rr = RailRadar(make_client(transport), store, "test-key")
    now = datetime(2026, 8, 16, 1, 0, tzinfo=UTC)
    status = rr.status(TRAIN, now)
    rr.status(TRAIN, now + timedelta(minutes=9))  # cached: never poll one train within 10 minutes
    assert len(transport.requests) == 1
    req = transport.requests[0]
    assert req.headers["X-Api-Key"] == "test-key" and req.url.params["date"] == "2026-08-16"
    assert status.freshness == "live" and status.state == "arrived"  # the train has left AGC, the alighting stop
    assert status.expectedDep == "2026-08-16T07:21:00+05:30"
    assert status.expectedArr == "2026-08-16T07:52:00+05:30"
    assert status.delayMinutes == 2 and status.platformOrGate == "1"
    assert rr.budget.spent() == 1


def test_railradar_budget_is_kept(store: SqliteStore, transport: RecordedTransport) -> None:
    rr = RailRadar(make_client(transport), store, "k")
    store.incr("budget", f"railradar:{datetime.now(UTC):%Y-%m}", MONTHLY_LIMIT)
    status = rr.status(TRAIN, datetime(2026, 8, 16, 1, 0, tzinfo=UTC))
    assert transport.requests == [] and "allowance" in (status.note or "")


def test_railradar_error_envelope(store: SqliteStore) -> None:
    body = {"success": False, "error": {"code": "TRAIN_NOT_RUNNING", "message": "x"}}
    t = httpx.MockTransport(lambda r: httpx.Response(422, json=body))
    status = RailRadar(make_client(t), store, "k").status(TRAIN, datetime(2026, 8, 16, 1, 0, tzinfo=UTC))
    assert status.freshness == "schedule" and "TRAIN_NOT_RUNNING" in (status.note or "")


def test_railradar_cancelled_and_simulated_runs() -> None:
    data = {
        "status": "cancelled",
        "isLive": False,
        "trackingMode": "simulated",
        "route": [],
        "exceptions": [{"type": "CANCELLED", "message": "Cancelled"}],
    }
    status = status_from_live(TRAIN, data, "2026-08-16T01:00:00+00:00")
    assert status.state == "cancelled" and status.freshness == "schedule"
    assert "not on this train's route" in (status.note or "")


def test_railradar_far_future_run_is_not_polled(store: SqliteStore, transport: RecordedTransport) -> None:
    status = RailRadar(make_client(transport), store, "k").status(TRAIN, datetime(2026, 8, 1, tzinfo=UTC))
    assert transport.requests == [] and status.freshness == "schedule"


# ---------- AeroDataBox ----------

NOW = datetime(2026, 12, 18, 2, 0, tzinfo=UTC)


def test_board_window_blocks() -> None:
    assert board_window(datetime(2026, 12, 18, 4, 0, tzinfo=UTC)) == ("2026-12-18T00:00", "2026-12-18T11:59")
    assert board_window(datetime(2026, 12, 18, 7, 0, tzinfo=UTC)) == ("2026-12-18T12:00", "2026-12-18T23:59")
    assert normalise_flight_number("6e-826") == normalise_flight_number("6E 826")


def test_board_lookup_shares_one_call(store: SqliteStore, transport: RecordedTransport) -> None:
    adb = AeroDataBox(make_client(transport), store, "k")
    delayed = adb.status(FLIGHT, "VIDP", NOW)
    cancelled = adb.status(
        leg("g", "flight", "AI 2415", "DEL", "BLR", "2026-12-18T09:30:00+05:30", "2026-12-18T12:15:00+05:30"),
        "VIDP",
        NOW,
    )
    assert len(transport.requests) == 1 and adb.budget.spent() == 2
    assert transport.requests[0].url.params["withLeg"] == "true"
    assert (delayed.state, delayed.delayMinutes, delayed.freshness) == ("delayed", 70, "live")
    assert delayed.expectedDep == "2026-12-18T10:40:00+05:30"
    assert delayed.expectedArr == "2026-12-18T13:35:00+05:30"  # no revised arrival: scheduled plus the delay
    assert delayed.platformOrGate == "1 14"
    assert cancelled.state == "cancelled"


def test_flight_not_on_board(store: SqliteStore, transport: RecordedTransport) -> None:
    other = leg("h", "flight", "QP 1", "DEL", "BLR", "2026-12-18T09:00:00+05:30", "2026-12-18T12:00:00+05:30")
    status = AeroDataBox(make_client(transport), store, "k").status(other, "VIDP", NOW)
    assert status.freshness == "schedule" and "not on the DEL departures board" in (status.note or "")


def test_no_key_or_out_of_window(store: SqliteStore, transport: RecordedTransport) -> None:
    assert AeroDataBox(make_client(transport), store, None).status(FLIGHT, "VIDP", NOW).note == (
        "No live flight key configured; showing the schedule only."
    )
    far = AeroDataBox(make_client(transport), store, "k").status(FLIGHT, "VIDP", NOW - timedelta(days=3))
    assert transport.requests == [] and far.freshness == "schedule"


# ---------- adsb.fi through the service ----------


def test_pulse_polls_at_most_once_a_minute(
    make_services: Callable[..., Services], transport: RecordedTransport
) -> None:
    services = make_services(now=RECORDED_AT)
    first = services.pulse("DEL")
    services.pulse("DEL")
    assert len([r for r in transport.requests if r.url.host == "opendata.adsb.fi"]) == 1
    assert first.freshness == "live" and first.airport == "DEL"
    assert first.source.label.startswith("Aircraft positions: adsb.fi")


def test_failures_are_cached_so_the_quota_is_not_drained(store: SqliteStore) -> None:
    calls: list[httpx.Request] = []

    def refuse(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        return httpx.Response(422, json={"success": False, "error": {"code": "TRAIN_NOT_RUNNING"}})

    rr = RailRadar(make_client(httpx.MockTransport(refuse)), store, "k")
    now = datetime(2026, 8, 16, 1, 0, tzinfo=UTC)
    for _ in range(5):
        assert "TRAIN_NOT_RUNNING" in (rr.status(TRAIN, now).note or "")
    assert len(calls) == 1 and rr.budget.spent() == 1


@pytest.mark.parametrize("body", [b"<html>502 Bad Gateway</html>", b"[1, 2]"])
def test_non_json_bodies_become_source_errors(store: SqliteStore, body: bytes) -> None:
    t = httpx.MockTransport(lambda r: httpx.Response(502, content=body))
    status = RailRadar(make_client(t), store, "k").status(TRAIN, datetime(2026, 8, 16, 1, 0, tzinfo=UTC))
    assert status.freshness == "schedule" and "RailRadar answered 502" in (status.note or "")
    flight = AeroDataBox(make_client(t), store, "k").status(FLIGHT, "VIDP", NOW)
    assert flight.freshness == "schedule" and "AeroDataBox" in (flight.note or "")
