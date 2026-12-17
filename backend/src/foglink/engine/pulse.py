"""Airport pulse from aircraft positions: landings and take-offs per 15 minutes, and an estimate of aircraft holding.

Input is a series of position snapshots near one airport, taken about a minute apart. Aircraft are matched between
consecutive snapshots by a pseudonymous key (never an aircraft identifier). Detection rules:
- landing: airborne in one snapshot and on the ground in the next; or low (below LOW_ALTITUDE_FT), descending and
  within NEAR_NM in one snapshot and gone from the next (ground coverage is patchy, so a landing aircraft often
  drops out);
- take-off: on the ground then airborne; or newly seen low, climbing and within NEAR_NM;
- holding (estimate): airborne between HOLD_MIN_FT and HOLD_MAX_FT, roughly level, and turning.
An aircraft is counted once per movement within DEDUPE. These are heuristics: the output is airport-level and
labelled as an estimate.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from foglink.engine.contract import Pulse, PulseBucket, SourceRef
from foglink.engine.timeutil import IST, to_ist_iso

LOW_ALTITUDE_FT = 2500
NEAR_NM = 8.0
MAX_GAP = timedelta(minutes=5)
DEDUPE = timedelta(minutes=20)
HOLD_MIN_FT, HOLD_MAX_FT = 4000, 20000
HOLD_MAX_VERTICAL_FPM = 500
HOLD_MIN_TRACK_RATE = 1.5  # degrees per second
HOLD_MIN_ROLL = 15.0  # degrees
BUCKET = timedelta(minutes=15)
STALE_AFTER = timedelta(minutes=3)

Movement = Literal["landing", "takeoff"]


@dataclass(frozen=True)
class Aircraft:
    key: str  # pseudonymous, stable between snapshots
    onGround: bool
    altitudeFt: int | None
    verticalRateFpm: int | None
    distanceNm: float | None
    trackRate: float | None
    roll: float | None

    @property
    def low_and_near(self) -> bool:
        return (
            not self.onGround
            and self.altitudeFt is not None
            and self.altitudeFt < LOW_ALTITUDE_FT
            and self.distanceNm is not None
            and self.distanceNm <= NEAR_NM
        )


@dataclass(frozen=True)
class Snapshot:
    at: datetime
    aircraft: list[Aircraft]


def _between(prev: Snapshot, cur: Snapshot) -> list[tuple[str, Movement]]:
    before = {a.key: a for a in prev.aircraft}
    after = {a.key: a for a in cur.aircraft}
    found: list[tuple[str, Movement]] = []
    for key, a in before.items():
        b = after.get(key)
        if b is not None:
            if not a.onGround and b.onGround:
                found.append((key, "landing"))
            elif a.onGround and not b.onGround:
                found.append((key, "takeoff"))
        elif a.low_and_near and (a.verticalRateFpm or 0) < 0:
            found.append((key, "landing"))
    for key, b in after.items():
        if key not in before and b.low_and_near and (b.verticalRateFpm or 0) > 0:
            found.append((key, "takeoff"))
    return found


def detect_movements(snapshots: Sequence[Snapshot]) -> list[tuple[datetime, Movement]]:
    ordered = sorted(snapshots, key=lambda s: s.at)
    last_seen: dict[tuple[str, Movement], datetime] = {}
    events: list[tuple[datetime, Movement]] = []
    for prev, cur in itertools.pairwise(ordered):
        if cur.at - prev.at > MAX_GAP:
            continue
        for key, kind in _between(prev, cur):
            seen = last_seen.get((key, kind))
            if seen is not None and cur.at - seen < DEDUPE:
                continue
            last_seen[(key, kind)] = cur.at
            events.append((cur.at, kind))
    return events


def holding_count(snapshot: Snapshot) -> int:
    def holding(a: Aircraft) -> bool:
        if a.onGround or a.altitudeFt is None or not HOLD_MIN_FT <= a.altitudeFt <= HOLD_MAX_FT:
            return False
        if abs(a.verticalRateFpm or 0) >= HOLD_MAX_VERTICAL_FPM:
            return False
        return abs(a.trackRate or 0) >= HOLD_MIN_TRACK_RATE or abs(a.roll or 0) >= HOLD_MIN_ROLL

    return sum(1 for a in snapshot.aircraft if holding(a))


def _bucket_start(at: datetime) -> datetime:
    local = at.astimezone(IST)
    return local.replace(minute=local.minute - local.minute % 15, second=0, microsecond=0)


def build_pulse(
    airport: str, snapshots: Sequence[Snapshot], now: datetime, window_minutes: int, source: SourceRef
) -> Pulse:
    count = window_minutes // 15
    current = _bucket_start(now)
    starts = [current - (count - 1 - i) * BUCKET for i in range(count)]  # oldest first, ending with this quarter
    counts = {s: {"landing": 0, "takeoff": 0} for s in starts}
    for at, kind in detect_movements(snapshots):
        bucket = _bucket_start(at)
        if bucket in counts:
            counts[bucket][kind] += 1
    buckets = [PulseBucket(to_ist_iso(s), counts[s]["landing"], counts[s]["takeoff"]) for s in starts]

    latest = max(snapshots, key=lambda s: s.at) if snapshots else None
    notes = ["Estimated from aircraft positions near the airport; counts can miss aircraft out of receiver range."]
    if len(snapshots) < 2:
        notes.append("Collecting: counts need positions taken about a minute apart.")
    fresh = latest is not None and now - latest.at <= STALE_AFTER
    if latest is not None and not fresh:
        notes.append(f"Latest positions are from {to_ist_iso(latest.at)}.")
    return Pulse(
        airport=airport,
        windowMinutes=window_minutes,
        buckets=buckets,
        holding=holding_count(latest) if latest is not None else 0,
        freshness="live" if fresh else "history",
        source=source,
        note=" ".join(notes),
    )
