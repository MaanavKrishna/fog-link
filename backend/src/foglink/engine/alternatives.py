"""Later options for a connection that is Tight or Risky.

Given the first leg's current expected arrival (live, what-if or scheduled) and the transfer time, an option is
offered only if it would be Safe: it leaves at least the Tight margin to spare. Options are later the same day or the
next morning (until NEXT_MORNING_END), on the same route as the onward leg, ranked by fog exposure, then departure.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta

from foglink.engine.connection import TIGHT_MARGIN_MINUTES
from foglink.engine.contract import (
    FogExposure,
    Lang,
    Leg,
    OnTimeRecord,
    PlanOption,
    ScheduledFlight,
    TrainOption,
    TrainTimetable,
)
from foglink.engine.lookup import lookup_train, normalise_number
from foglink.engine.planner import ExposureFn, plan_flights
from foglink.engine.timeutil import IST, minutes_between, parse_iso

NEXT_MORNING_END = time(12, 0)
LIMIT = 5


@dataclass(frozen=True)
class Need:
    """What a replacement for `onward` has to satisfy."""

    onward: Leg
    arrival: datetime  # when the first leg is now expected in
    needed: int  # transfer minutes

    def spare(self, departure: datetime) -> int:
        return minutes_between(self.arrival, departure) - self.needed

    def window_end(self) -> datetime:
        day = parse_iso(self.onward.scheduledDep).astimezone(IST).date() + timedelta(days=1)
        return datetime.combine(day, NEXT_MORNING_END, IST)

    def acceptable(self, departure: datetime) -> bool:
        return (
            parse_iso(self.onward.scheduledDep) < departure <= self.window_end()
            and self.spare(departure) >= TIGHT_MARGIN_MINUTES
        )


def flight_alternatives(
    flights: Sequence[ScheduledFlight],
    need: Need,
    exposure_for: ExposureFn,
    on_time: Sequence[OnTimeRecord],
    lang: Lang = "en",
) -> list[PlanOption]:
    leg = need.onward
    first_day = parse_iso(leg.scheduledDep).astimezone(IST).date()
    booked = normalise_number(leg.number)
    found: list[PlanOption] = []
    for day in (first_day, first_day + timedelta(days=1)):
        for option in plan_flights(flights, leg.from_, leg.to, day, exposure_for, on_time, lang):
            dep = datetime.combine(day, time.fromisoformat(option.flight.depIST), IST)
            if normalise_number(option.flight.flightNo) != booked and need.acceptable(dep):
                found.append(replace(option, tag=None, spareMinutes=need.spare(dep), replacesLegId=leg.id))
    found.sort(key=lambda o: (o.exposure.score, o.date, o.flight.depIST))
    ranked = [replace(o, rank=i) for i, o in enumerate(found[:LIMIT], start=1)]
    if len(ranked) > 1 and ranked[0].exposure.score < ranked[1].exposure.score:
        ranked[0] = replace(ranked[0], tag="fog-safest")
    return ranked


def train_alternatives(
    trains: Mapping[str, TrainTimetable],
    need: Need,
    exposure_for: Callable[[Leg], FogExposure],
    lang: Lang = "en",
) -> list[TrainOption]:
    leg = need.onward
    first_day = parse_iso(leg.scheduledDep).astimezone(IST).date()
    found: list[TrainOption] = []
    for number in sorted(trains):
        if number == leg.number:
            continue
        for day in (first_day, first_day + timedelta(days=1)):
            result = lookup_train(trains, number, day, leg.from_, leg.to, lang)
            if not result.found:
                continue
            candidate = replace(result.legs[0], id=f"alt-{number}-{day.isoformat()}")
            dep = parse_iso(candidate.scheduledDep)
            if need.acceptable(dep):
                found.append(TrainOption(candidate, exposure_for(candidate), need.spare(dep), 0, leg.id))
    found.sort(key=lambda o: (o.exposure.score, o.leg.scheduledDep))
    return [replace(o, rank=i) for i, o in enumerate(found[:LIMIT], start=1)]
