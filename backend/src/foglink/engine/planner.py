"""Planner: rank the scheduled flights for a route and date by fog exposure.

Sort by exposure score, then departure time. Tags:
- fog-safest: the lowest score, when it is strictly lower than the next option and rests on history or forecast.
- avoid: score at least AVOID_MIN_SCORE and at least AVOID_GAP above the safest option.
- earliest: the earliest departure, if it carries no other tag.
The airline's on-time figure is the DGCA monthly figure for the origin airport, from the same calendar month as
the trip in the latest year available, otherwise the latest month (Air India Express uses the Air India Group
figure). It is all-day and airline-reported.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, datetime, time, timedelta

from foglink.engine.contract import FogExposure, Lang, OnTimeRecord, PlanOption, ScheduledFlight
from foglink.engine.text import t
from foglink.engine.timeutil import IST

# DGCA reports Air India Express inside the Air India Group figure (data/out/on_time.json notes "AI" as the group).
ON_TIME_GROUP = {"IX": "AI"}
AVOID_MIN_SCORE = 40
AVOID_GAP = 20

ExposureFn = Callable[[ScheduledFlight, datetime, datetime], FogExposure]


def flight_times(flight: ScheduledFlight, day: date) -> tuple[datetime, datetime]:
    """Departure and arrival on `day` in IST. An arrival earlier than departure lands the next day."""
    dep = datetime.combine(day, time.fromisoformat(flight.depIST), IST)
    arr = datetime.combine(day, time.fromisoformat(flight.arrIST), IST)
    if arr <= dep:
        arr += timedelta(days=1)
    return dep, arr


def operates_on(flight: ScheduledFlight, day: date) -> bool:
    return flight.effectiveFrom <= day.isoformat() <= flight.effectiveTo and day.isoweekday() in flight.days


def on_time_for(records: Sequence[OnTimeRecord], airport: str, airline: str, day: date) -> OnTimeRecord | None:
    group = ON_TIME_GROUP.get(airline, airline)
    mine = [r for r in records if r.airport == airport and r.airline == airline]
    if not mine and group != airline:
        mine = [r for r in records if r.airport == airport and r.airline == group]
    if not mine:
        return None
    same_month = [r for r in mine if r.month.endswith(f"-{day.month:02d}")]
    return max(same_month or mine, key=lambda r: r.month)


def on_time_reasons(flight: ScheduledFlight, rec: OnTimeRecord | None, lang: Lang) -> list[str]:
    """Say which on-time figure is attached, and when it belongs to the airline's group rather than the airline."""
    if rec is None:
        return [t(lang, "exp.on_time_none", airline=flight.airlineName, airport=flight.origin)]
    lines = [t(lang, "exp.on_time", airport=rec.airport, month=rec.month, pct=rec.onTimePct, airline=rec.airline)]
    if rec.airline != flight.airline:
        lines.append(t(lang, "exp.on_time_group", airline=flight.airlineName, group=rec.airline))
    return lines


def _has_data(e: FogExposure) -> bool:
    return e.depHourPctBelow550 is not None or e.arrHourPctBelow550 is not None or e.forecastBandAtDep is not None


def plan_flights(
    flights: Sequence[ScheduledFlight],
    origin: str,
    destination: str,
    day: date,
    exposure_for: ExposureFn,
    on_time: Sequence[OnTimeRecord],
    lang: Lang = "en",
) -> list[PlanOption]:
    candidates = [f for f in flights if f.origin == origin and f.destination == destination and operates_on(f, day)]
    scored: list[tuple[ScheduledFlight, FogExposure]] = []
    for f in candidates:
        dep, arr = flight_times(f, day)
        scored.append((f, exposure_for(f, dep, arr)))
    scored.sort(key=lambda fe: (fe[1].score, fe[0].depIST, fe[0].flightNo))
    if not scored:
        return []

    best = scored[0][1].score
    earliest = min(scored, key=lambda fe: fe[0].depIST)[0].flightNo
    options: list[PlanOption] = []
    for rank, (f, exp) in enumerate(scored, start=1):
        tag = None
        if rank == 1 and len(scored) > 1 and exp.score < scored[1][1].score and _has_data(exp):
            tag = "fog-safest"
        elif exp.score >= AVOID_MIN_SCORE and exp.score - best >= AVOID_GAP:
            tag = "avoid"
        elif f.flightNo == earliest:
            tag = "earliest"
        rec = on_time_for(on_time, f.origin, f.airline, day)
        options.append(
            PlanOption(
                flight=f,
                date=day.isoformat(),
                exposure=replace(exp, reasons=[*exp.reasons, *on_time_reasons(f, rec, lang)]),
                airlineOnTimePct=rec.onTimePct if rec else None,
                rank=rank,
                tag=tag,  # type: ignore[arg-type]
                airlineOnTimeMonth=rec.month if rec else None,
                airlineOnTimeNote=rec.note if rec else None,
            )
        )
    return options
