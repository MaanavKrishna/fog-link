"""Steadier options for a risky leg or change, chosen by plain code from data the app may already use: the trains
between two stations (RailRadar), their recorded runs (RailRadar journeys overlay), and the DGCA schedule file.
These are timetable and recorded-run facts, not availability: every option says "Seats and fares not checked."

- A train leg with a medium or high cancellation or long-delay risk: other direct trains the same day that are
  clearly steadier on their recorded runs; else one-change routes through the one hub that lies most nearly on the
  way, with at least CHANGE_MIN_MINUTES at the hub, arriving before the plan's next fixed point.
- A tight or missed change between flights: an earlier first flight or a later second flight on the same route
  that makes the change safe by the handover rule.
- A flight with fog risk at an end not on the CAT III list: a later flight on the same route after FOG_LIFT_HOUR,
  where fog is rarer by that airport's hourly record, if the plan still holds.
At most MAX_EXTRA_CALLS RailRadar reads per trip; when the allowance is short, no train options and a note."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import Any

from foglink.adapters.railradar_v2 import SOURCE as RR_SOURCE
from foglink.data import DataSet
from foglink.engine.contract import Lang, ScheduledFlight
from foglink.engine.planner import flight_times, operates_on
from foglink.engine.timeutil import IST, parse_iso, to_ist_iso
from foglink.v2.model import (
    FlightLegInput,
    Handover,
    HandoverRef,
    LegHistory,
    OptionEvidence,
    OptionLeg,
    TrainAlternative,
    TrainLegInput,
    TripOption,
)
from foglink.v2.risks import leg_history
from foglink.v2.text import clock_12, duration, t

MAX_OPTIONS = 3
MAX_EXTRA_CALLS = 4  # between-stations and overlay reads per trip (cached, counted against the allowance)
ON_TIME_MARGIN = 0.10  # a steadier train is on time on at least this larger share of its recorded runs ...
LATE_MARGIN_MINUTES = 15  # ... or at least this much less late on average at the traveller's station
CHANGE_MIN_MINUTES = 60  # a one-change route needs at least this long at the hub (same station)
CHANGE_MAX_WAIT_MINUTES = 360  # ... and the second train leaves within this long of the traveller being ready
HUB_DETOUR = 1.3  # a hub counts when origin-hub-destination is at most this times the direct distance
FOG_LIFT_HOUR = 11  # a later flight is offered only from this hour (IST)
FLIGHT_SAFE_EXTRA_MINUTES = 15  # a changed flight must leave this much over the needed minutes (the tight margin)
_SRC = replace(RR_SOURCE, freshness="history")
HUBS = ("NDLS", "NZM", "DLI", "UMB", "LKO", "CNB", "PRYJ", "BSB", "PNBE", "JP")

Name = Callable[[str, Lang, str | None], str]
Finder = Callable[[str, str, date, datetime], list[TrainAlternative]]
Overlay = Callable[
    [list[tuple[str, str]], list[str]], tuple[dict[tuple[str, str], dict[str, Any]], dict[str, dict[str, Any]]]
]


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def best_hub(origin: str, dest: str, data: DataSet) -> str | None:
    """The hub that lies most nearly on the way (smallest detour ratio within HUB_DETOUR)."""
    st = data.stations
    if origin not in st or dest not in st:
        return None
    o, d = (st[origin].lat, st[origin].lon), (st[dest].lat, st[dest].lon)
    direct = _km(o, d)
    if direct < 50:
        return None
    best: tuple[float, str] | None = None
    for hub in HUBS:
        if hub in (origin, dest) or hub not in st:
            continue
        h = (st[hub].lat, st[hub].lon)
        ratio = (_km(o, h) + _km(h, d)) / direct
        if ratio <= HUB_DETOUR and (best is None or ratio < best[0]):
            best = (ratio, hub)
    return best[1] if best else None


def _evidence(h: LegHistory | None) -> OptionEvidence | None:
    if h is None:
        return None
    rel, arr = h.reliability, h.arrival
    return OptionEvidence(
        onTimeRuns=arr.onTimeRuns if arr else None,
        runs=arr.runs if arr else None,
        cancelledRuns=rel.cancelledRuns if rel else None,
        runsChecked=rel.runsChecked if rel else None,
        meanLateMinutes=arr.meanLateMinutes if arr else None,
    )


def _share(n: int | None, of: int | None) -> float | None:
    return n / of if n is not None and of else None


def steadier(candidate: LegHistory | None, current: LegHistory | None) -> bool:
    """Clearly steadier: no more cancelled runs (by share) AND either on time on a share at least ON_TIME_MARGIN
    larger, or at least LATE_MARGIN_MINUTES less late on average at the traveller's station."""
    if candidate is None or current is None or candidate.arrival is None or current.arrival is None:
        return False
    c_cancel = (
        _share(candidate.reliability.cancelledRuns, candidate.reliability.runsChecked)
        if candidate.reliability
        else None
    )
    k_cancel = (
        _share(current.reliability.cancelledRuns, current.reliability.runsChecked) if current.reliability else None
    )
    if c_cancel is None or (k_cancel is not None and c_cancel > k_cancel):
        return False
    c_on = candidate.arrival.onTimeRuns / candidate.arrival.runs
    k_on = current.arrival.onTimeRuns / current.arrival.runs
    later = candidate.arrival.meanLateMinutes <= current.arrival.meanLateMinutes - LATE_MARGIN_MINUTES
    return c_on >= k_on + ON_TIME_MARGIN or later


