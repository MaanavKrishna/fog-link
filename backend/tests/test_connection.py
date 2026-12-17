import pytest
from conftest import leg

from foglink.engine.connection import TIGHT_MARGIN_MINUTES, assess_connection, default_transfer
from foglink.engine.contract import LegStatus

TRAIN = leg("a", "train", "12230", "LKO", "NDLS", "2026-12-17T22:00:00+05:30", "2026-12-18T06:30:00+05:30")


def flight_at(dep: str) -> object:
    return leg("b", "flight", "6E 826", "DEL", "BLR", dep, "2026-12-18T12:25:00+05:30")


def live(arr: str, delay: int, state: str = "delayed") -> LegStatus:
    return LegStatus("a", "live", state, delay, None, arr, None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("dep", "verdict", "buffer"),
    [
        ("2026-12-18T09:30:00+05:30", "tight", 180),  # 30 spare
        ("2026-12-18T09:45:00+05:30", "safe", 195),  # exactly the margin
        ("2026-12-18T08:00:00+05:30", "risky", 90),
        ("2026-12-18T09:00:00+05:30", "tight", 150),  # zero spare is still makeable
    ],
)
def test_verdict_thresholds(dep: str, verdict: str, buffer: int) -> None:
    c = assess_connection(TRAIN, None, flight_at(dep), None)  # type: ignore[arg-type]
    assert (c.verdict, c.bufferMinutes, c.neededMinutes) == (verdict, buffer, 150)
    assert TIGHT_MARGIN_MINUTES == 45


def test_live_delay_moves_the_arrival_and_the_arithmetic_says_so() -> None:
    c = assess_connection(TRAIN, live("2026-12-18T08:10:00+05:30", 100), flight_at("2026-12-18T09:30:00+05:30"), None)  # type: ignore[arg-type]
    assert c.verdict == "risky"
    assert c.bufferMinutes == 80
    assert "live status, 100 min late" in c.arithmetic[0]
    assert "short by 70 min" in c.arithmetic[-1]


def test_schedule_only_status_is_not_treated_as_live() -> None:
    sched = LegStatus("a", "schedule", "unknown", None, None, "2026-12-18T09:00:00+05:30", None)
    c = assess_connection(TRAIN, sched, flight_at("2026-12-18T09:30:00+05:30"), None)  # type: ignore[arg-type]
    assert c.bufferMinutes == 180
    assert "scheduled; no live status" in c.arithmetic[0]


def test_connection_across_midnight_and_offsets() -> None:
    late_train = leg("a", "train", "1", "LKO", "NDLS", "2026-12-17T15:00:00+05:30", "2026-12-17T23:40:00+05:30")
    # Next departure given in UTC: 19:30Z on the 17th is 01:00 IST on the 18th.
    nxt = leg("b", "train", "2", "NDLS", "ASR", "2026-12-17T19:30:00Z", "2026-12-18T07:00:00+05:30")
    c = assess_connection(late_train, None, nxt, None)
    assert c.bufferMinutes == 80
    assert c.neededMinutes == 30  # same station
    assert c.verdict == "safe"


def test_override_transfer_minutes() -> None:
    c = assess_connection(TRAIN, None, flight_at("2026-12-18T09:30:00+05:30"), None, needed_override=60)  # type: ignore[arg-type]
    assert c.verdict == "safe" and c.neededMinutes == 60
    assert "the transfer time you set" in c.arithmetic[3]


def test_cancelled_leg_is_risky_without_buffer() -> None:
    cancelled = LegStatus("a", "live", "cancelled", None, None, None, None)
    c = assess_connection(TRAIN, cancelled, flight_at("2026-12-18T09:30:00+05:30"), None)  # type: ignore[arg-type]
    assert (c.verdict, c.bufferMinutes) == ("risky", None)


@pytest.mark.parametrize(
    ("a", "b", "minutes"),
    [
        (("train", "NDLS"), ("train", "NDLS"), 30),
        (("train", "NZM"), ("train", "NDLS"), 90),
        (("train", "NDLS"), ("flight", "DEL"), 150),
        (("flight", "DEL"), ("flight", "DEL"), 120),
        (("flight", "DEL"), ("flight", "BOM"), 180),
        (("flight", "BLR"), ("train", "SBC"), 90),
    ],
)
def test_default_transfers(a: tuple[str, str], b: tuple[str, str], minutes: int) -> None:
    x = leg("x", a[0], "1", "AAA", a[1], "2026-12-18T00:00:00+05:30", "2026-12-18T01:00:00+05:30")
    y = leg("y", b[0], "2", b[1], "ZZZ", "2026-12-18T05:00:00+05:30", "2026-12-18T06:00:00+05:30")
    assert default_transfer(x, y)[0] == minutes


def test_diverted_leg_is_risky_without_buffer() -> None:
    diverted = LegStatus("a", "live", "diverted", None, None, "2026-12-18T06:00:00+05:30", None)
    c = assess_connection(TRAIN, diverted, flight_at("2026-12-18T11:30:00+05:30"), None)  # type: ignore[arg-type]
    assert (c.verdict, c.bufferMinutes) == ("risky", None)


def test_assumed_delay_replaces_live_time_and_matches_thresholds() -> None:
    flight = flight_at("2026-12-18T09:30:00+05:30")
    base = assess_connection(TRAIN, None, flight, None)  # type: ignore[arg-type]
    assert base.delayThresholds is not None
    tight_at, risky_at = base.delayThresholds.tightAtMinutes, base.delayThresholds.riskyAtMinutes
    assert (tight_at, risky_at) == (0, 31)  # 30 min spare on schedule, already under the 45 min margin
    late = live("2026-12-18T06:35:00+05:30", 5)
    just_ok = assess_connection(TRAIN, late, flight, None, assumed_delay=risky_at - 1)  # type: ignore[arg-type]
    broken = assess_connection(TRAIN, late, flight, None, assumed_delay=risky_at)  # type: ignore[arg-type]
    assert (just_ok.verdict, broken.verdict) == ("tight", "risky")
    assert "what-if: 31 min later than scheduled" in broken.arithmetic[0]


@pytest.mark.parametrize("spare", [0, 1, 44, 45, 46, 200])
def test_thresholds_are_exact_for_every_spare(spare: int) -> None:
    from foglink.engine.connection import delay_thresholds

    th = delay_thresholds(spare)

    def verdict(delay: int) -> str:
        left = spare - delay
        return "risky" if left < 0 else "tight" if left < TIGHT_MARGIN_MINUTES else "safe"

    for d in range(0, spare + 3):
        expected = "risky" if d >= th.riskyAtMinutes else "tight" if d >= th.tightAtMinutes else "safe"
        assert verdict(d) == expected, (spare, d)


def test_cancelled_has_no_thresholds() -> None:
    cancelled = LegStatus("a", "live", "cancelled", None, None, None, None)
    c = assess_connection(TRAIN, cancelled, flight_at("2026-12-18T09:30:00+05:30"), None)  # type: ignore[arg-type]
    assert c.delayThresholds is None
