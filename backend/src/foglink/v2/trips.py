"""Splitting a long itinerary into trips.

Legs joined by a handover of less than TRIP_GAP_HOURS belong to one trip; a longer gap (a hotel night, days in a
city) starts the next. Only the trip that is current or next is assessed: live train data exists only from two days
back to tomorrow, so the later trips are listed to check nearer the day (or to watch). Plain code, no text model."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from foglink.engine.timeutil import IST, parse_iso
from foglink.v2.model import AppointmentLegInput, FlightLegInput, GroundLegInput, JourneyLeg, TrainLegInput

TRIP_GAP_HOURS = 12  # a handover this long or longer separates two trips
WATCH_MAX_DAYS_AHEAD = 7  # a night watch starts at most this many days before the first departure
DATE_ONLY_GAP_DAYS = 2  # without times, legs this many days apart or more are separate trips


def _start(leg: JourneyLeg) -> tuple[datetime | None, date | None]:
    if isinstance(leg, TrainLegInput | FlightLegInput):
        day = _day(leg.date)
        return (_at(leg.scheduledDep), day)
    if isinstance(leg, AppointmentLegInput):
        at = _at(leg.by)
        return (at, at.astimezone(IST).date() if at else None)
    return (None, None)


def _end(leg: JourneyLeg) -> tuple[datetime | None, date | None]:
    if isinstance(leg, TrainLegInput | FlightLegInput):
        # Without an arrival time only the day is known: a departure is not the end of an overnight run.
        at = _at(leg.scheduledArr)
        dep = _at(leg.scheduledDep)
        return (at, at.astimezone(IST).date() if at else (dep.astimezone(IST).date() if dep else _day(leg.date)))
    return _start(leg)


def _at(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return parse_iso(text)
    except ValueError:
        return None


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def split_trips(legs: list[JourneyLeg]) -> list[list[JourneyLeg]]:
    """Legs in the order given, cut where the gap between one leg's end and the next leg's start is long.

    A ground leg (time to get across a city) stays with the leg after it; an appointment within the gap of the leg
    before it ends that trip, one days later is a trip of its own."""
    trips: list[list[JourneyLeg]] = []
    current: list[JourneyLeg] = []
    last_end: tuple[datetime | None, date | None] = (None, None)
    for leg in legs:
        if isinstance(leg, GroundLegInput):
            current.append(leg)
            continue
        start = _start(leg)
        if current and _long_gap(last_end, start):
            # Ground legs at the end of a trip lead into the next one.
            tail: list[JourneyLeg] = []
            while current and isinstance(current[-1], GroundLegInput):
                tail.insert(0, current.pop())
            if current:
                trips.append(current)
            current = tail
        current.append(leg)
        end = _end(leg)
        if end != (None, None):
            last_end = end
    if current:
        trips.append(current)
    return trips


def _long_gap(end: tuple[datetime | None, date | None], start: tuple[datetime | None, date | None]) -> bool:
    end_at, end_day = end
    start_at, start_day = start
    if end_at is not None and start_at is not None:
        return start_at - end_at >= timedelta(hours=TRIP_GAP_HOURS)
    if end_at is not None and start_day is not None and start_at is None:
        # The next leg's time is not known yet (a train read from its timetable later): a later day after an
        # evening arrival is still one overnight change; two days on is a separate trip.
        return (start_day - end_at.astimezone(IST).date()).days >= DATE_ONLY_GAP_DAYS
    if end_day is not None and start_day is not None:
        return (start_day - end_day).days >= DATE_ONLY_GAP_DAYS
    return False


def trip_start(trip: list[JourneyLeg]) -> datetime | None:
    """When the trip starts: the first known departure (midnight IST of its date when only the date is known)."""
    for leg in trip:
        at, day = _start(leg)
        if at is not None:
            return at
        if day is not None:
            return datetime.combine(day, time(0, 0), IST)
    return None


def trip_end(trip: list[JourneyLeg]) -> datetime | None:
    """When the trip ends: the last known arrival. When only the day of the last departure is known, the end of the
    next day (an overnight run is still under way the morning after)."""
    for leg in reversed(trip):
        at, day = _end(leg)
        if at is not None:
            return at
        if day is not None:
            return datetime.combine(day + timedelta(days=2), time(0, 0), IST)
    return None


def current_trip(trips: list[list[JourneyLeg]], now: datetime) -> int:
    """The trip to answer now: the first one that has not ended (the last one when all have)."""
    for index, trip in enumerate(trips):
        end = trip_end(trip)
        if end is None or end > now:
            return index
    return len(trips) - 1
