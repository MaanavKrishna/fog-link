from datetime import date

from fastapi.testclient import TestClient

from foglink.api.app import create_app
from foglink.data import DataSet
from foglink.engine.contract import SourceRef, TrainStop, TrainTimetable
from foglink.engine.lookup import lookup_flight, lookup_train

SRC = SourceRef("timetable", "Train timetable (test)", "https://example.test", "schedule", asOf="2026-07-01")
# A made-up two-day run for the tests, not a real train's timetable.
TRAIN = TrainTimetable(
    number="99999",
    name="Test Express",
    days=[1, 3, 5],
    stops=[
        TrainStop("AAA", None, "20:00", 1),
        TrainStop("LKO", "23:50", "00:05", 2),  # arrives late on day 1, leaves just after midnight
        TrainStop("NDLS", "06:30", None, 2),
    ],
    source=SRC,
)


def test_flight_lookup_from_real_rows(dataset: DataSet) -> None:
    result = lookup_flight(dataset.schedule, "6e-826", date(2026, 12, 21), SRC)
    assert result.found and result.legs[0].from_ == "DEL" and result.legs[0].scheduledDep == "2026-12-21T09:30:00+05:30"
    missing = lookup_flight(dataset.schedule, "ZZ 9", date(2026, 12, 21), SRC)
    assert not missing.found and "not in the DGCA schedule" in (missing.note or "")


def test_train_lookup_across_midnight_and_source_day() -> None:
    trains = {"99999": TRAIN}
    # Boarding at LKO at 00:05 on Tuesday 22 Dec: that run left AAA on Monday 21 Dec, a running day.
    result = lookup_train(trains, "99999", date(2026, 12, 22), "LKO", "NDLS")
    assert result.found
    leg = result.legs[0]
    assert (leg.scheduledDep, leg.scheduledArr) == ("2026-12-22T00:05:00+05:30", "2026-12-22T06:30:00+05:30")
    assert result.source is not None and result.source.asOf == "2026-07-01"
    assert not lookup_train(trains, "99999", date(2026, 12, 23), "LKO", "NDLS").found  # no Tuesday start
    assert not lookup_train(trains, "99999", date(2026, 12, 22), "NDLS", "LKO").found  # wrong order
    whole = lookup_train(trains, "99999", date(2026, 12, 21), None, "LKO")
    assert whole.legs[0].scheduledArr == "2026-12-21T23:50:00+05:30"  # the evening before the 00:05 departure


def test_no_timetable_is_said_plainly() -> None:
    result = lookup_train({}, "12230", date(2026, 12, 21), None, None)
    assert not result.found and result.source is None and "No current, licensed train timetable" in (result.note or "")


def test_lookup_endpoint(make_services) -> None:  # type: ignore[no-untyped-def]
    client = TestClient(create_app(make_services))
    assert client.get("/api/lookup?mode=flight&number=6E 826&date=2026-12-21").json()["found"] is True
    assert client.get("/api/lookup?mode=flight&number=6E%0A826&date=2026-12-21").status_code == 400
    assert client.get("/api/lookup?mode=bus&number=1&date=2026-12-21").status_code == 400
