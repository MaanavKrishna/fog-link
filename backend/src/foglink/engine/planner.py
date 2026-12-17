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

from foglink.engine.contract import FogExposure, Lang, OnTimeInput, OnTimeRecord, PlanOption, ScheduledFlight
from foglink.engine.text import t
from foglink.engine.timeutil import IST

# DGCA reports Air India Express inside the Air India Group figure (data/out/on_time.json notes "AI" as the group).
ON_TIME_GROUP = {"IX": "AI"}
# Fog season figure: January and February 2026, the latest complete winter months in the DGCA reports. December 2025
# is kept as a note only: the DGCA report for it shows disruption at one airline.
FOG_SEASON_MONTHS = ("2026-01", "2026-02")
DECEMBER_NOTE_MONTH = "2025-12"
MONTHS: dict[Lang, list[str]] = {
    "en": [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
}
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


def _rows(records: Sequence[OnTimeRecord], airport: str, airline: str) -> list[OnTimeRecord]:
    """Records for the airline, or for its group when DGCA reports none of its own."""
    mine = [r for r in records if r.airport == airport and r.airline == airline]
    group = ON_TIME_GROUP.get(airline, airline)
    if not mine and group != airline:
        mine = [r for r in records if r.airport == airport and r.airline == group]
    return mine


def on_time_for(records: Sequence[OnTimeRecord], airport: str, airline: str, day: date) -> OnTimeRecord | None:
    """The fog-season figure: the data file's own fog-season row if present, otherwise the mean of the months in
    FOG_SEASON_MONTHS computed here with its inputs carried. Without both months, the same-month figure."""
    mine = _rows(records, airport, airline)
    if not mine:
        return None
    season = [r for r in mine if r.kind == "fog-season"]
    if season:
        return max(season, key=lambda r: r.month)
    monthly = {r.month: r for r in mine if r.kind in (None, "month")}
    if all(m in monthly for m in FOG_SEASON_MONTHS):
        inputs = [OnTimeInput(m, monthly[m].onTimePct) for m in FOG_SEASON_MONTHS]
        mean = round(sum(i.onTimePct for i in inputs) / len(inputs), 1)
        first = monthly[FOG_SEASON_MONTHS[0]]
        return OnTimeRecord(
            airport=first.airport,
            airline=first.airline,
            month="/".join(FOG_SEASON_MONTHS),
            onTimePct=mean,
            note=first.note,
            kind="fog-season",
            months=list(FOG_SEASON_MONTHS),
            inputs=inputs,
        )
    same_month = [r for r in mine if r.month.endswith(f"-{day.month:02d}")]
    return max(same_month or mine, key=lambda r: r.month)


def december_record(records: Sequence[OnTimeRecord], airport: str, airline: str) -> OnTimeRecord | None:
    return next((r for r in _rows(records, airport, airline) if r.month == DECEMBER_NOTE_MONTH), None)


def on_time_reasons(
    flight: ScheduledFlight, rec: OnTimeRecord | None, december: OnTimeRecord | None, lang: Lang
) -> list[str]:
    """Say which on-time figure is attached, which months it covers, and when it is the airline group's."""
    if rec is None:
        return [t(lang, "exp.on_time_none", airline=flight.airlineName, airport=flight.origin)]
    if rec.kind == "fog-season" and rec.inputs:
        parts = " + ".join(f"{i.onTimePct}" for i in rec.inputs)
        months = ", ".join(month_name(i.month, lang) for i in rec.inputs)
        lines = [
            t(
                lang,
                "exp.on_time_season",
                airport=rec.airport,
                months=months,
                parts=parts,
                count=len(rec.inputs),
                pct=rec.onTimePct,
                airline=rec.airline,
            )
        ]
    else:
        lines = [t(lang, "exp.on_time", airport=rec.airport, month=rec.month, pct=rec.onTimePct, airline=rec.airline)]
    if rec.airline != flight.airline:
        lines.append(t(lang, "exp.on_time_group", airline=flight.airlineName, group=rec.airline))
    if december is not None and rec.month != december.month:
        lines.append(t(lang, "exp.on_time_december", pct=december.onTimePct, month=month_name(december.month, lang)))
    return lines


def month_name(month: str, lang: Lang) -> str:
    year, number = month.split("-")
    return f"{MONTHS[lang][int(number) - 1]} {year}"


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
                exposure=replace(
                    exp,
                    reasons=[
                        *exp.reasons,
                        *on_time_reasons(f, rec, december_record(on_time, f.origin, f.airline), lang),
                    ],
                ),
                airlineOnTimePct=rec.onTimePct if rec else None,
                rank=rank,
                tag=tag,  # type: ignore[arg-type]
                airlineOnTimeMonth=rec.month if rec else None,
                airlineOnTimeNote=rec.note if rec else None,
            )
        )
    return options
