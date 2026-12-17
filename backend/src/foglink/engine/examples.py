"""Two example trips for the interface's one-tap demo, built from real rows of the DGCA schedule.

Flights are real scheduled rows operating on the given day. No verified train timetable is available to this app
(RailRadar needs a key), so the train leg is labelled illustrative: its number and times are an example.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from foglink.engine.contract import Lang, Leg, ScheduledFlight
from foglink.engine.planner import flight_times, operates_on
from foglink.engine.text import t
from foglink.engine.timeutil import IST, ist_date, to_ist_iso

# Morning departures: the hours the plan file's Delhi history shows as foggiest.
MORNING = (time(7, 0), time(10, 59))
# The first flight of the separate-ticket example leaves early, so the Delhi change falls in the foggy hours.
EARLY_FIRST_LEG = ("05:00", "09:00")
# The overnight train arrives at New Delhi this long before the flight leaves (the train-to-flight default + 30 min).
TRAIN_LEAD = timedelta(minutes=180)
# Separate-ticket flight connection at Delhi: at least the flight-to-flight default + the tight margin.
FLIGHT_LEAD = timedelta(minutes=165)


@dataclass(frozen=True)
class ExampleTrip:
    id: str
    title: str
    legs: list[Leg]
    notes: list[str]
    illustrativeLegIds: list[str]


def _flight_leg(leg_id: str, f: ScheduledFlight, day: date) -> Leg:
    dep, arr = flight_times(f, day)
    return Leg(
        id=leg_id,
        mode="flight",
        number=f.flightNo,
        name=f.airlineName,
        from_=f.origin,
        to=f.destination,
        scheduledDep=to_ist_iso(dep),
        scheduledArr=to_ist_iso(arr),
    )


def _real_note(f: ScheduledFlight, day: date, lang: Lang) -> str:
    return t(
        lang,
        "ex.flight_real",
        number=f.flightNo,
        origin=f.origin,
        dep=f.depIST,
        arr=f.arrIST,
        date=ist_date(datetime.combine(day, time(12), IST)),
    )


def _running(flights: Sequence[ScheduledFlight], origin: str, dest: str, day: date) -> list[ScheduledFlight]:
    return sorted(
        (f for f in flights if f.origin == origin and f.destination == dest and operates_on(f, day)),
        key=lambda f: f.depIST,
    )


def build_examples(flights: Sequence[ScheduledFlight], day: date, lang: Lang = "en") -> list[ExampleTrip]:
    """Trips for `day`. A trip whose flights are not in the schedule that day is left out, never invented."""
    trips: list[ExampleTrip] = []
    earliest, latest = (m.isoformat("minutes") for m in MORNING)
    morning = [f for f in _running(flights, "DEL", "BLR", day) if earliest <= f.depIST <= latest]
    if morning:
        flight = morning[0]
        out = _flight_leg("leg-2", flight, day)
        arrive = datetime.fromisoformat(out.scheduledDep) - TRAIN_LEAD
        train = Leg(
            id="leg-1",
            mode="train",
            number="Example",
            name=t(lang, "ex.train_name"),
            from_="LKO",
            to="NDLS",
            scheduledDep=to_ist_iso(arrive - timedelta(hours=8, minutes=30)),
            scheduledArr=to_ist_iso(arrive),
        )
        trips.append(
            ExampleTrip(
                id="train-then-flight",
                title=t(lang, "ex.train_flight.title"),
                legs=[train, out],
                notes=[t(lang, "ex.train_illustrative"), _real_note(flight, day, lang)],
                illustrativeLegIds=["leg-1"],
            )
        )

    for first in _running(flights, "LKO", "DEL", day):
        arrival = flight_times(first, day)[1]
        onward = next(
            (f for f in _running(flights, "DEL", "BLR", day) if flight_times(f, day)[0] >= arrival + FLIGHT_LEAD),
            None,
        )
        if onward is not None and EARLY_FIRST_LEG[0] <= first.depIST <= EARLY_FIRST_LEG[1]:
            trips.append(
                ExampleTrip(
                    id="flight-then-flight",
                    title=t(lang, "ex.flight_flight.title"),
                    legs=[_flight_leg("leg-1", first, day), _flight_leg("leg-2", onward, day)],
                    notes=[_real_note(first, day, lang), _real_note(onward, day, lang)],
                    illustrativeLegIds=[],
                )
            )
            break
    return trips
