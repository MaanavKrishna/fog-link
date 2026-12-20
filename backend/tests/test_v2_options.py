"""Steadier options: trains from between-stations answers and recorded runs (stand-in rows here, marked), flights
from the real DGCA schedule in data/out."""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from foglink.data import DataSet
from foglink.engine.timeutil import IST
from foglink.v2 import options as O
from foglink.v2.model import (
    FlightLegInput,
    Handover,
    HistoryReliability,
    HistoryStop,
    LegHistory,
    MinutesRange,
    TimeRange,
    TrainAlternative,
    TrainLegInput,
)

sys.path.insert(0, str(Path(__file__).parent))
DATA_OUT = Path(__file__).resolve().parents[2] / "data" / "out"
NAME = lambda c, lg, m=None: c  # noqa: E731


@pytest.fixture(scope="module")
def real() -> DataSet:
    if not (DATA_OUT / "schedule.json").exists():
        pytest.skip("data/out not present")
    return DataSet(DATA_OUT, Path(__file__).parent / "data")


def _alt(number: str, o: str, d: str, dep: str, arr: str) -> TrainAlternative:
    a = TimeRange(arr, arr, arr, "schedule")
    return TrainAlternative(number, o, d, TimeRange(dep, dep, dep, "schedule"), a, None, None, "l3", "schedule", None)


def _hist(on: int, runs: int, cancelled: int, checked: int, mean: int) -> LegHistory:
    from foglink.engine.contract import SourceRef

    src = SourceRef("railradar", "x", "https://example.org", "history")
    return LegHistory(
        "history",
        src,
        None,
        HistoryStop("CDG", "arrival", on, runs, mean, 200, ""),
        HistoryReliability(cancelled, 0, checked, ""),
        [],
    )


# 11905 as the real overlay recorded it: on time 43 of 90 at CDG, mean 25, cancelled 3 of 14.
CURRENT = _hist(43, 90, 3, 14, 25)
LEG = TrainLegInput("l3", "11905", "AGC", "CDG", "2027-01-09", scheduledDep="2027-01-09T19:10:00+05:30")


def _overlay_rows(rows: dict[tuple[str, str], tuple[int, int, int, int]], rel: dict[str, tuple[float, int]]) -> Any:
    """Stand-in overlay answers shaped like the real body (train, station, ontimeCount, samples, ...)."""

    def overlay(pairs: list[tuple[str, str]], dates: list[str]) -> Any:
        delays = {
            p: {
                "train": p[0],
                "station": p[1],
                "arrivalDelayMinutes": v[2],
                "departureDelayMinutes": v[2],
                "samples": v[1],
                "maxDelayMinutes": v[3],
                "ontimeCount": v[0],
            }
            for p, v in rows.items()
            if p in pairs
        }
        reliability = {t: {"train": t, "cancelRate": r, "divertRate": 0, "samples": n} for t, (r, n) in rel.items()}
        return delays, reliability

    return overlay


def test_steadier_rule() -> None:
    assert O.steadier(_hist(70, 90, 1, 14, 10), CURRENT)  # fewer cancellations, on time far more often
    assert not O.steadier(_hist(70, 90, 4, 14, 10), CURRENT)  # more cancellations
    assert not O.steadier(_hist(47, 90, 2, 14, 20), CURRENT)  # only slightly better on time and lateness
    assert O.steadier(_hist(45, 90, 3, 14, 5), CURRENT)  # 20 min less late on average


def test_only_the_same_direct_train_then_a_one_change_route_via_ambala(real: DataSet) -> None:
    calls: list[tuple[str, str]] = []

    def find(o: str, d: str, day: date, after: datetime) -> list[TrainAlternative]:
        calls.append((o, d))
        if (o, d) == ("AGC", "CDG"):  # as the real answer for 9 Jan: 11905 is the only direct train
            return [_alt("11905", o, d, "2027-01-09T19:10:00+05:30", "2027-01-10T03:13:00+05:30")]
        if (o, d) == ("AGC", "UMB"):
            return [_alt("12903", o, d, "2027-01-09T06:00:00+05:30", "2027-01-09T13:00:00+05:30")]
        if (o, d) == ("UMB", "CDG"):
            return [_alt("12011", o, d, "2027-01-09T14:30:00+05:30", "2027-01-09T15:20:00+05:30")]
        return []

    overlay = _overlay_rows(
        {("12903", "UMB"): (80, 90, 8, 120), ("12011", "CDG"): (85, 90, 3, 60)},
        {"12903": (0.0, 14), "12011": (0.0714, 14)},
    )
    opts, note = O.train_options(LEG, CURRENT, "2027-01-10T03:13:00+05:30", None, find, overlay, real, NAME, "en")
    assert note is None and calls == [("AGC", "CDG"), ("AGC", "UMB"), ("UMB", "CDG")]  # at most 3 between reads
    (opt,) = opts
    assert opt.kind == "via-change" and opt.title == "12903, then 12011 via UMB"
    assert [(leg.number, leg.from_, leg.to) for leg in opt.legs] == [("12903", "AGC", "UMB"), ("12011", "UMB", "CDG")]
    assert "Change at UMB: 1 h 30 min." in opt.why
    assert opt.tradeoff == "Arrives 11 h 53 min earlier, on Sat 9 Jan. One extra change."
    assert opt.better == ["cancellations", "punctuality", "arrival"] and opt.worse == ["changes"]
    assert opt.note == "Seats and fares not checked." and opt.label == "history"


