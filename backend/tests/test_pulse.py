import json
from datetime import UTC, datetime, timedelta

from conftest import RECORDED

from foglink.adapters.adsbfi import to_aircraft
from foglink.engine.contract import SourceRef
from foglink.engine.pulse import Aircraft, Snapshot, build_pulse, detect_movements, holding_count

T0 = datetime(2026, 12, 17, 13, 0, tzinfo=UTC)  # 18:30 IST
SRC = SourceRef("adsbfi", "Aircraft positions: adsb.fi", "https://adsb.fi", "live")


def ac(
    key: str,
    alt: int | None,
    vr: int | None = 0,
    dst: float = 3.0,
    ground: bool = False,
    tr: float = 0,
    roll: float = 0,
) -> Aircraft:
    return Aircraft(key, ground, alt, vr, dst, tr, roll)


def snap(minutes: int, *aircraft: Aircraft) -> Snapshot:
    return Snapshot(T0 + timedelta(minutes=minutes), list(aircraft))


def test_landing_by_ground_transition_and_by_disappearing_on_final() -> None:
    events = detect_movements(
        [
            snap(0, ac("a", 900, -700), ac("b", 1200, -600)),
            snap(1, ac("a", None, None, ground=True)),  # a touched down; b vanished low on final
        ]
    )
    assert sorted(k for _, k in events) == ["landing", "landing"]


def test_takeoff_by_ground_transition_and_by_new_low_climber() -> None:
    events = detect_movements([snap(0, ac("a", None, ground=True)), snap(1, ac("a", 800, 2000), ac("c", 1500, 1800))])
    assert [k for _, k in events] == ["takeoff", "takeoff"]


def test_far_or_high_aircraft_are_not_movements() -> None:
    events = detect_movements([snap(0, ac("a", 9000, -800), ac("b", 1200, -600, dst=20)), snap(1)])
    assert events == []


def test_gaps_longer_than_five_minutes_are_skipped() -> None:
    assert detect_movements([snap(0, ac("a", None, ground=True)), snap(6, ac("a", 800, 2000))]) == []


def test_same_aircraft_counted_once_per_movement() -> None:
    snaps = [
        snap(0, ac("a", None, ground=True)),
        snap(1, ac("a", 300, 1500)),
        snap(2, ac("a", None, ground=True)),
        snap(3, ac("a", 300, 1500)),
    ]
    assert [k for _, k in detect_movements(snaps)].count("takeoff") == 1


def test_holding_estimate() -> None:
    s = snap(
        0,
        ac("h1", 8000, 0, dst=15, tr=2.0),
        ac("h2", 9000, 100, dst=15, roll=22),
        ac("climb", 8000, 2000, tr=3),
        ac("low", 2000, 0, tr=3),
    )
    assert holding_count(s) == 2


def test_pulse_buckets_end_with_the_current_quarter() -> None:
    snaps = [snap(0, ac("a", None, ground=True)), snap(1, ac("a", 800, 2000))]
    pulse = build_pulse("DEL", snaps, T0 + timedelta(minutes=1), 120, SRC)
    assert len(pulse.buckets) == 8
    assert pulse.buckets[-1].start == "2026-12-17T18:30:00+05:30"
    assert pulse.buckets[0].start == "2026-12-17T16:45:00+05:30"
    assert pulse.buckets[-1].takeoffs == 1
    assert pulse.freshness == "live"


def test_pulse_with_no_history_is_labelled() -> None:
    pulse = build_pulse("DEL", [], T0, 60, SRC)
    assert pulse.freshness == "history" and pulse.holding == 0
    assert pulse.note is not None and "Collecting" in pulse.note


def test_stale_history_is_not_live() -> None:
    pulse = build_pulse("DEL", [snap(0), snap(1)], T0 + timedelta(minutes=30), 60, SRC)
    assert pulse.freshness == "history" and "Latest positions are from" in (pulse.note or "")


def test_recorded_adsbfi_payload_is_anonymised() -> None:
    path = next((RECORDED / "opendata.adsb.fi").rglob("*.json"))
    rows = json.loads(path.read_text())["ac"]
    aircraft = [to_aircraft(r, "salt") for r in rows]
    assert all(a is not None for a in aircraft)
    assert any(a.onGround for a in aircraft if a)
    assert all(len(a.key) == 16 and a.key != r["hex"] for a, r in zip(aircraft, rows, strict=True) if a)
    assert not hasattr(aircraft[0], "flight")


def test_baseline_needs_three_covered_days(store, transport) -> None:  # type: ignore[no-untyped-def]
    from foglink.adapters.adsbfi import AdsbFi, hour_key
    from foglink.adapters.http import make_client
    from foglink.engine.contract import Airport

    ap = Airport("DEL", "VIDP", "Delhi", "Delhi", 28.5, 77.1, True, "", SRC)
    pulse = AdsbFi(make_client(transport), store)
    now = datetime(2026, 12, 20, 1, 0, tzinfo=UTC)  # 06:30 IST
    for back, minutes in ((1, 60), (2, 50), (3, 20)):
        key = hour_key("DEL", now - timedelta(days=back))
        store.put("pulse-hour", f"{key}:minutes", minutes)
        store.put("pulse-hour", f"{key}:landing", 20)
        store.put("pulse-hour", f"{key}:takeoff", 8)
    assert pulse.baseline(ap, now) is None  # only two days with at least 45 minutes covered
    key = hour_key("DEL", now - timedelta(days=4))
    store.put("pulse-hour", f"{key}:minutes", 60)
    store.put("pulse-hour", f"{key}:landing", 20)
    store.put("pulse-hour", f"{key}:takeoff", 8)
    base = pulse.baseline(ap, now)
    assert base is not None and base.days == 3 and base.hourIST == 6
    assert base.landingsPer15 == round((20 + 24 + 20) / 3 / 4, 1)  # 50 covered minutes scale to 24 an hour