def _why(h: LegHistory | None, lang: Lang) -> str:
    if h is None or h.arrival is None:
        return t(lang, "opt.why.none")
    rel = h.reliability
    return t(
        lang,
        "opt.why",
        n=h.arrival.onTimeRuns,
        runs=h.arrival.runs,
        cancelled=rel.cancelledRuns if rel else 0,
        checked=rel.runsChecked if rel else 0,
    )


def _minutes(a: str | None, b: str | None) -> int | None:
    if not a or not b:
        return None
    return round((parse_iso(a) - parse_iso(b)).total_seconds() / 60)


_DAYS = {"en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), "hi": ("सोम", "मंगल", "बुध", "गुरु", "शुक्र", "शनि", "रवि")}
_MONTHS = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "hi": ("जन॰", "फ़र॰", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अग॰", "सित॰", "अक्टू॰", "नव॰", "दिस॰"),
}


def _day_label(iso: str, lang: Lang) -> str:
    d = parse_iso(iso).astimezone(IST)
    return f"{_DAYS[lang][d.weekday()]} {d.day} {_MONTHS[lang][d.month - 1]}"


def _arrival_tradeoff(new_arr: str | None, old_arr: str | None, lang: Lang, extra_change: bool = False) -> str:
    diff = _minutes(new_arr, old_arr)
    parts: list[str] = []
    other_day = (
        new_arr is not None
        and old_arr is not None
        and parse_iso(new_arr).astimezone(IST).date() != parse_iso(old_arr).astimezone(IST).date()
    )
    if diff is not None:
        if other_day and new_arr is not None:
            key = "opt.trade.later_day" if diff > 0 else "opt.trade.earlier_day"
            parts.append(t(lang, key, d=duration(lang, abs(diff)), day=_day_label(new_arr, lang)))
        elif diff > 0:
            parts.append(t(lang, "opt.trade.later", d=duration(lang, diff)))
        elif diff < 0:
            parts.append(t(lang, "opt.trade.earlier", d=duration(lang, -diff)))
        else:
            parts.append(t(lang, "opt.trade.same"))
    if extra_change:
        parts.append(t(lang, "opt.trade.change"))
    return " ".join(parts) or t(lang, "opt.trade.unknown")


def compare(
    o: TripOption, current: LegHistory | None, current_number: str, old_arrival: str | None, lang: Lang
) -> None:
    """Both sides of an option against the planned leg: `better` and `worse` among cancellations, punctuality,
    arrival time and changes. Worse punctuality is said in the tradeoff with both counts."""
    better: list[str] = []
    worse: list[str] = []
    ev = o.evidence
    if ev is not None and current is not None and current.reliability is not None and ev.runsChecked:
        mine = (ev.cancelledRuns or 0) / ev.runsChecked
        theirs = current.reliability.cancelledRuns / current.reliability.runsChecked
        (better if mine < theirs else worse if mine > theirs else []).append("cancellations")
    if ev is not None and current is not None and current.arrival is not None and ev.runs:
        mine_on = (ev.onTimeRuns or 0) / ev.runs
        cur_on = current.arrival.onTimeRuns / current.arrival.runs
        if mine_on >= cur_on + ON_TIME_MARGIN:
            better.append("punctuality")
        elif mine_on < cur_on:
            worse.append("punctuality")
            o.tradeoff = " ".join(
                [
                    o.tradeoff,
                    t(
                        lang,
                        "opt.trade.punctuality",
                        number=current_number,
                        n=ev.onTimeRuns,
                        runs=ev.runs,
                        cur_n=current.arrival.onTimeRuns,
                        cur_runs=current.arrival.runs,
                    ),
                ]
            )
    new_arr = o.legs[-1].arrive if o.legs else None
    diff = _minutes(new_arr, old_arrival)
    if diff is not None and diff:
        (better if diff < 0 else worse).append("arrival")
    if o.kind == "via-change":
        worse.append("changes")
    o.better, o.worse = better or None, worse or None


def train_options(
    leg: TrainLegInput,
    current: LegHistory | None,
    old_arrival: str | None,
    deadline: datetime | None,
    find: Finder,
    overlay: Overlay,
    data: DataSet,
    name: Name,
    lang: Lang,
    earliest: datetime | None = None,
    allow_change: bool = True,
) -> tuple[list[TripOption], str | None]:
    opts, note, seen = _train_options(
        leg, current, old_arrival, deadline, find, overlay, data, name, lang, earliest, allow_change
    )
    for o in opts:
        compare(o, current, leg.number, old_arrival, lang)
    if opts:
        return _rank(opts), None
    if not allow_change and all(n == leg.number for n, _ in seen):
        return [], t(
            lang,
            "opt.none.only_direct",
            leg=leg.number,
            a=name(leg.from_, lang, "train"),
            b=name(leg.to, lang, "train"),
        )
    if seen:
        listing = ", ".join((f"{n} ({d})" if lang == "hi" else f"{n} at {d}") for n, d in seen[:6])
        after = earliest.astimezone(IST).strftime("%H:%M") if earliest else None
        key = "opt.none.facts_after" if after else "opt.none.facts"
        text = t(
            lang,
            key,
            a=name(leg.from_, lang, "train"),
            b=name(leg.to, lang, "train"),
            after=after or "",
            list=listing,
            day=f"{date.fromisoformat(leg.date):%-d %b}",  # no ready time (another day): say which day
        )
        return [], clock_12(text, lang)  # times as the rest of the app writes them: "3:10 pm"
    return [], clock_12(note, lang) if note else note


def _train_options(
    leg: TrainLegInput,
    current: LegHistory | None,
    old_arrival: str | None,
    deadline: datetime | None,
    find: Finder,
    overlay: Overlay,
    data: DataSet,
    name: Name,
    lang: Lang,
    earliest: datetime | None,
    allow_change: bool,
) -> tuple[list[TripOption], str | None, list[tuple[str, str]]]:
    """Steadier direct trains, else (when `allow_change`) one-change routes through the best hub, leaving no
    earlier than `earliest` (when the traveller can be at the station) and arriving by `deadline`."""
    day = date.fromisoformat(leg.date)
    start = (
        max(datetime.combine(day, time(0, 0), IST), earliest) if earliest else datetime.combine(day, time(0, 0), IST)
    )
    note = t(lang, "opt.none.train", leg=leg.number, a=name(leg.from_, lang, "train"), b=name(leg.to, lang, "train"))

    def fits(arr: str | None) -> bool:
        return deadline is None or (arr is not None and parse_iso(arr) <= deadline)

    every = find(leg.from_, leg.to, day, start)
    seen: list[tuple[str, str]] = [(a.number, a.depart.likely[11:16]) for a in every if a.depart]
    direct = [a for a in every if a.number != leg.number and fits(a.arrive.latest if a.arrive else None)][:6]
    out: list[TripOption] = []
    if direct:
        delays, rel = overlay([p for a in direct for p in ((a.number, leg.from_), (a.number, leg.to))], [leg.date])
        for a in direct:
            stand = TrainLegInput(a.number, a.number, leg.from_, leg.to, leg.date)
            hist = leg_history(stand, delays, rel, _SRC, lambda c, lg: name(c, lg, "train"), lang)
            if not steadier(hist, current):
                continue
            title = t(
                lang,
                "opt.title.train",
                number=f"{a.number} {a.name}" if a.name else a.number,
                time=(a.depart.likely[11:16] if a.depart else "?"),
            )
            out.append(
                TripOption(
                    "other-train",
                    title,
                    [
                        OptionLeg(
                            "train",
                            a.number,
                            leg.from_,
                            leg.to,
                            leg.date,
                            a.depart.likely if a.depart else None,
                            a.arrive.likely if a.arrive else None,
                            a.name,
                        )
                    ],
                    _why(hist, lang),
                    _arrival_tradeoff(a.arrive.likely if a.arrive else None, old_arrival, lang),
                    "history",
                    t(lang, "opt.note"),
                    forLegId=leg.id,
                    evidence=_evidence(hist),
                )
            )
    if out:
        return out, None, seen

    hub = best_hub(leg.from_, leg.to, data) if allow_change else None
    if hub is None:
        return [], note, seen
    none_hub = t(lang, "opt.none.hub", note=note, hub=name(hub, lang, "train"))
    firsts = [a for a in find(leg.from_, hub, day, start) if a.arrive is not None and a.depart is not None][:6]
    seen += [(a.number, a.depart.likely[11:16]) for a in firsts if a.depart and a.number not in {n for n, _ in seen}]
    seen.sort(key=lambda x: x[1])
    if not firsts:
        return [], none_hub, seen
    # Second hops on each date a first train reaches the hub (an overnight first hop changes the next morning).
    seconds: list[TrainAlternative] = []
    for on in sorted({parse_iso(a.arrive.latest).astimezone(IST).date() for a in firsts if a.arrive})[:2]:
        after = min(
            parse_iso(a.arrive.latest)
            for a in firsts
            if a.arrive and parse_iso(a.arrive.latest).astimezone(IST).date() == on
        )
        seconds += [
            x
            for x in find(hub, leg.to, on, after + timedelta(minutes=CHANGE_MIN_MINUTES))
            if x.arrive is not None and x.depart is not None and fits(x.arrive.latest)
        ][:10]
    seconds.sort(key=lambda x: parse_iso(x.depart.likely) if x.depart else datetime.max.replace(tzinfo=IST))
    if not seconds:
        return [], none_hub, seen
    # One overlay read for every candidate (it takes many trains at once).
    delays, rel = overlay(
        [
            *((f.number, hub) for f in firsts),
            *((f.number, leg.from_) for f in firsts),
            *((x.number, hub) for x in seconds),
            *((x.number, leg.to) for x in seconds),
        ],
        [leg.date],
    )

    def record(number: str, a: str, b: str) -> LegHistory | None:
        return leg_history(
            TrainLegInput("x", number, a, b, leg.date), delays, rel, _SRC, lambda c, lg: name(c, lg, "train"), lang
        )

    cur_cancel = (
        _share(current.reliability.cancelledRuns, current.reliability.runsChecked)
        if current and current.reliability
        else None
    )
    cur_on = current.arrival.onTimeRuns / current.arrival.runs if current and current.arrival else None
    scored = []
    for f in firsts:
        assert f.arrive is not None
        hf = record(f.number, leg.from_, hub)
        usual_late = max(0, hf.arrival.meanLateMinutes) if hf and hf.arrival else 0
        # The change must hold even when the first train is as late as it usually is.
        ready = parse_iso(f.arrive.latest) + timedelta(minutes=CHANGE_MIN_MINUTES + usual_late)
        # The first later train at the hub that has a recorded-run history to judge it by.
        pick = next(
            (
                (x, h)
                for x in seconds
                if x.depart
                and ready <= parse_iso(x.depart.likely) <= ready + timedelta(minutes=CHANGE_MAX_WAIT_MINUTES)
                for h in [record(x.number, hub, leg.to)]
                if h is not None and h.reliability is not None and h.arrival is not None
            ),
            None,
        )
        if pick is None:
            continue
        second, hs = pick
        shares = [
            _share(h.reliability.cancelledRuns, h.reliability.runsChecked) for h in (hf, hs) if h and h.reliability
        ]
        if len(shares) < 2 or any(x is None for x in shares):
            continue
        worst_cancel = max(x for x in shares if x is not None)
        if cur_cancel is not None and worst_cancel >= cur_cancel:
            continue  # not steadier on cancellations than the train already planned
        ons = [h.arrival.onTimeRuns / h.arrival.runs for h in (hf, hs) if h and h.arrival]
        if cur_on is not None and ons and min(ons) < cur_on - ON_TIME_MARGIN:
            continue  # trades cancellations for much worse punctuality
        late = max((h.arrival.meanLateMinutes for h in (hf, hs) if h and h.arrival), default=0)
        scored.append((worst_cancel, late, second.arrive.likely if second.arrive else "", f, second, hf, hs))
    if not scored:
        return [], none_hub, seen
    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    for _cancel, _late, _arr, f, s, hf, hs in scored[:2]:
        assert f.arrive is not None and s.depart is not None
        gap = _minutes(s.depart.likely, f.arrive.likely) or 0
        title = t(lang, "opt.title.via", first=f.number, second=s.number, hub=name(hub, lang, "train"))
        worst = (
            hs
            if hs
            and hf
            and hs.reliability
            and hf.reliability
            and (hs.reliability.cancelledRuns / hs.reliability.runsChecked)
            >= (hf.reliability.cancelledRuns / hf.reliability.runsChecked)
            else hf
        )
        out.append(
            TripOption(
                "via-change",
                title,
                [
                    OptionLeg(
                        "train",
                        f.number,
                        leg.from_,
                        hub,
                        leg.date,
                        f.depart.likely if f.depart else None,
                        f.arrive.likely,
                        f.name,
                    ),
                    OptionLeg(
                        "train",
                        s.number,
                        hub,
                        leg.to,
                        leg.date,
                        s.depart.likely,
                        s.arrive.likely if s.arrive else None,
                        s.name,
                    ),
                ],
                t(lang, "opt.why.via", worst=_why(worst, lang), gap=duration(lang, gap), hub=name(hub, lang, "train")),
                _arrival_tradeoff(s.arrive.likely if s.arrive else None, old_arrival, lang, extra_change=True),
                "history",
                t(lang, "opt.note"),
                forLegId=leg.id,
                evidence=_evidence(worst),
            )
        )
    return (out, None, seen) if out else ([], t(lang, "opt.none.hub", note=note, hub=name(hub, lang, "train")), seen)


def _flights_on(
    rows: Iterable[ScheduledFlight], origin: str, dest: str, day: date
) -> list[tuple[ScheduledFlight, datetime, datetime]]:
    out = []
    for f in rows:
        if f.origin == origin and f.destination == dest and operates_on(f, day):
            dep, arr = flight_times(f, day)
            out.append((f, dep, arr))
    return sorted(out, key=lambda x: x[1])


def _flight_leg(f: ScheduledFlight, day: date, dep: datetime, arr: datetime) -> OptionLeg:
    return OptionLeg(
        "flight", f.flightNo, f.origin, f.destination, day.isoformat(), to_ist_iso(dep), to_ist_iso(arr), f.airlineName
    )


def _change_why(place: str, gap: int, h: Handover, b_dep: str | None, a_arr: str | None, lang: Lang) -> str:
    """The new change in the answer page's terms first (verdict and minutes to spare after the time the change
    needs), then the time between the flights, then the spare it had."""
    from foglink.v2.assess import TIGHT_MARGIN_MINUTES

    needed = h.neededMinutes
    spare = max(0, gap - needed)
    was = (h.bufferMinutes.likely if h.bufferMinutes else _minutes(b_dep, a_arr) or 0) - needed
    verdict = t(lang, "opt.change.safe" if spare >= TIGHT_MARGIN_MINUTES else "opt.change.tight")
    return t(
        lang,
        "opt.why.change",
        place=place,
        verdict=verdict,
        spare=duration(lang, spare),
        gap=duration(lang, gap),
        old=duration(lang, max(0, was)),
    )


def flight_change_options(
    a: FlightLegInput,
    b: FlightLegInput,
    h: Handover,
    b_dep: str | None,
    a_arr: str | None,
    deadline: datetime | None,
    data: DataSet,
    name: Name,
    lang: Lang,
    first_leg: bool = False,
) -> list[TripOption]:
    """An earlier first flight, else a later second flight, same airline first, that makes the change safe. When the
    earlier flight is the trip's first leg, the tradeoff says how much earlier to leave home."""
    if not b_dep or not a_arr:
        return []
    need = h.neededMinutes + (h.transferMinutes or 0) + FLIGHT_SAFE_EXTRA_MINUTES
    day_a, day_b = date.fromisoformat(a.date), date.fromisoformat(b.date)
    airline = a.number.split(" ")[0]
    out: list[TripOption] = []
    earlier = [
        x
        for x in _flights_on(data.schedule, a.from_, a.to, day_a)
        if x[2] + timedelta(minutes=need) <= parse_iso(b_dep)
        and x[0].flightNo.replace(" ", "") != a.number.replace(" ", "")
    ]
    earlier.sort(key=lambda x: (x[0].airline != airline, -x[1].timestamp()))
    if earlier:
        f, dep, arr = earlier[0]
        spare = round((parse_iso(b_dep) - arr).total_seconds() / 60)
        out.append(
            TripOption(
                "earlier-flight",
                t(lang, "opt.title.flight", number=f.flightNo, time=dep.strftime("%H:%M")),
                [_flight_leg(f, day_a, dep, arr)],
                _change_why(name(a.to, lang, "flight"), spare, h, b_dep, a_arr, lang),
                " ".join(
                    x
                    for x in (
                        t(
                            lang,
                            "opt.trade.leave_home_earlier" if first_leg else "opt.trade.leaves_earlier",
                            d=duration(lang, max(0, -(_minutes(to_ist_iso(dep), a.scheduledDep) or 0))),
                        ),
                        t(lang, "opt.trade.other_airline") if f.airline != airline else "",
                    )
                    if x
                ),
                "schedule",
                t(lang, "opt.note"),
                forHandover=HandoverRef(h.fromLegId, h.toLegId),
                better=["change-time"],
                worse=["leave-earlier", *(["airline"] if f.airline != airline else [])],
            )
        )
    later = [
        x
        for x in _flights_on(data.schedule, b.from_, b.to, day_b)
        if x[1] >= parse_iso(a_arr) + timedelta(minutes=need)
        and (deadline is None or x[2] <= deadline)
        and x[0].flightNo.replace(" ", "") != b.number.replace(" ", "")
    ]
    later.sort(key=lambda x: (x[0].airline != airline, x[1]))
    if later:
        f, dep, arr = later[0]
        spare = round((dep - parse_iso(a_arr)).total_seconds() / 60)
        out.append(
            TripOption(
                "later-leg",
                t(lang, "opt.title.flight", number=f.flightNo, time=dep.strftime("%H:%M")),
                [_flight_leg(f, day_b, dep, arr)],
                _change_why(name(b.from_, lang, "flight"), spare, h, b.scheduledDep, a_arr, lang),
                _arrival_tradeoff(to_ist_iso(arr), b.scheduledArr, lang),
                "schedule",
                t(lang, "opt.note"),
                forHandover=HandoverRef(h.fromLegId, h.toLegId),
                better=["change-time"],
                worse=[
                    *(["arrival"] if b.scheduledArr and arr > parse_iso(b.scheduledArr) else []),
                    *(["airline"] if f.airline != airline else []),
                ]
                or None,
            )
        )
    return out


def fog_flight_option(
    leg: FlightLegInput,
    fog_code: str,
    deadline: datetime | None,
    data: DataSet,
    name: Name,
    lang: Lang,
) -> TripOption | None:
    """A later flight on the same route from FOG_LIFT_HOUR, when that airport's record shows fog much rarer."""
    if not leg.scheduledDep:
        return None
    day = date.fromisoformat(leg.date)
    airport = data.airports.get(fog_code)
    clim = data.climatology.get(airport.icao) if airport is not None else None
    if clim is None:
        return None
    hours = {h.hourIST: h.pctBelow550 for h in clim.byHour}
    sched_hour = parse_iso(leg.scheduledDep).astimezone(IST).hour
    later = [
        x
        for x in _flights_on(data.schedule, leg.from_, leg.to, day)
        if x[1].hour >= FOG_LIFT_HOUR and x[1] > parse_iso(leg.scheduledDep) and (deadline is None or x[2] <= deadline)
    ]
    if not later or sched_hour not in hours:
        return None
    airline = leg.number.split(" ")[0]
    later.sort(key=lambda x: (x[0].airline != airline, x[1]))
    f, dep, arr = later[0]
    now_pct, then_pct = hours.get(sched_hour), hours.get(dep.hour)
    if now_pct is None or then_pct is None or then_pct >= now_pct:
        return None
    return TripOption(
        "later-leg",
        t(lang, "opt.title.flight", number=f.flightNo, time=dep.strftime("%H:%M")),
        [_flight_leg(f, day, dep, arr)],
        t(
            lang,
            "opt.why.fog",
            place=name(fog_code, lang, "flight"),
            now=round(now_pct / 10),
            then=round(then_pct / 10),
            hour_now=sched_hour,
            hour_then=dep.hour,
        ),
        _arrival_tradeoff(to_ist_iso(arr), leg.scheduledArr, lang),
        "history",
        t(lang, "opt.note"),
        forLegId=leg.id,
        better=["fog"],
        worse=["arrival", *(["airline"] if f.airline != airline else [])],
    )


_KIND_ORDER = {"other-train": 0, "via-change": 1, "earlier-flight": 2, "later-leg": 3, "leave-earlier": 4}


def _rank(options: list[TripOption]) -> list[TripOption]:
    def key(o: TripOption) -> tuple[int, float, float, int]:
        # Better on both sides first: fewer "worse" points, then fewer cancellations, then more often on time.
        ev = o.evidence
        cancel = _share(ev.cancelledRuns, ev.runsChecked) if ev else None
        on = _share(ev.onTimeRuns, ev.runs) if ev else None
        worse = len([w for w in (o.worse or []) if w in ("cancellations", "punctuality")])
        return (worse, cancel if cancel is not None else 1.0, -(on or 0.0), _KIND_ORDER[o.kind])

    return sorted(options, key=key)[:MAX_OPTIONS]


def rank_all(options: list[TripOption]) -> list[TripOption]:
    return _rank(options)


from dataclasses import replace as _replace  # noqa: E402

from foglink.adapters.railradar_v2 import SOURCE as _RR  # noqa: E402

_SRC = _replace(_RR, freshness="history")


def title_in(o: TripOption, lang: Lang, name: Name) -> str:
    """The option's title in another language, rebuilt from its legs (for the spoken summary in both languages)."""
    first = o.legs[0]
    if o.kind == "via-change" and len(o.legs) > 1:
        return t(lang, "opt.title.via", first=first.number, second=o.legs[1].number, hub=name(first.to, lang, "train"))
    when = first.depart[11:16] if first.depart else "?"
    if first.mode == "flight":
        return t(lang, "opt.title.flight", number=first.number, time=when)
    return t(lang, "opt.title.train", number=f"{first.number} {first.name}" if first.name else first.number, time=when)
