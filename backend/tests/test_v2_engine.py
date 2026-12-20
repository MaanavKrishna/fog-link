"""v2 engine on real recorded RailRadar data (Lucknow Mail 12230, 19 Dec 2026 00:14 IST, 47 min late near Hapur)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from foglink.adapters.http import RecordedTransport
from foglink.api.app import create_app
from foglink.api.v2 import deps_for
from foglink.engine.contract import to_json
from foglink.engine.timeutil import IST, parse_iso, to_ist_iso
from foglink.service import Services
from foglink.v2 import estimate as est
from foglink.v2.assess import assess
from foglink.v2.model import (
    AppointmentLegInput,
    GroundLegInput,
    Handover,
    Journey,
    MinutesRange,
    TimeRange,
    TrainLegInput,
)
from foglink.v2.moves import Facts, choose

NOW = datetime(2026, 12, 19, 0, 15, tzinfo=IST)
REC = Path(__file__).parent / "recorded" / "api.railradar.in" / "v1" / "trains" / "12230"


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((REC.parent / name).read_text())["data"]
    return data


@pytest.fixture
def services(make_services: Callable[..., Services]) -> Services:
    return make_services(now=NOW, train_key="test-key")


def journey(*legs: Any, home: int = 30, lang: str = "en") -> Journey:
    return Journey(list(legs), home, lang)  # type: ignore[arg-type]


MB_LKO = TrainLegInput("l1", "12230", "MB", "LKO", "2026-12-19")


# ---------- estimator ----------


def _parts() -> tuple[list[est.Halt], est.LiveRun, dict[str, tuple[int, int]]]:
    schedule = _load("12230.json")
    start = est.start_date_for(schedule, "MB", date(2026, 12, 19))
    assert start == date(2026, 12, 18)  # the night train left New Delhi the evening before
    return (
        est.halts_from_schedule(schedule, start),
        est.live_run(_load("12230/live.json")),
        est.delay_history(_load("12230/delay.json")),
    )


def test_live_delay_plus_usual_further_loss() -> None:
    halts, run, hist = _parts()
    assert run.live and run.delay_now == 47 and run.current_code == "HPU"
    lko = next(h for h in halts if h.code == "LKO")
    e = est.estimate_stop(lko, "arr", run, hist, fog_widen=0)
    assert e is not None
    # scheduled 06:40 + 47 live + (26 usual at LKO - 22 usual leaving HPU = 4) = 07:31
    assert e.likely == datetime(2026, 12, 19, 7, 31, tzinfo=IST)
    assert e.further_loss == 4 and e.live_delay == 47 and e.label == "estimate"
    assert e.latest - e.likely == timedelta(minutes=est.SPREAD_BASE_MINUTES + round(0.5 * 4))
    assert e.earliest <= e.likely <= e.latest


def test_fog_widens_only_the_latest_time() -> None:
    halts, run, hist = _parts()
    lko = next(h for h in halts if h.code == "LKO")
    calm = est.estimate_stop(lko, "arr", run, hist, 0)
    foggy = est.estimate_stop(lko, "arr", run, hist, est.fog_widen_minutes(6, "observed"))
    assert calm and foggy
    assert foggy.likely == calm.likely and foggy.earliest == calm.earliest
    assert foggy.latest - calm.latest == timedelta(minutes=90)
    assert est.fog_widen_minutes(20, "observed") == est.FOG_WIDEN_CAP_MINUTES
    assert est.fog_widen_minutes(2, None) == 0
    assert (
        est.fog_widen_minutes(2, "usual") < est.fog_widen_minutes(2, "forecast") < est.fog_widen_minutes(2, "observed")
    )


def test_observed_stop_is_a_fact() -> None:
    halts, run, hist = _parts()
    gzb = next(h for h in halts if h.code == "GZB")
    e = est.estimate_stop(gzb, "arr", run, hist, 30)
    assert e is not None and e.exact and e.earliest == e.likely == e.latest and e.label == "live"


def test_without_live_data_history_is_used() -> None:
    halts, _, hist = _parts()
    mb = next(h for h in halts if h.code == "MB")
    e = est.estimate_stop(mb, "dep", None, hist, 0)
    assert e is not None and e.label == "history" and e.history_delay == 27
    assert e.earliest == mb.dep  # never before the scheduled departure
    assert e.likely == mb.dep + timedelta(minutes=27)


# ---------- assessment ----------


def test_assessment_on_recorded_run(services: Services) -> None:
    a = assess(journey(MB_LKO), deps_for(services, None))
    leg = a.legs[0]
    assert leg.state == "delayed" and leg.name == "Lucknow Mail"
    assert leg.depart and leg.arrive
    assert leg.arrive.likely == "2026-12-19T07:31:00+05:30"
    kinds = [i.kind for i in leg.inputs]
    assert kinds[:3] == ["schedule", "live-delay", "usual-further-loss"]
    assert a.leaveHome is not None
    # Never advise arriving after the earliest plausible departure: leave <= earliest - margin - travel.
    latest_leave = parse_iso(a.leaveHome.range.latest)
    assert latest_leave == parse_iso(leg.depart.earliest) - timedelta(minutes=est.PLATFORM_MARGIN_MINUTES + 30)
    assert a.recommendedMove.kind == "wait-at-home"
    # 00:15 is before the leave window (00:25 to 01:12): stay home until it opens, leave by its end.
    assert a.recommendedMove.until == a.leaveHome.range.earliest
    assert a.recommendedMove.deadline == a.leaveHome.range.latest
    assert a.waitAvoided is not None and a.waitAvoided.minutes > 0
    assert a.receiver is not None and a.receiver.place == "LKO"
    # The verdict headline comes first, then arrival and the leave time.
    assert a.spoken.en.startswith(a.verdict.headline) if a.verdict else False
    assert "Leave home by" in a.spoken.en and "घर से" in a.spoken.hi
    assert {s.code for s in a.routeFog} >= {"MB", "LKO"}
    # The recorded airport reports are from 17 Dec, too old on 19 Dec: no stop shows a live reading, and says so.
    assert all(s.airport is None and "no-fog-reading-near" in s.caveats for s in a.routeFog)
    assert any(s.historyAirport is not None for s in a.routeFog)
    assert {c.id for c in a.constants} >= {"platform-margin", "fog-observed"}
    assert any(s.id == "railradar" for s in a.sources)


def test_appointment_handover(services: Services) -> None:
    j = journey(MB_LKO, GroundLegInput("g", 40), AppointmentLegInput("a", "Office", "2026-12-19T09:30:00+05:30"))
    a = assess(j, deps_for(services, None))
    (h,) = a.handovers
    assert h.verdict == "safe" and h.bufferMinutes is not None and h.bufferMinutes.min >= 0
    early = journey(MB_LKO, GroundLegInput("g", 40), AppointmentLegInput("a", "Office", "2026-12-19T08:00:00+05:30"))
    (h2,) = assess(early, deps_for(services, None)).handovers
    assert h2.verdict == "miss" and h2.reasonCode == "appointment-at-risk"


def test_calls_are_cached(services: Services, transport: RecordedTransport) -> None:
    deps = deps_for(services, None)
    assess(journey(MB_LKO), deps)
    rr = [r for r in transport.requests if r.url.host == "api.railradar.in"]
    assert sorted(r.url.path for r in rr) == [
        "/v1/journeys/overlay",
        "/v1/trains/12230",
        "/v1/trains/12230/delay",
        "/v1/trains/12230/live",
        "/v1/trains/between/MB/LKO",  # steadier options for its medium long-delay risk (no recording: none found)
    ]
    assess(journey(MB_LKO), deps)
    assert len([r for r in transport.requests if r.url.host == "api.railradar.in"]) == 5


def test_no_key_falls_back_without_calls(make_services: Callable[..., Services], transport: RecordedTransport) -> None:
    s = make_services(now=NOW)
    a = assess(journey(MB_LKO), deps_for(s, None))
    assert not [r for r in transport.requests if r.url.host == "api.railradar.in"]
    assert a.legs[0].state == "unknown"


# ---------- moves ----------


def _h(verdict: str) -> Handover:
    return Handover("a", "b", verdict, MinutesRange(0, 0, 0), 30, "handover-safe", "")  # type: ignore[arg-type]


def _tr(earliest: str, likely: str, latest: str) -> TimeRange:
    return TimeRange(earliest, likely, latest, "estimate")


def test_moves_table() -> None:
    base: dict[str, Any] = dict(lang="en", now=NOW, first_train_id="l1", first_train_number="12230")
    # Nothing wrong: leave as planned.
    m, others = choose(Facts(**base, first_train_delay_at_board=5))
    assert m.kind == "leave-as-planned" and others == []
    # Running late: wait at home until the leave time.
    later = NOW + timedelta(hours=1)
    m, _ = choose(Facts(**base, first_train_delay_at_board=50, leave_home_latest=later))
    assert m.kind == "wait-at-home" and m.until is not None
    # Cancelled train: refund first.
    m, _ = choose(Facts(**base, cancelled_train=("l1", "12230")))
    assert m.kind == "cancel-and-refund" and m.reasonCode == "cancelled"
    # 3+ hours late and a handover would be missed: refund before departure is the headline, with its deadline.
    dep = NOW + timedelta(hours=4)
    f = Facts(
        **base,
        first_train_delay_at_board=200,
        first_train_earliest_departure=dep,
        leave_home_latest=dep - timedelta(minutes=50),
        handovers=[_h("miss")],
    )
    m, others = choose(f)
    assert m.kind == "cancel-and-refund" and m.reasonCode == "refund-open-until-departure"
    assert m.deadline == "2026-12-19T04:15:00+05:30"
    # Same delay but the trip still works: wait at home first, refund listed after.
    f.handovers = [_h("safe")]
    m, others = choose(f)
    assert m.kind == "wait-at-home" and others[-1].kind == "cancel-and-refund"
    # Refund window closed once the train has left.
    f.first_train_departed = True
    m, _ = choose(f)
    assert m.kind != "cancel-and-refund"
    # Flight in trouble.
    m, _ = choose(Facts(**base, flight_trouble=("f1", "6E 2135")))
    assert m.kind == "rebook-or-refund-flight"
    # Ranks are 1..n.
    m, others = choose(
        Facts(
            **base,
            first_train_delay_at_board=50,
            leave_home_latest=later,
            final_arrival=_tr(*(NOW.isoformat(),) * 3),
            final_arrival_late_minutes=60,
        )
    )
    assert [m.rank, *[o.rank for o in others]] == [1, 2]


# ---------- API ----------


def _app(services: Services) -> TestClient:
    return TestClient(create_app(lambda: services))


def test_api_assess_board_search_share(services: Services) -> None:
    client = _app(services)
    body = {"journey": to_json(journey(MB_LKO))}
    r = client.post("/api/v2/assess", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["recommendedMove"]["kind"] == "wait-at-home"
    assert out["legs"][0]["arrive"]["label"] == "estimate"
    assert "name" not in json.dumps(out["journey"]).lower().replace("fromname", "").replace("toname", "")

    bad = {"journey": {**body["journey"], "passengerName": "x"}}
    assert client.post("/api/v2/assess", json=bad).status_code == 400
    wrong = {"journey": {**body["journey"], "legs": [{**body["journey"]["legs"][0], "number": "1234"}]}}
    assert client.post("/api/v2/assess", json=wrong).status_code == 400

    b = client.get("/api/v2/stations/LKO/board?hours=8")
    assert b.status_code == 200, b.text
    board = b.json()
    assert board["station"]["code"] == "LKO" and board["trains"] and board["label"] == "live"
    assert board["worstDelayMinutes"] == max(
        t["delayMinutes"] for t in board["trains"] if t["delayMinutes"] is not None and t["state"] != "cancelled"
    )
    assert client.get("/api/v2/stations/LKO/board?hours=5").status_code == 400

    hits = client.get("/api/v2/search/stations?q=lucknow&lang=hi").json()
    assert {"LKO", "LJN"} <= {h["code"] for h in hits[:3]}  # from our stations.json, never RailRadar
    assert all(h["name"].isascii() for h in hits)  # English name always; nameHi alongside when known
    # The train was read during the assessment above, so search knows it without a call.
    trains = client.get("/api/v2/search/trains?q=12230").json()
    assert trains[0]["number"] == "12230" and trains[0]["name"] == "Lucknow Mail" and trains[0]["from"] == "NDLS"

    code = client.post("/api/v2/share", json=body).json()["code"]
    view = client.get(f"/api/v2/share/{code}?travel=45&lang=hi")
    assert view.status_code == 200, view.text
    v = view.json()
    assert v["arrival"]["likely"] == "2026-12-19T07:31:00+05:30"
    assert v["leaveAt"]["likely"] == "2026-12-19T06:46:00+05:30"
    assert "LKO" in v["text"]
    assert client.get("/api/v2/share/zzzzzzzz").status_code == 404
    assert client.get("/api/v2/share/BAD").status_code == 404


def test_api_alternatives(services: Services) -> None:
    client = _app(services)
    r = client.get("/api/v2/alternatives?from=NDLS&to=LKO&date=2026-12-19&after=2026-12-19T00:00:00%2B05:30")
    assert r.status_code == 200, r.text
    alts = r.json()
    # The recorded NDLS-LKO answer (19 Dec, 00:14) lists only trains that had not run yet or were not running that
    # day, so the result may be empty; whatever is listed must be labelled and after the given time.
    assert isinstance(alts["trains"], list) and alts["sources"][0]["id"] == "railradar"
    for t in alts["trains"]:
        assert t["label"] in ("live", "schedule")
        assert t["depart"]["likely"] >= "2026-12-19T00:00"


def test_train_then_flight(services: Services) -> None:
    from foglink.v2.model import FlightLegInput

    flight = FlightLegInput(
        "f1",
        "IX 2173",
        "LKO",
        "DEL",
        "2026-12-19",
        scheduledDep="2026-12-19T06:00:00+05:30",
        scheduledArr="2026-12-19T07:20:00+05:30",
    )
    a = assess(journey(MB_LKO, GroundLegInput("g", 40), flight), deps_for(services, None))
    f = a.legs[1]
    assert f.kind == "flight" and f.scheduledDep == "2026-12-19T06:00:00+05:30"
    assert f.depart is not None and f.depart.label == "schedule"  # no live board at Lucknow: schedule, labelled
    (h,) = a.handovers
    assert h.verdict == "miss" and h.neededMinutes == est.AIRPORT_MARGIN_MINUTES
    assert a.weakestLink is not None and a.weakestLink.handover is not None


def test_flight_first_uses_airport_margin(services: Services) -> None:
    from foglink.v2.model import FlightLegInput

    flight = FlightLegInput("f1", "AI 2409", "DEL", "BLR", "2026-12-20")  # from the DGCA schedule
    a = assess(journey(flight, home=45), deps_for(services, None))
    assert a.leaveHome is not None and a.leaveHome.platformMarginMinutes == est.AIRPORT_MARGIN_MINUTES
    assert a.leaveHome.range.latest == "2026-12-20T03:45:00+05:30"  # 06:00 - 90 - 45
    assert a.recommendedMove.kind == "leave-as-planned"


def test_board_hindi_station_name_from_stations_file(services: Services) -> None:
    from foglink.engine.contract import Station

    lko = Station("LKO", "Lucknow Charbagh", 26.83, 80.92, "LKO", nameHi="लखनऊ चारबाग")
    object.__setattr__(services.data, "stations", {"LKO": lko})
    board = _app(services).get("/api/v2/stations/LKO/board?hours=8&lang=hi").json()
    assert board["station"]["nameHi"] == "लखनऊ चारबाग"


@pytest.mark.parametrize(
    ("clock", "kind", "word"),
    [
        (datetime(2026, 12, 19, 0, 15, tzinfo=IST), "wait-at-home", "Stay at home until 00:25"),
        (datetime(2026, 12, 19, 0, 50, tzinfo=IST), "leave-by", "Leave by 01:12"),
        (datetime(2026, 12, 19, 1, 30, tzinfo=IST), "leave-now", "Leave now"),
    ],
)
def test_one_instruction_before_inside_after_the_leave_window(
    make_services: Callable[..., Services], clock: datetime, kind: str, word: str
) -> None:
    """The move agrees with the leave window: never "stay home until" once the window is open."""
    s = make_services(now=clock, train_key="test-key")
    a = assess(journey(MB_LKO), deps_for(s, None))
    assert a.leaveHome is not None
    assert (a.leaveHome.range.earliest[11:16], a.leaveHome.range.latest[11:16]) == ("00:25", "01:12")
    assert a.recommendedMove.kind == kind and word in a.recommendedMove.text
    assert all(m.kind != "wait-at-home" for m in [a.recommendedMove, *a.otherMoves]) or clock.minute == 15
    hi = assess(journey(MB_LKO, lang="hi"), deps_for(s, None))
    assert hi.recommendedMove.kind == kind and "01:12" in hi.recommendedMove.text


# ---------- review fixes: answers that must come from the right inputs ----------


def test_usual_delay_never_says_running_late_or_refund(services: Services) -> None:
    """No live run (the trip is days ahead) and a usual delay of 200 min at the boarding stop: no "running late",
    no 3-hour refund. Both rest on a live delay only."""
    hist = _load("12230/delay.json")
    hist = {
        **hist,
        "route": [
            {**r, "delayDeparture": 200, "departureDelayMinutes": 200} if r["stationCode"] == "MB" else r
            for r in hist["route"]
        ],
    }
    services.store.put("rr-delay", "12230", {"value": hist, "fetchedAt": "2026-12-19T00:00:00+00:00"}, 3600)
    later = TrainLegInput("l1", "12230", "MB", "LKO", "2026-12-25")
    a = assess(journey(later), deps_for(services, None))
    dep = a.legs[0].depart
    assert dep is not None and dep.label == "history"
    assert (parse_iso(dep.likely) - parse_iso(a.legs[0].scheduledDep or "")).total_seconds() / 60 == 200
    kinds = [m.kind for m in [a.recommendedMove, *a.otherMoves]]
    assert "cancel-and-refund" not in kinds and "wait-at-home" not in kinds
    assert all("running late" not in m.text for m in [a.recommendedMove, *a.otherMoves])


def test_flight_leave_home_keeps_the_scheduled_departure(services: Services) -> None:
    from foglink.engine.contract import LegStatus
    from foglink.v2.model import FlightLegInput

    deps = deps_for(services, None)
    sched = "2026-12-20T06:00:00+05:30"
    deps.flight_status = lambda leg, now, lang: LegStatus(  # shown 3 hours late on the airline board
        leg.id, "live", "delayed", 180, "2026-12-20T09:00:00+05:30", "2026-12-20T11:45:00+05:30", None
    )
    flight = FlightLegInput(
        "f1", "AI 2409", "DEL", "BLR", "2026-12-20", scheduledDep=sched, scheduledArr="2026-12-20T08:45:00+05:30"
    )
    a = assess(journey(flight, home=45), deps)
    assert a.legs[0].depart is not None and a.legs[0].depart.earliest == sched
    assert a.legs[0].depart.likely == "2026-12-20T09:00:00+05:30"
    assert a.leaveHome is not None and a.leaveHome.range.latest == "2026-12-20T03:45:00+05:30"  # 06:00 - 90 - 45


def test_leading_ground_leg_counts_towards_leaving_home(services: Services) -> None:
    plain = assess(journey(MB_LKO, home=30), deps_for(services, None))
    taxi = assess(journey(GroundLegInput("g0", 60), MB_LKO, home=30), deps_for(services, None))
    assert plain.leaveHome is not None and taxi.leaveHome is not None
    assert taxi.leaveHome.homeToFirstMinutes == 90
    assert parse_iso(plain.leaveHome.range.latest) - parse_iso(taxi.leaveHome.range.latest) == timedelta(minutes=60)


# ---------- test gaps from the review ----------


def test_tight_handover_through_assess(services: Services) -> None:
    probe = assess(journey(MB_LKO), deps_for(services, None))
    arrive = probe.legs[0].arrive
    assert arrive is not None
    # Appointment 5 min after likely arrival plus 40 min of ground: fine if the train is on its likely time,
    # missed if it comes at the latest.
    by = to_ist_iso(parse_iso(arrive.likely) + timedelta(minutes=45))
    a = assess(
        journey(MB_LKO, GroundLegInput("g", 40), AppointmentLegInput("a", "Office", by)), deps_for(services, None)
    )
    (h,) = a.handovers
    assert h.verdict == "tight" and h.bufferMinutes is not None and h.bufferMinutes.min < 0 <= h.bufferMinutes.likely


def test_refund_move_through_assess(services: Services) -> None:
    """A live delay over 3 hours at the boarding station and a handover that would be missed: refund before the
    train leaves is the headline, with its deadline."""
    live = _load("12230/live.json")
    live = {**live, "delayMinutes": 200, "currentLocation": {**live["currentLocation"], "delayMinutes": 200}}
    services.store.put("rr-live", "12230:2026-12-18", {"value": live, "fetchedAt": "2026-12-19T00:14:00+05:30"}, 3600)
    j = journey(
        MB_LKO, GroundLegInput("g", 40), AppointmentLegInput("a", "Exam", "2026-12-19T09:00:00+05:30", what="exam")
    )
    a = assess(j, deps_for(services, None))
    assert a.handovers[0].verdict == "miss"
    m = a.recommendedMove
    assert m.kind == "cancel-and-refund" and m.reasonCode == "refund-open-until-departure"
    assert m.deadline is not None and m.deadline == a.legs[0].depart.earliest  # type: ignore[union-attr]
    assert m.ruleId == "train-late-3h"


def test_budget_exhausted_falls_back_without_calls(services: Services, transport: RecordedTransport) -> None:
    from datetime import UTC

    services.store.put("budget", f"railradar:{datetime.now(UTC):%Y-%m-%d}", 10_000)  # the day's allowance is gone
    a = assess(journey(MB_LKO), deps_for(services, None))
    assert not [r for r in transport.requests if r.url.host == "api.railradar.in"]
    assert a.legs[0].state == "unknown" and a.recommendedMove.kind  # answers, labelled, without live data


# ---------- live-test findings ----------


def test_speech_uses_names_and_12_hour_times(services: Services) -> None:
    a = assess(
        journey(MB_LKO, GroundLegInput("g", 40), AppointmentLegInput("a", "Office", "2026-12-19T09:30:00+05:30")),
        deps_for(services, None),
    )
    en, hi = a.spoken.en, a.spoken.hi
    assert "Lucknow Charbagh" in en and " LKO" not in en
    assert re.search(r"\b\d{1,2}:\d{2} am\b", en) and not re.search(r"\b\d{1,2}:\d{2}\b(?! [ap]m)", en)
    assert "Lucknow Charbagh" in hi and re.search(r"(रात|सुबह) \d{1,2}:\d{2}", hi)
    # Into an appointment the weakest link is "reaching <place> by <time>", not "the change from ... to ...".
    assert a.weakestLink is not None and a.weakestLink.text == "Weakest link: reaching Office by 09:30."


def test_speech_time_words() -> None:
    from foglink.v2.assess import speech_times

    assert speech_times("Leave by 01:12, reach 07:31 or 13:00.", "en") == "Leave by 1:12 am, reach 7:31 am or 1 pm."
    assert speech_times("01:12 07:31 13:05 18:00 21:40", "hi") == "रात 1:12 सुबह 7:31 दोपहर 1:05 शाम 6 बजे रात 9:40"


def test_missing_temperature_says_why(services: Services) -> None:
    a = assess(journey(MB_LKO), deps_for(services, None))
    # The recorded airport reports are from 17 Dec; on 19 Dec they are too old to give a temperature.
    assert a.temperature is None
    assert a.temperatureNote is not None and a.temperatureNote.reasonCode == "no-fog-reading-near"
    assert "3 hours" in a.temperatureNote.text and "120 km" in a.temperatureNote.text
    hi = assess(journey(MB_LKO, lang="hi"), deps_for(services, None))
    assert hi.temperatureNote is not None and "तापमान" in hi.temperatureNote.text


def test_old_station_code_in_a_request(services: Services) -> None:
    from foglink.v2 import service as v2

    body = {
        "journey": {
            "legs": [
                {"kind": "train", "id": "l1", "number": "12302", "from": "ald", "to": "NDLS", "date": "2026-12-20"}
            ],
            "homeToFirstMinutes": 30,
            "lang": "en",
        }
    }
    j = v2.journey_from_body(body, date(2026, 12, 19))
    assert j.legs[0].from_ == "PRYJ"  # type: ignore[union-attr]


# ---------- a train we cannot time is never "leave as planned" ----------


def _cant(a: Any) -> str:
    assert a.recommendedMove.kind == "cannot-assess", a.recommendedMove
    assert a.otherMoves == [] and a.leaveHome is None and a.waitAvoided is None
    assert a.legs[0].problem is not None and a.legs[0].depart is None
    assert a.recommendedMove.text in a.spoken.en or a.recommendedMove.text.split(".")[0] in a.spoken.en
    assert "Leave as planned" not in a.spoken.en
    assert "estimates, not guarantees" not in a.spoken.en and "गारंटी नहीं" not in a.spoken.hi
    assert "Best move" not in a.spoken.en and "सबसे अच्छा कदम" not in a.spoken.hi
    return str(a.recommendedMove.reasonCode)


def test_cannot_assess_when_the_allowance_is_spent(services: Services) -> None:
    from datetime import UTC

    services.store.put("budget", f"railradar:{datetime.now(UTC):%Y-%m-%d}", 10_000)
    a = assess(journey(MB_LKO), deps_for(services, "visitor"))
    assert _cant(a) == "train-data-limit"
    problem = a.legs[0].problem
    assert problem is not None and problem.resetsAt is not None and problem.resetsAt.endswith("05:30:00+05:30")
    assert "05:30" in a.recommendedMove.text
    hi = assess(journey(MB_LKO, lang="hi"), deps_for(services, "visitor"))
    assert hi.recommendedMove.kind == "cannot-assess" and "ट्रेन" in hi.recommendedMove.text


def test_cached_schedule_still_answers_when_the_allowance_is_spent(services: Services) -> None:
    from datetime import UTC

    for ns, key, name in (("rr-schedule", "12230", "12230.json"), ("rr-delay", "12230", "12230/delay.json")):
        services.store.put(ns, key, {"value": _load(name), "fetchedAt": "2026-12-19T00:00:00+00:00"}, 3600)
    services.store.put("budget", f"railradar:{datetime.now(UTC):%Y-%m-%d}", 10_000)
    a = assess(journey(MB_LKO), deps_for(services, "visitor"))
    assert a.recommendedMove.kind != "cannot-assess" and a.leaveHome is not None
    first = a.legs[0].inputs[0]
    assert first.reasonCode == "train-data-limit" and "allowance for today is used up" in first.text
    assert "05:30" in first.text and "could not be read" not in first.text


def test_cannot_assess_unknown_train(services: Services) -> None:
    a = assess(journey(TrainLegInput("l1", "99999", "MB", "LKO", "2026-12-19")), deps_for(services, None))
    assert _cant(a) == "train-not-found"


def test_cannot_assess_wrong_direction_offers_the_real_route(services: Services) -> None:
    a = assess(journey(TrainLegInput("l1", "12230", "LKO", "MB", "2026-12-19")), deps_for(services, None))
    assert _cant(a) == "train-does-not-run-this-way"
    route = a.legs[0].problem.trainRoute  # type: ignore[union-attr]
    assert route is not None and (route.from_, route.to) == ("NDLS", "LKO")
    assert "New Delhi" in a.recommendedMove.text and "Lucknow Charbagh" in a.recommendedMove.text


def test_cannot_assess_station_not_on_route(services: Services) -> None:
    a = assess(journey(TrainLegInput("l1", "12230", "MB", "CNB", "2026-12-19")), deps_for(services, None))
    assert _cant(a) == "station-not-on-route"


def test_cannot_assess_train_not_running_that_day(services: Services) -> None:
    schedule = _load("12230.json")
    schedule = {**schedule, "train": {**schedule["train"], "runDays": ["mon"]}}
    services.store.put("rr-schedule", "12230", {"value": schedule, "fetchedAt": "2026-12-19T00:00:00+00:00"}, 3600)
    a = assess(journey(MB_LKO), deps_for(services, None))  # boards 19 Dec: the run left New Delhi on Fri 18 Dec
    assert _cant(a) == "train-does-not-run-that-day" and "mon" in a.recommendedMove.text


def test_cannot_assess_when_the_source_is_down(services: Services) -> None:
    services.store.put(
        "rr-schedule", "12230", {"error": "RailRadar answered 503 for /trains/12230", "fetchedAt": "x"}, 60
    )
    a = assess(journey(MB_LKO), deps_for(services, None))
    assert _cant(a) == "source-down"


def test_health_shows_allowances(services: Services) -> None:
    body = _app(services).get("/api/health").json()
    rr = body["allowances"]["railradar"]
    assert rr["day"]["limit"] > 0 and rr["month"]["limit"] > 0 and "00:00 UTC" in rr["resets"]
    assert "visitor" not in json.dumps(body)


def test_budget_block_logs_one_warning(services: Services, caplog: pytest.LogCaptureFixture) -> None:
    import logging
    from datetime import UTC

    services.store.put("budget", f"railradar:{datetime.now(UTC):%Y-%m-%d}", 10_000)
    with caplog.at_level(logging.WARNING, "foglink.budget"):
        assess(journey(MB_LKO), deps_for(services, "visitor"))
    assert any("blocked a call" in r.getMessage() for r in caplog.records)


def test_run_not_started_is_not_a_failure(services: Services) -> None:
    """A run days ahead has no live data yet: "not-started", from the timetable and usual running, never "could not
    be read"."""
    later = TrainLegInput("l1", "12230", "MB", "LKO", "2026-12-25")
    a = assess(journey(later), deps_for(services, None))
    leg = a.legs[0]
    assert leg.state == "not-started" and leg.depart is not None and a.recommendedMove.kind != "cannot-assess"
    assert leg.inputs[0].reasonCode == "not-started-yet" and "has not started its run yet" in leg.inputs[0].text
    assert all(i.reasonCode not in ("no-live-data", "timetable-not-live", "source-down") for i in leg.inputs)
    assert all("could not be read" not in i.text for i in leg.inputs)
    hi = assess(journey(later, lang="hi"), deps_for(services, None))
    assert "नहीं निकली" in hi.legs[0].inputs[0].text