def test_no_better_option_note(real: DataSet) -> None:
    def find(o: str, d: str, day: date, after: datetime) -> list[TrainAlternative]:
        return [_alt("11905", o, d, "2027-01-09T19:10:00+05:30", "2027-01-10T03:13:00+05:30")] if d == "CDG" else []

    opts, note = O.train_options(
        LEG, CURRENT, "2027-01-10T03:13:00+05:30", None, find, _overlay_rows({}, {}), real, NAME, "en"
    )
    assert opts == []
    assert note == (
        "No better option found. The trains from AGC toward CDG on 9 Jan are 11905 at 7:10 pm; none has a steadier "
        "record with a change that holds."
    )


def test_a_steadier_direct_train_is_offered(real: DataSet) -> None:
    def find(o: str, d: str, day: date, after: datetime) -> list[TrainAlternative]:
        return [
            _alt("11905", o, d, "2027-01-09T19:10:00+05:30", "2027-01-10T03:13:00+05:30"),
            _alt("14681", o, d, "2027-01-09T21:00:00+05:30", "2027-01-10T05:00:00+05:30"),
        ]

    overlay = _overlay_rows({("14681", "CDG"): (75, 90, 10, 100)}, {"14681": (0.0, 15)})
    opts, _ = O.train_options(LEG, CURRENT, "2027-01-10T03:13:00+05:30", None, find, overlay, real, NAME, "en")
    (opt,) = opts
    assert opt.kind == "other-train" and opt.title == "Train 14681 at 21:00"
    assert opt.why == "On time on 75 of 90 recorded runs; cancelled on 0 of its last 15."
    assert opt.evidence is not None and (opt.evidence.cancelledRuns, opt.evidence.runsChecked) == (0, 15)
    assert opt.tradeoff == "Arrives 1 h 47 min later."


def test_earlier_flight_makes_the_bengaluru_change_safe(real: DataSet) -> None:
    a = FlightLegInput(
        "l1",
        "6E 6815",
        "MAA",
        "BLR",
        "2027-01-09",
        scheduledDep="2027-01-09T08:55:00+05:30",
        scheduledArr="2027-01-09T10:05:00+05:30",
    )
    b = FlightLegInput(
        "l2",
        "6E 941",
        "BLR",
        "AGR",
        "2027-01-09",
        scheduledDep="2027-01-09T11:05:00+05:30",
        scheduledArr="2027-01-09T13:45:00+05:30",
    )
    h = Handover("l1", "l2", "tight", MinutesRange(50, 60, 70), 45, "handover-tight", "")
    opts = O.flight_change_options(a, b, h, b.scheduledDep, a.scheduledArr, None, real, NAME, "en")
    first = opts[0]
    assert first.kind == "earlier-flight" and first.legs[0].from_ == "MAA" and first.legs[0].to == "BLR"
    assert first.legs[0].number.startswith("6E")  # same airline first
    assert first.why.startswith("The change at BLR becomes ") and first.tradeoff.startswith("Leaves ")


def test_later_flight_after_fog_lifts_uses_the_hourly_record(real: DataSet) -> None:
    leg = FlightLegInput(
        "l5",
        "6E 584",
        "ATQ",
        "DEL",
        "2027-01-17",
        scheduledDep="2027-01-17T08:50:00+05:30",
        scheduledArr="2027-01-17T10:05:00+05:30",
    )
    opt = O.fog_flight_option(leg, "DEL", None, real, NAME, "en")
    assert opt is not None and opt.kind == "later-leg" and opt.label == "history"
    assert opt.legs[0].depart is not None and int(opt.legs[0].depart[11:13]) >= O.FOG_LIFT_HOUR
    assert opt.why.startswith("At DEL, fog below 550 m in about ")


def test_hub_is_on_the_way(real: DataSet) -> None:
    assert O.best_hub("AGC", "CDG", real) == "UMB"
    assert O.best_hub("UMB", "ASR", real) is None  # no listed hub lies on that short way


