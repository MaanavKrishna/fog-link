# ruff: noqa: RUF001, E501  (the itinerary is kept exactly as pasted, en dashes and long lines included)
"""A multi-day itinerary as people paste it: a title with a date range, section headers that carry the date and an
"A → B (Flight)" summary, then numbered legs with time ranges. Station and airport records are copied from data/out."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import pytest

from foglink.api.v2 import deps_for
from foglink.engine.contract import Airport, SourceRef, Station
from foglink.engine.timeutil import IST
from foglink.service import Services
from foglink.v2.assess import assess
from foglink.v2.model import (
    AppointmentLegInput,
    FlightLegInput,
    GroundLegInput,
    Journey,
    ParseResult,
    TrainLegInput,
)
from foglink.v2.parse import parse_text
from foglink.v2.trips import split_trips

TODAY = date(2026, 12, 20)
_SRC = SourceRef("test", "test airport table", "https://example.org", "sample")
STATIONS = {
    s.code: s
    for s in (
        Station("AGC", "Agra Cantonment", 27.15895, 77.99005, "AGR"),
        Station("AF", "Agra Fort", 27.183, 78.01871, "AGR"),
        Station("AGA", "Agra City", 27.19413, 78.01552, "AGR"),
        Station("CDG", "Chandigarh Railway Station", 30.70216, 76.82145, "IXC"),
        Station("UMB", "Ambala Cantonment Junction", 30.33824, 76.8287, "IXC"),
        Station("ASR", "Amritsar Junction", 31.63321, 74.86714, "ATQ"),
    )
}
AIRPORTS = {
    a.iata: a
    for a in (
        Airport("MAA", "VOMM", "Chennai International Airport", "Chennai", 12.99001, 80.1693, False, "", _SRC),
        Airport(
            "BLR", "VOBL", "Kempegowda International Airport Bengaluru", "Bengaluru", 13.1979, 77.7063, True, "", _SRC
        ),
        Airport("AGR", "VIAG", "Agra Airport / Agra Air Force Station", "Agra", 27.15798, 77.96103, False, "", _SRC),
        Airport(
            "ATQ", "VIAR", "Sri Guru Ram Das Ji International Airport", "Amritsar", 31.7096, 74.7973, True, "", _SRC
        ),
        Airport("DEL", "VIDP", "Indira Gandhi International Airport", "Delhi", 28.55563, 77.09519, True, "", _SRC),
        Airport(
            "IXC", "VICG", "Shaheed Bhagat Singh International Airport", "Chandigarh", 30.6735, 76.7885, False, "", _SRC
        ),
    )
}

ITINERARY = """NORTH INDIA TRAVEL SCHEDULE (JAN 9 – JAN 17, 2027)

Sat, Jan 9 | Chennai → Agra (Flight)
• 08:55 AM – 10:05 AM: IndiGo 6E 6815 (Chennai MAA → Bengaluru BLR)
• 11:05 AM – 01:45 PM: IndiGo 6E 941 (Bengaluru BLR → Agra AGR)

Sat, Jan 9 – Sun, Jan 10 | Agra → Chandigarh (Train)
• 07:10 PM (Jan 9) – 03:13 AM (Jan 10): Train 11905 Agra Cantt–Hoshiarpur Express (Agra Cantt AGC → Chandigarh CDG) (departs CDG at 03:30 AM)

Fri, Jan 15 | Ambala → Amritsar (Train)
• 06:53 PM – 11:05 PM: Train 12013 Amritsar Shatabdi Express (Ambala Cantt UMB → Amritsar ASR)

