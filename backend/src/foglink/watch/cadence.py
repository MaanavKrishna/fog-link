"""When to look at a watched trip again.

Design choice: checks are cheap for the traveller but each one runs a full assessment, so the cadence follows how
much can still change. More than 24 h before the first departure a forecast barely moves, so every 6 h; from 24 h to
6 h before it, hourly; in the last 6 h, and while any leg is under way, every 15 min. Each check books one "at"
time; nothing repeats on its own. The watch ends two hours after the last scheduled arrival.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from foglink.engine.contract import Leg
from foglink.engine.timeutil import parse_iso

FAR = timedelta(hours=24)
NEAR = timedelta(hours=6)
EVERY_FAR = timedelta(hours=6)
EVERY_MID = timedelta(hours=1)
EVERY_NEAR = timedelta(minutes=15)
END_GRACE = timedelta(hours=2)


def first_departure(legs: list[Leg]) -> datetime:
    return min(parse_iso(leg.scheduledDep) for leg in legs)


def last_arrival(legs: list[Leg]) -> datetime:
    return max(parse_iso(leg.scheduledArr) for leg in legs)


def trip_end(legs: list[Leg]) -> datetime:
    """After this time the watch and its schedule are deleted."""
    return last_arrival(legs) + END_GRACE


def _under_way(legs: list[Leg], now: datetime) -> bool:
    return any(parse_iso(leg.scheduledDep) <= now <= parse_iso(leg.scheduledArr) for leg in legs)


def check_interval(legs: list[Leg], now: datetime) -> timedelta:
    left = first_departure(legs) - now
    if left > FAR:
        interval = EVERY_FAR
    elif left >= NEAR:
        interval = EVERY_MID
    else:
        interval = EVERY_NEAR
    return EVERY_NEAR if _under_way(legs, now) else interval


def next_check_at(legs: list[Leg], now: datetime) -> datetime | None:
    """The next check time, never later than the trip's end; None once the trip is over."""
    end = trip_end(legs)
    if now >= end:
        return None
    return min(now + check_interval(legs, now), end)
