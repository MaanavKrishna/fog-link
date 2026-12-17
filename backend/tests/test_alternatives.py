from datetime import datetime

from conftest import leg
from test_lookup import SRC

from foglink.engine.alternatives import LIMIT, Need, flight_alternatives, train_alternatives
from foglink.engine.contract import FogExposure, ScheduledFlight, TrainStop, TrainTimetable
from foglink.engine.timeutil import IST, ist_hhmm

ONWARD = leg("leg-2", "flight", "6E 826", "DEL", "BLR", "2026-12-21T09:30:00+05:30", "2026-12-21T12:25:00+05:30")
ARRIVAL = datetime(2026, 12, 21, 9, 0, tzinfo=IST)  # the train is running late: in at 09:00


def flight(no: str, dep: str, arr: str) -> ScheduledFlight:
    return ScheduledFlight(
        no, no[:2], "Test", "DEL", "BLR", dep, arr, [1, 2, 3, 4, 5, 6, 7], "2026-10-25", "2027-03-27"
    )


def scored(scores: dict[str, int]):  # type: ignore[no-untyped-def]
    def exposure(f: ScheduledFlight, dep: datetime, arr: datetime) -> FogExposure:
        return FogExposure(scores.get(ist_hhmm(dep), 0), 1.0, None, None, None, [])

    return exposure


def test_only_safe_later_options_with_spare_minutes() -> None:
    flights = [
        flight("6E 826", "09:30", "12:25"),  # the booked one
        flight("AI 1", "11:00", "13:50"),  # 120 - 150 needed: risky
        flight("AI 2", "12:10", "15:00"),  # 190 - 150 = 40: tight, not offered
        flight("AI 3", "12:20", "15:10"),  # 200 - 150 = 50: safe
        flight("QP 4", "16:00", "18:50"),  # safe
        flight("6E 5", "08:00", "10:50"),  # next morning only: safe
        flight("6E 6", "13:00", "15:50"),  # next day after noon: outside the window
    ]
    need = Need(ONWARD, ARRIVAL, 150)
    options = flight_alternatives(flights, need, scored({"16:00": 0, "12:20": 5, "08:00": 30}), [])
    got = {(o.flight.flightNo, o.date) for o in options}
    assert ("AI 3", "2026-12-21") in got and ("QP 4", "2026-12-21") in got and ("6E 5", "2026-12-22") in got
    assert ("AI 1", "2026-12-21") not in got  # risky on today's arrival
    assert ("AI 2", "2026-12-21") not in got  # only tight
    assert not any(no == "6E 826" for no, _ in got)  # the booked flight, on either day
    assert ("AI 2", "2026-12-22") not in got  # next day after noon
    assert all(o.spareMinutes is not None and o.spareMinutes >= 45 for o in options)
    scores = [o.exposure.score for o in options]
    assert scores == sorted(scores) and [o.rank for o in options] == list(range(1, len(options) + 1))
    ai3 = next(o for o in options if o.flight.flightNo == "AI 3")
    assert ai3.spareMinutes == 50 and ai3.replacesLegId == "leg-2"


def test_at_most_limit() -> None:
    flights = [flight(f"AI {i}", f"{13 + i // 2:02d}:{(i % 2) * 30:02d}", "23:00") for i in range(10)]
    assert len(flight_alternatives(flights, Need(ONWARD, ARRIVAL, 150), scored({}), [])) == LIMIT


def test_train_alternatives_from_a_timetable() -> None:
    onward = leg("leg-2", "train", "11111", "LKO", "NDLS", "2026-12-21T22:00:00+05:30", "2026-12-22T06:00:00+05:30")
    later = TrainTimetable(
        "99999",
        "Test Express",
        [1, 2, 3, 4, 5, 6, 7],
        [TrainStop("LKO", None, "23:30", 1), TrainStop("NDLS", "07:30", None, 2)],
        SRC,
    )
    need = Need(onward, datetime(2026, 12, 21, 22, 30, tzinfo=IST), 10)
    options = train_alternatives({"99999": later}, need, lambda leg: FogExposure(10, None, None, None, None, []))
    assert [(o.leg.number, o.leg.scheduledDep, o.spareMinutes) for o in options] == [
        ("99999", "2026-12-21T23:30:00+05:30", 50)
    ]
