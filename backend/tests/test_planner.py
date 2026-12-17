from datetime import date, datetime

from foglink.data import DataSet
from foglink.engine.contract import FogExposure, OnTimeRecord, ScheduledFlight
from foglink.engine.planner import ExposureFn, flight_times, on_time_for, operates_on, plan_flights
from foglink.engine.timeutil import ist_hhmm


def flight(no: str, dep: str, arr: str, days: list[int] | None = None, airline: str = "6E") -> ScheduledFlight:
    return ScheduledFlight(
        no, airline, "Test", "DEL", "BLR", dep, arr, days or [1, 2, 3, 4, 5, 6, 7], "2026-10-25", "2027-03-27"
    )


def no_fog(f: ScheduledFlight, dep: datetime, arr: datetime) -> FogExposure:
    return FogExposure(0, None, None, None, None, [])


def by_hour(scores: dict[str, int]) -> ExposureFn:
    def exposure(f: ScheduledFlight, dep: datetime, arr: datetime) -> FogExposure:
        score = scores[ist_hhmm(dep)]
        return FogExposure(score, float(score), None, None, None, [])

    return exposure


MONDAY = date(2026, 12, 21)


def test_overnight_arrival_is_next_day() -> None:
    dep, arr = flight_times(flight("X 1", "23:30", "02:10"), MONDAY)
    assert (arr - dep).total_seconds() == 160 * 60


def test_operating_days_and_validity() -> None:
    assert operates_on(flight("X 1", "07:00", "09:00", [1]), MONDAY)
    assert not operates_on(flight("X 1", "07:00", "09:00", [2]), MONDAY)
    assert not operates_on(flight("X 1", "07:00", "09:00"), date(2027, 4, 1))


def test_ranking_and_tags() -> None:
    flights = [flight("A 1", "07:00", "09:45"), flight("B 2", "13:30", "16:15"), flight("C 3", "06:00", "08:45")]
    options = plan_flights(flights, "DEL", "BLR", MONDAY, by_hour({"07:00": 44, "13:30": 0, "06:00": 43}), [])
    assert [(o.flight.flightNo, o.rank, o.tag) for o in options] == [
        ("B 2", 1, "fog-safest"),
        ("C 3", 2, "avoid"),
        ("A 1", 3, "avoid"),
    ]


def test_earliest_tag_when_not_avoided() -> None:
    flights = [flight("A 1", "05:00", "07:45"), flight("B 2", "13:30", "16:15")]
    options = plan_flights(flights, "DEL", "BLR", MONDAY, by_hour({"05:00": 10, "13:30": 0}), [])
    assert [o.tag for o in options] == ["fog-safest", "earliest"]


def test_single_option_is_earliest_not_safest() -> None:
    options = plan_flights([flight("B 2", "13:30", "16:15")], "DEL", "BLR", MONDAY, by_hour({"13:30": 0}), [])
    assert options[0].tag == "earliest"


def test_other_routes_and_days_are_excluded() -> None:
    other = ScheduledFlight("Z 9", "6E", "Test", "DEL", "BOM", "07:00", "09:00", [1], "2026-10-25", "2027-03-27")
    assert plan_flights([other], "DEL", "BLR", MONDAY, by_hour({}), []) == []


def test_on_time_prefers_same_month_latest_year() -> None:
    records = [
        OnTimeRecord("DEL", "6E", "2024-12", 78.1),
        OnTimeRecord("DEL", "6E", "2025-12", 50.8, "note"),
        OnTimeRecord("DEL", "6E", "2026-10", 85.0),
        OnTimeRecord("DEL", "AI", "2025-12", 65.4),
    ]
    assert on_time_for(records, "DEL", "6E", MONDAY).month == "2025-12"  # type: ignore[union-attr]
    assert on_time_for(records, "DEL", "6E", date(2027, 3, 1)).month == "2026-10"  # type: ignore[union-attr]
    assert on_time_for(records, "DEL", "QP", MONDAY) is None
    assert on_time_for(records, "DEL", "IX", MONDAY).airline == "AI"  # type: ignore[union-attr]


def test_real_schedule_slice(dataset: DataSet) -> None:
    options = plan_flights(dataset.schedule, "DEL", "BLR", MONDAY, no_fog, dataset.on_time)
    assert options, "stand-in schedule has Delhi to Bengaluru flights on 21 Dec 2026"
    assert all(o.date == "2026-12-21" for o in options)
    with_record = [o for o in options if o.airlineOnTimePct is not None]
    assert with_record and all(o.airlineOnTimeMonth == "2026-01/2026-02" for o in with_record)


def test_no_safest_tag_on_a_tie_or_without_data() -> None:
    flights = [flight("A 1", "13:00", "15:45"), flight("B 2", "13:30", "16:15")]
    tie = plan_flights(flights, "DEL", "BLR", MONDAY, by_hour({"13:00": 0, "13:30": 0}), [])
    assert "fog-safest" not in [o.tag for o in tie]
    unknown = plan_flights(flights, "DEL", "BLR", MONDAY, no_fog, [])
    assert "fog-safest" not in [o.tag for o in unknown]