def test_hindi_appointment_wording(services: Services) -> None:
    j = journey(
        MB_LKO, GroundLegInput("g", 40), AppointmentLegInput("a", "Office", "2026-12-19T09:30:00+05:30"), lang="hi"
    )
    a = assess(j, deps_for(services, None))
    assert a.weakestLink is not None and a.weakestLink.text == "सबसे कमज़ोर कड़ी: 09:30 तक Office पहुँचना।"


# ---------- the allowance counts only calls actually sent ----------


def _counts(services: Services, client: str) -> tuple[int, int]:
    from datetime import UTC

    day = f"railradar:{datetime.now(UTC):%Y-%m-%d}"
    return int(services.store.get("budget", f"{day}:{client}") or 0), int(services.store.get("budget", day) or 0)


def test_cached_assessments_cost_nothing(services: Services) -> None:
    assess(journey(MB_LKO), deps_for(services, "judge"))
    after_first = _counts(services, "judge")
    assert after_first == (5, 5)  # schedule, delay history, live, recorded-runs overlay, trains between (options)
    for _ in range(10):
        assess(journey(MB_LKO), deps_for(services, "judge"))  # all from the cache
    assert _counts(services, "judge") == after_first


def test_refused_attempts_do_not_count_and_client_never_exceeds_day(services: Services, tmp_path: Any) -> None:
    import random

    from foglink.adapters.http import Budget, BudgetExhausted
    from foglink.store.local import SqliteStore

    store = SqliteStore(tmp_path / "b.db")
    budget = Budget(store, "railradar", 450, 12, 5)
    rng = random.Random(3)
    sent = {"a": 0, "b": 0, "c": 0}
    for _ in range(200):
        who = rng.choice(list(sent))
        try:
            budget.spend(1, who)
            sent[who] += 1
        except BudgetExhausted:
            pass
    from datetime import UTC

    day = f"railradar:{datetime.now(UTC):%Y-%m-%d}"
    counts = {w: int(store.get("budget", f"{day}:{w}") or 0) for w in sent}
    assert counts == sent  # each client's counter equals the calls it was allowed to send
    total = int(store.get("budget", day) or 0)
    assert total == sum(sent.values()) <= 12 and all(c <= total for c in counts.values())
    assert int(store.get("budget", f"railradar:{datetime.now(UTC):%Y-%m}") or 0) == total


