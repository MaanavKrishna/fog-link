from datetime import UTC, datetime

import pytest

from foglink.engine.bands import band_for, worse
from foglink.engine.timeutil import ist_date, ist_hhmm, minutes_between, parse_iso, to_ist_iso


@pytest.mark.parametrize(
    ("metres", "band"),
    [
        (0, "dense"),
        (50, "dense"),
        (199, "dense"),
        (200, "fog"),
        (549, "fog"),
        (550, "mist"),
        (999, "mist"),
        (1000, "clear"),
        (10000, "clear"),
    ],
)
def test_band_thresholds_match_contract(metres: int, band: str) -> None:
    assert band_for(metres) == band


def test_worse_band() -> None:
    assert worse("mist", "dense") == "dense"
    assert worse("fog", "clear") == "fog"


def test_parse_iso_accepts_contract_and_aerodatabox_forms() -> None:
    a = parse_iso("2026-12-18T09:30:00+05:30")
    assert parse_iso("2026-12-18 04:00Z") == a
    assert parse_iso("2026-12-18 09:30+05:30") == a
    assert parse_iso("2026-12-18T09:30") == a  # no offset: IST, the contract default


def test_ist_rendering_crosses_midnight_from_utc() -> None:
    t = datetime(2026, 12, 17, 19, 0, tzinfo=UTC)
    assert to_ist_iso(t) == "2026-12-18T00:30:00+05:30"
    assert ist_hhmm(t) == "00:30"
    assert ist_date(t) == "18 Dec"


def test_minutes_between_signs() -> None:
    a, b = parse_iso("2026-12-17T23:50:00+05:30"), parse_iso("2026-12-18T00:20:00+05:30")
    assert minutes_between(a, b) == 30
    assert minutes_between(b, a) == -30
