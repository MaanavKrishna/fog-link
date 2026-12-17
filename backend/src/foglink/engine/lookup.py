"""Fill a leg from a number and a date, from the published schedule (flights) or timetable (trains).

Flights: every DGCA schedule row with that flight number operating on the date; a number that flies several
sectors gives one leg per sector. Trains: the timetable's stops; the journey date is the date of departure from the
boarding station, so a train that left its source the day before is found too.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta

from foglink.engine.contract import Lang, Leg, LookupResult, ScheduledFlight, SourceRef, TrainStop, TrainTimetable
from foglink.engine.planner import flight_times, operates_on
from foglink.engine.text import t
from foglink.engine.timeutil import IST, to_ist_iso


def normalise_number(number: str) -> str:
    return "".join(number.upper().split()).replace("-", "")


def lookup_flight(
    flights: Iterable[ScheduledFlight], number: str, day: date, source: SourceRef | None, lang: Lang = "en"
) -> LookupResult:
    wanted = normalise_number(number)
    rows = sorted(
        (f for f in flights if normalise_number(f.flightNo) == wanted and operates_on(f, day)),
        key=lambda f: f.depIST,
    )
    if not rows:
        return LookupResult(False, [], source, note=t(lang, "lookup.flight_none", number=number, date=day.isoformat()))
    legs = []
    for i, f in enumerate(rows, start=1):
        dep, arr = flight_times(f, day)
        legs.append(
            Leg(
                id=f"lookup-{i}",
                mode="flight",
                number=f.flightNo,
                name=f.airlineName,
                from_=f.origin,
                to=f.destination,
                scheduledDep=to_ist_iso(dep),
                scheduledArr=to_ist_iso(arr),
            )
        )
    note = t(lang, "lookup.flight_sectors", count=len(legs)) if len(legs) > 1 else None
    return LookupResult(True, legs, source, note=note)


def _at(day: date, offset_days: int, hhmm: str) -> datetime:
    return datetime.combine(day + timedelta(days=offset_days), time.fromisoformat(hhmm), IST)


def lookup_train(
    trains: Mapping[str, TrainTimetable],
    number: str,
    day: date,
    board: str | None,
    alight: str | None,
    lang: Lang = "en",
) -> LookupResult:
    """`day` is the date at the boarding station (or at the source when no station is given)."""
    if not trains:
        return LookupResult(False, [], None, note=t(lang, "lookup.no_timetable"))
    train = trains.get(number.strip())
    if train is None:
        return LookupResult(False, [], None, note=t(lang, "lookup.train_unknown", number=number))
    stops = train.stops
    first = _stop(stops, board) if board else stops[0]
    last = _stop(stops, alight) if alight else stops[-1]
    if (
        first is None
        or last is None
        or stops.index(first) >= stops.index(last)
        or first.dep is None
        or last.arr is None
    ):
        note = t(lang, "lookup.train_stations", number=number)
        return LookupResult(False, [], train.source, stops=stops, note=note)
    source_day = day - timedelta(days=first.day - 1)
    if source_day.isoweekday() not in train.days:
        note = t(lang, "lookup.train_not_running", number=number, date=day.isoformat())
        return LookupResult(False, [], train.source, stops=stops, note=note)
    leg = Leg(
        id="lookup-1",
        mode="train",
        number=train.number,
        name=train.name,
        from_=first.code,
        to=last.code,
        fromName=first.name,
        toName=last.name,
        scheduledDep=to_ist_iso(_at(source_day, first.day - 1, first.dep)),
        scheduledArr=to_ist_iso(_arrival(source_day, last)),
    )
    return LookupResult(True, [leg], train.source, stops=stops)


def _arrival(source_day: date, stop: TrainStop) -> datetime:
    """`day` is the departure's day; an arrival later in the clock than the departure was the evening before."""
    assert stop.arr is not None
    offset = stop.day - 1
    if stop.dep is not None and stop.arr > stop.dep:
        offset -= 1
    return _at(source_day, offset, stop.arr)


def _stop(stops: list[TrainStop], code: str | None) -> TrainStop | None:
    return next((s for s in stops if code is not None and s.code == code.upper()), None)