def test_itinerary_trip_one_gets_a_note_when_nothing_is_found(make_services: Callable[..., Any]) -> None:
    import test_v2_itinerary as itin

    a = itin._risk_run(make_services)
    # No recorded between answers in tests, so no train option: the note says so rather than guessing.
    assert a.options is None or all(o.note == "Seats and fares not checked." for o in a.options)
    if not a.options:
        assert a.optionsNote is not None
    assert a.trips is not None and a.trips[0].optionsNote == a.optionsNote
    later = a.trips[1]
    assert later.optionsNote is None  # 12013 is low risk: nothing to improve
    assert isinstance(datetime.now(IST), datetime)


def test_real_answers_for_agra_to_chandigarh_via_ambala(make_services: Callable[..., Any], real: DataSet) -> None:
    """Real between answers (AGC-UMB, UMB-CDG on 9 Jan 2027) and recorded runs: after the flight lands at Agra, no
    route via Ambala is steadier with a change that holds (11077 has only 9 recorded runs of cancellations; 11057
    is usually 118 min late at Ambala, past every later train with a record), so the honest answer is the note."""
    from foglink.api.v2 import rail_for
    from foglink.v2.risks import leg_history
    from foglink.v2.service import alternatives

    services = make_services(now=datetime(2026, 12, 20, 19, 0, tzinfo=IST), train_key="test-key")
    rail = rail_for(services)

    def find(o: str, d: str, on: date, after: datetime) -> list[TrainAlternative]:
        try:
            return alternatives(rail, o, d, on, after, None, "l3", None, False, None).trains
        except Exception:
            return []

    def overlay(pairs: list[tuple[str, str]], dates: list[str]) -> Any:
        got = rail.overlay(pairs, dates, None)
        return got[0], got[1]

    delays, rel, _ = rail.overlay([("11905", "AGC"), ("11905", "CDG")], ["2027-01-09"], None)
    current = leg_history(LEG, delays, rel, O._SRC, lambda c, lg: c, "en")
    ready = datetime(2027, 1, 9, 15, 10, tzinfo=IST)  # the flight's latest landing at Agra plus the change
    opts, note = O.train_options(
        LEG, current, "2027-01-10T03:13:00+05:30", None, find, overlay, real, NAME, "en", ready
    )
    assert opts == [] and note == (
        "No better option found. The trains from AGC toward CDG after 3:10 pm are 18237 at 4:20 pm, 11077 at "
        "5:25 pm, 11905 at 7:10 pm, 11057 at 11:50 pm; none has a steadier record with a change that holds."
    )
    # From the morning, the second train must leave within six hours of the traveller being ready at Ambala, and
    # only the first eight Ambala-Chandigarh trains have records in this recording: still no route, said with facts.
    early, early_note = O.train_options(
        LEG,
        current,
        "2027-01-10T03:13:00+05:30",
        None,
        find,
        overlay,
        real,
        NAME,
        "en",
        datetime(2027, 1, 9, 6, 0, tzinfo=IST),
    )
    assert early == [] and early_note is not None and "after 6 am" in early_note


def test_trip_one_options_respect_the_plan_and_are_counted(make_services: Callable[..., Any]) -> None:
    """Real recorded answers for trip 1: no train leaves Agra before the traveller can be there, the earlier flight
    says how much earlier to leave home, and the move counts the options."""
    import test_v2_itinerary as itin

    from foglink.engine.contract import to_json
    from foglink.v2.assess import assess
    from foglink.v2.model import Journey
    from foglink.v2.parse import parse_text

    real_data = DataSet(DATA_OUT, Path(__file__).parent / "data")
    services = make_services(now=datetime(2026, 12, 20, 19, 0, tzinfo=IST), train_key="test-key")
    object.__setattr__(services, "data", real_data)
    legs = [
        leg
        for leg in parse_text(itin.ITINERARY, itin.TODAY, real_data.stations, real_data.airports).legs
        if getattr(leg, "date", "") == "2027-01-09"
    ]
    from foglink.api.v2 import deps_for

    a = assess(Journey(list(legs), 60, "en"), deps_for(services, None))
    assert a.options
    for o in a.options:
        for leg in o.legs:
            if leg.mode == "train" and leg.from_ == "AGC" and leg.depart:
                assert leg.depart >= "2027-01-09T15:10:00+05:30"  # flight lands 13:45 (latest 13:55) + change
    flight = next(o for o in a.options if o.kind == "earlier-flight")
    assert flight.tradeoff == "Leave home 1 h 45 min earlier."
    assert flight.better == ["change-time"] and flight.worse == ["leave-earlier"]
    # The train leg still says why it has no steadier option, beside the flight option.
    assert a.optionsNotes is not None
    note = next(n for n in a.optionsNotes if n.forLegId == "l3")
    assert note.text.startswith(
        "No better option found. The trains from Agra Cantonment toward Chandigarh Railway "
        "Station after 3:10 pm are 18237 at 4:20 pm"
    )
    assert a.trips is None or a.trips[0].optionsNotes == a.optionsNotes
    j = to_json(a)
    assert j["recommendedMove"]["optionsCount"] == len(a.options)