def test_train_into_a_city_then_its_airport_allows_a_transfer(services: Services) -> None:
    """Lucknow station and Lucknow airport share the code LKO but are different places: a transfer is allowed."""
    from foglink.v2.model import FlightLegInput

    flight = FlightLegInput(
        "f1",
        "IX 2173",
        "LKO",
        "DEL",
        "2026-12-19",
        scheduledDep="2026-12-19T13:00:00+05:30",
        scheduledArr="2026-12-19T14:20:00+05:30",
    )
    a = assess(journey(MB_LKO, flight), deps_for(services, None))
    (h,) = a.handovers
    assert h.transferMinutes == 45
    assert "Lucknow airport (LKO) are different places: 45 min allowed to get across" in h.text
    with_ground = assess(journey(MB_LKO, GroundLegInput("g", 30), flight), deps_for(services, None))
    assert with_ground.handovers[0].transferMinutes is None  # the traveller's own ground minutes replace it


def test_handover_absorb_against_recorded_runs(services: Services) -> None:
    from foglink.v2.model import FlightLegInput

    flight = FlightLegInput(
        "f1",
        "IX 2173",
        "LKO",
        "DEL",
        "2026-12-19",
        scheduledDep="2026-12-19T13:00:00+05:30",
        scheduledArr="2026-12-19T14:20:00+05:30",
    )
    a = assess(journey(MB_LKO, flight), deps_for(services, None))
    (h,) = a.handovers
    assert h.absorbMinutes is not None and h.absorbText is not None
    if h.absorbMinutes >= 204:
        assert "never that late in 72 recorded runs (worst 204 min)" in h.absorbText
    else:
        assert "It was on time on 43 of 72 recorded runs; worst 204 min." in h.absorbText
    e = a.legs[0]
    assert e.history is not None and e.history.reliability is not None
    assert e.history.reliability.text == "Cancelled on 1 of its last 14 recorded runs. Diverted on 1."
    assert any(c.id == "risk-cancel-high" for c in a.constants)