Sun, Jan 17 | Amritsar → Chennai (Flight)
• 08:50 AM – 10:05 AM: IndiGo 6E 584 (Amritsar ATQ → New Delhi DEL)
• 01:00 PM – 03:50 PM: IndiGo 6E 6115 (New Delhi DEL → Chennai MAA)
"""

EXPECTED = [
    ("flight", "6E 6815", "MAA", "BLR", "2027-01-09", "2027-01-09T08:55:00+05:30", "2027-01-09T10:05:00+05:30"),
    ("flight", "6E 941", "BLR", "AGR", "2027-01-09", "2027-01-09T11:05:00+05:30", "2027-01-09T13:45:00+05:30"),
    ("train", "11905", "AGC", "CDG", "2027-01-09", "2027-01-09T19:10:00+05:30", "2027-01-10T03:13:00+05:30"),
    ("train", "12013", "UMB", "ASR", "2027-01-15", "2027-01-15T18:53:00+05:30", "2027-01-15T23:05:00+05:30"),
    ("flight", "6E 584", "ATQ", "DEL", "2027-01-17", "2027-01-17T08:50:00+05:30", "2027-01-17T10:05:00+05:30"),
    ("flight", "6E 6115", "DEL", "MAA", "2027-01-17", "2027-01-17T13:00:00+05:30", "2027-01-17T15:50:00+05:30"),
]


def parse(text: str) -> ParseResult:
    return parse_text(text, TODAY, STATIONS, AIRPORTS)


def rows(result: ParseResult) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    for leg in result.legs:
        assert isinstance(leg, FlightLegInput | TrainLegInput)
        mode = "flight" if isinstance(leg, FlightLegInput) else "train"
        out.append((mode, leg.number, leg.from_, leg.to, leg.date, leg.scheduledDep or "", leg.scheduledArr or ""))
    return out


def test_itinerary_reads_six_legs_with_section_dates_and_time_ranges() -> None:
    result = parse(ITINERARY)
    assert rows(result) == EXPECTED
    assert result.missing == []
    assert result.notes == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("→", "->"),
        ("→", " to "),
        ("• ", "- "),
        ("• ", "* "),
        (" – ", " - "),
        (" – ", " — "),
    ],
)
def test_itinerary_variants_read_the_same(old: str, new: str) -> None:
    assert rows(parse(ITINERARY.replace(old, new))) == EXPECTED


def test_itinerary_day_first_dates() -> None:
    text = (
        ITINERARY.replace("Jan 9", "9 Jan")
        .replace("Jan 10", "10 Jan")
        .replace("Jan 15", "15 Jan")
        .replace("Jan 17", "17 Jan")
        .replace("JAN 9", "9 JAN")
        .replace("JAN 17", "17 JAN")
    )
    assert rows(parse(text)) == EXPECTED


def test_header_without_numbered_legs_is_still_a_leg() -> None:
    """Only a summary followed by numbered legs is dropped; on its own it stays a leg that still needs a number."""
    result = parse("Sat, Jan 9 | Chennai → Agra (Flight)")
    assert len(result.legs) == 1
    assert result.missing and result.missing[0].fields == ["number"]


def test_section_date_ends_at_the_next_header() -> None:
    text = "Fri, Jan 15\n6E 584 ATQ → DEL 08:50\nSun, Jan 17\n6E 6115 DEL → MAA 13:00"
    assert [getattr(leg, "date", None) for leg in parse(text).legs] == ["2027-01-15", "2027-01-17"]


def test_date_line_after_a_leg_still_belongs_to_it() -> None:
    """Existing behaviour kept: a bare date line under a leg dates that leg."""
    result = parse("6E 584 ATQ → DEL 08:50\nDate: 15 Jan 2027")
    assert [getattr(leg, "date", None) for leg in result.legs] == ["2027-01-15"]


# ---------------------------------------------------------------- trips


def test_itinerary_splits_into_three_trips() -> None:
    """Flight into Agra then the train from Agra Cantt 5 h 25 min later is one trip; days apart are separate trips."""
    legs = parse(ITINERARY).legs
    numbers = [[getattr(leg, "number", "") for leg in trip] for trip in split_trips(legs)]
    assert numbers == [["6E 6815", "6E 941", "11905"], ["12013"], ["6E 584", "6E 6115"]]


def test_trip_gap_boundary() -> None:
    a = FlightLegInput(
        "a",
        "6E 1",
        "DEL",
        "LKO",
        "2027-01-09",
        "flight",
        None,
        None,
        None,
        None,
        "2027-01-09T06:00:00+05:30",
        "2027-01-09T07:00:00+05:30",
    )
    under = FlightLegInput("b", "6E 2", "LKO", "BOM", "2027-01-09", scheduledDep="2027-01-09T18:59:00+05:30")
    at = FlightLegInput("c", "6E 3", "LKO", "BOM", "2027-01-09", scheduledDep="2027-01-09T19:00:00+05:30")
    assert len(split_trips([a, under])) == 1
    assert len(split_trips([a, at])) == 2


def test_dates_only_split_two_days_apart() -> None:
    one = TrainLegInput("a", "12230", "NDLS", "LKO", "2027-01-09")
    next_day = TrainLegInput("b", "15007", "LKO", "BSB", "2027-01-10")
    later = TrainLegInput("c", "12560", "BSB", "NDLS", "2027-01-12")
    assert [[leg.id for leg in trip] for trip in split_trips([one, next_day, later])] == [["a", "b"], ["c"]]


def test_ground_leg_goes_with_the_next_trip_and_appointment_with_its_own() -> None:
    a = FlightLegInput(
        "a",
        "6E 1",
        "DEL",
        "LKO",
        "2027-01-09",
        scheduledDep="2027-01-09T06:00:00+05:30",
        scheduledArr="2027-01-09T07:00:00+05:30",
    )
    appt = AppointmentLegInput("x", "Office", "2027-01-09T10:00:00+05:30")
    ground = GroundLegInput("g", 40)
    b = FlightLegInput("b", "6E 2", "LKO", "DEL", "2027-01-12", scheduledDep="2027-01-12T06:00:00+05:30")
    assert [[leg.id for leg in trip] for trip in split_trips([a, appt, ground, b])] == [["a", "x"], ["g", "b"]]


def test_assess_answers_the_next_trip_and_lists_later_ones(make_services: Callable[..., Services]) -> None:
    services = make_services(now=datetime(2027, 1, 8, 20, 0, tzinfo=IST))
    flights = [leg for leg in parse(ITINERARY).legs if isinstance(leg, FlightLegInput)]
    a = assess(Journey(list(flights), 60, "en"), deps_for(services, None))
    assert [e.legId for e in a.legs] == [flights[0].id, flights[1].id]  # only the 9 Jan trip is assessed
    assert [leg.id for leg in a.journey.legs] == [leg.id for leg in flights]  # the whole journey comes back
    assert a.trips is not None
    assert [(t.index, t.state, t.legIds) for t in a.trips] == [
        (1, "now", [flights[0].id, flights[1].id]),
        (2, "later", [flights[2].id, flights[3].id]),
    ]
    later = a.trips[1]
    assert later.text == "Trip 2 of 2, 17 Jan: we will check this nearer the day"
    assert later.start == "2027-01-17T08:50:00+05:30"
    assert later.watchFrom == "2027-01-10T08:50:00+05:30"  # a night watch starts at most 7 days ahead
    assert a.leaveHome is not None and a.leaveHome.range.latest.startswith("2027-01-09")
    # No flight key in tests: both flights are timed from the schedule and labelled so.
    assert all(e.depart is not None and e.depart.label == "schedule" for e in a.legs)


def test_assess_moves_on_once_a_trip_is_over(make_services: Callable[..., Services]) -> None:
    services = make_services(now=datetime(2027, 1, 12, 9, 0, tzinfo=IST))
    flights = [leg for leg in parse(ITINERARY).legs if isinstance(leg, FlightLegInput)]
    a = assess(Journey(list(flights), 60, "hi"), deps_for(services, None))
    assert a.trips is not None and [t.state for t in a.trips] == ["done", "now"]
    assert [e.legId for e in a.legs] == [flights[2].id, flights[3].id]


def test_single_trip_has_no_trips_list(make_services: Callable[..., Services]) -> None:
    services = make_services(now=datetime(2027, 1, 8, 20, 0, tzinfo=IST))
    flights = [leg for leg in parse(ITINERARY).legs if isinstance(leg, FlightLegInput)][:2]
    assert assess(Journey(list(flights), 60, "en"), deps_for(services, None)).trips is None


def test_route_line_under_a_header_keeps_the_header_date() -> None:
    result = parse("Sat, Jan 9 | Chennai → Agra (Flight)\nDEL to LKO\nFlight 6E 2135 08:00")
    assert [(getattr(leg, "number", ""), getattr(leg, "date", "")) for leg in result.legs] == [
        ("6E 2135", "2027-01-09")
    ]


def test_date_range_header_without_places_dates_the_legs_below() -> None:
    result = parse("Sat, Jan 9 – Sun, Jan 10\nTrain 11905 AGC → CDG 07:10 PM – 03:13 AM")
    assert [getattr(leg, "date", "") for leg in result.legs] == ["2027-01-09"]


def test_overnight_train_without_arrival_stays_with_next_morning_leg() -> None:
    night = TrainLegInput("a", "12230", "NDLS", "LKO", "2027-01-09", scheduledDep="2027-01-09T22:00:00+05:30")
    morning = FlightLegInput("b", "6E 2", "LKO", "BOM", "2027-01-10", scheduledDep="2027-01-10T10:00:00+05:30")
    assert len(split_trips([night, morning])) == 1


def test_appointment_days_later_is_its_own_trip() -> None:
    a = FlightLegInput(
        "a",
        "6E 1",
        "DEL",
        "LKO",
        "2027-01-09",
        scheduledDep="2027-01-09T06:00:00+05:30",
        scheduledArr="2027-01-09T07:00:00+05:30",
    )
    appt = AppointmentLegInput("x", "Exam hall", "2027-01-12T10:00:00+05:30")
    assert [[leg.id for leg in trip] for trip in split_trips([a, appt])] == [["a"], ["x"]]


# ---------------------------------------------------------------- the answer for trip 1


def _trip1(make_services: Callable[..., Services], lang: str = "en") -> tuple[list[FlightLegInput], Any]:
    services = make_services(now=datetime(2027, 1, 8, 20, 0, tzinfo=IST))
    flights = [leg for leg in parse(ITINERARY).legs if isinstance(leg, FlightLegInput)][:2]
    return flights, assess(Journey(list(flights), 60, lang), deps_for(services, None))  # type: ignore[arg-type]


def test_same_airport_flight_connection_is_tight_not_missed(make_services: Callable[..., Services]) -> None:
    _, a = _trip1(make_services)
    (h,) = a.handovers
    assert h.neededMinutes == 45 and h.verdict == "tight"  # 60 min at Bengaluru, not 90 from outside the airport
    assert (
        h.text
        == "Tight: likely 15 min to spare, but as little as 5 min. Changing flights at BLR: 45 min allowed (estimate)."
    )
    assert any(c.id == "flight-connection" and c.value == 45 and c.label == "estimate" for c in a.constants)
    assert a.weakestLink is not None and a.weakestLink.handover is not None
    assert a.spoken.en.startswith("This trip should work, with 1 thing to watch: the change at Bengaluru is tight.")


def test_leave_home_by_when_the_window_is_one_time(make_services: Callable[..., Services]) -> None:
    _, a = _trip1(make_services)
    assert a.leaveHome is not None
    assert a.leaveHome.text == "Leave home by 06:25 to be at the airport 90 min before departure."  # 08:55 - 90 - 60
    _, hi = _trip1(make_services, "hi")
    assert hi.leaveHome is not None and " से 06:25 के बीच" not in hi.leaveHome.text


def test_missed_handover_is_the_move_never_leave_as_planned(make_services: Callable[..., Services]) -> None:
    services = make_services(now=datetime(2027, 1, 8, 20, 0, tzinfo=IST))
    first = FlightLegInput(
        "a",
        "6E 6815",
        "MAA",
        "BLR",
        "2027-01-09",
        scheduledDep="2027-01-09T08:55:00+05:30",
        scheduledArr="2027-01-09T10:05:00+05:30",
    )
    second = FlightLegInput(
        "b",
        "6E 941",
        "BLR",
        "AGR",
        "2027-01-09",
        scheduledDep="2027-01-09T10:35:00+05:30",
        scheduledArr="2027-01-09T13:15:00+05:30",
    )
    a = assess(Journey([first, second], 60, "en"), deps_for(services, None))
    assert a.handovers[0].verdict == "miss"
    assert a.recommendedMove.kind == "fix-handover" and a.recommendedMove.legId == "b"
    assert "likely to be missed" in a.recommendedMove.text
    assert all(m.kind != "leave-as-planned" for m in [a.recommendedMove, *a.otherMoves])
    assert "likely to be missed" in a.spoken.en


# ---------------------------------------------------------------- recorded runs and risks


def _risk_run(make_services: Callable[..., Services]) -> Any:
    services = make_services(now=datetime(2027, 1, 8, 20, 0, tzinfo=IST), train_key="test-key")
    return assess(Journey(list(parse(ITINERARY).legs), 60, "en"), deps_for(services, None))


def test_trip_one_top_risk_is_11905_cancellations(make_services: Callable[..., Services]) -> None:
    a = _risk_run(make_services)
    assert a.trips is not None and a.trips[0].state == "now"
    top = a.risks[0]
    assert top.kind == "cancellation" and top.level == "high" and top.label == "history"
    assert top.count is not None and (top.count.n, top.count.of) == (3, 14)
    assert "cancelled on 3 of its last 14 recorded runs" in top.text
    assert a.trips[0].risks == a.risks
    train = next(e for e in a.legs if e.kind == "train")
    assert train.history is not None and train.history.reliability is not None
    assert (
        train.history.arrival is not None
        and train.history.arrival.text
        == (
            "On time on 43 of 90 recorded runs at CDG; about 25 min late on average; worst recorded 256 min."  # stand-in data: no CDG name
        )
    )
    assert train.history.departure is None and any("Too few recorded runs at" in n for n in train.history.notes)


def test_trip_two_12013_is_low_risk(make_services: Callable[..., Services]) -> None:
    a = _risk_run(make_services)
    later = a.trips[1]
    assert later.state == "later" and later.risks
    kinds = {(r.kind, r.level) for r in later.risks}
    assert ("cancellation", "low") in kinds and ("long-delay", "low") in kinds
    assert all(r.level == "low" for r in later.risks if r.kind in ("cancellation", "long-delay"))


def test_overlay_is_one_call_for_every_trip_and_cached(make_services: Callable[..., Services], transport: Any) -> None:
    _risk_run(make_services)
    calls = [r for r in transport.requests if r.url.path == "/v1/journeys/overlay"]
    assert len(calls) == 1
    body = json.loads(calls[0].content)
    assert {(p["train"], p["station"]) for p in body["pairs"]} == {
        ("11905", "AGC"),
        ("11905", "CDG"),
        ("12013", "UMB"),
        ("12013", "ASR"),
    }
    _risk_run(make_services)
    assert len([r for r in transport.requests if r.url.path == "/v1/journeys/overlay"]) == 1
