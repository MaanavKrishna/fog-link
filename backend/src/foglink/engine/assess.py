"""Trip assessment: put the pieces together for POST /trip/assess.

Pure: every input (fog, history, statuses, rules, alternatives) is fetched by the caller and passed in.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise

from foglink.engine.bands import BAND_ORDER
from foglink.engine.connection import assess_connection
from foglink.engine.contract import (
    Action,
    Airport,
    AirportFog,
    Connection,
    FogClimatology,
    FogExposure,
    FogPoint,
    Headline,
    Leg,
    LegExposure,
    LegStatus,
    PlanOption,
    Rule,
    SourceRef,
    Station,
    TripAssessment,
    Verdict,
)
from foglink.engine.exposure import EndFog, leg_exposure
from foglink.engine.rules import LegContext, evaluate_rules, sort_actions, urgency_for
from foglink.engine.timeutil import ist_hhmm, parse_iso, to_ist_iso

VERDICT_RANK: dict[Verdict, int] = {"safe": 0, "unknown": 1, "tight": 2, "risky": 3}
# A single-leg trip has no connection, so its headline comes from exposure.
SINGLE_LEG_TIGHT_SCORE = 25
SINGLE_LEG_RISKY_SCORE = 50


@dataclass(frozen=True)
class Place:
    airport: Airport | None
    label: str
    proxyNote: str | None


@dataclass(frozen=True)
class TripInputs:
    legs: Sequence[Leg]
    statuses: Mapping[str, LegStatus]
    airports: Mapping[str, Airport]  # by IATA
    stations: Mapping[str, Station]  # by station code
    climatology: Mapping[str, FogClimatology]  # by ICAO
    fog: Mapping[str, AirportFog]  # by IATA
    rules: Sequence[Rule]
    alternatives_for: Callable[[Leg], list[PlanOption]]
    transfer_minutes: int | None
    now: datetime
    alternative_sources: Sequence[SourceRef] = ()  # credited only when alternatives are listed


def resolve_place(code: str, airports: Mapping[str, Airport], stations: Mapping[str, Station]) -> Place:
    """An airport by IATA, or a railway station mapped to its nearest airport's fog data."""
    key = code.upper()
    if key in airports:
        return Place(airports[key], key, None)
    station = stations.get(key)
    if station is not None and station.nearestAirportIata in airports:
        ap = airports[station.nearestAirportIata]
        note = f"{station.name} ({key}) uses fog data from the nearest airport, {ap.city} ({ap.iata})."
        return Place(ap, f"{key} (via {ap.iata})", note)
    return Place(None, key, None)


def point_at(timeline: Sequence[FogPoint], when: datetime) -> FogPoint | None:
    """The timeline point whose hour contains `when`."""
    for p in timeline:
        start = parse_iso(p.time)
        if start <= when < start + timedelta(hours=1):
            return p
    return None


def end_fog(
    place: Place, when: datetime, fog_by_iata: Mapping[str, AirportFog], climatology: Mapping[str, FogClimatology]
) -> EndFog:
    """Fog facts for one end of a leg: history for the hour, and the forecast band if the time is covered."""
    ap = place.airport
    if ap is None:
        return EndFog(place.label, None, None, None, False, None)
    fog = fog_by_iata.get(ap.iata)
    point = point_at(fog.timeline, when) if fog is not None else None
    clim = climatology.get(ap.icao)
    if point is None:
        return EndFog(place.label, clim, None, None, ap.cat3, place.proxyNote)
    band, vis = point.band, point.visibilityM
    what = "Latest report" if point.freshness == "live" else "Forecast"
    if point.variation is not None and BAND_ORDER[point.variation.band] > BAND_ORDER[point.band]:
        band, vis = point.variation.band, point.variation.visibilityM  # count a TEMPO/PROB dip at that hour
        what = f"Forecast {point.variation.kind} group"
    return EndFog(place.label, clim, band, vis, ap.cat3, place.proxyNote, what)


def _spare(c: Connection) -> int | None:
    return c.bufferMinutes - c.neededMinutes if c.bufferMinutes is not None else None


def _headline(
    connections: Sequence[Connection],
    exposures: Sequence[LegExposure],
    legs: Sequence[Leg],
    statuses: Mapping[str, LegStatus],
) -> Headline:
    if connections:
        # The worst verdict; among equals, the one with the least to spare.
        worst = max(connections, key=lambda c: (VERDICT_RANK[c.verdict], -(_spare(c) or 0)))
        spare = _spare(worst)
        nxt = next(leg for leg in legs if leg.id == worst.toLegId)
        prev = next(leg for leg in legs if leg.id == worst.fromLegId)
        if worst.verdict == "risky" and spare is not None:
            text = f"Risky: {prev.number} leaves you {-spare} min short for {nxt.number}."
        elif worst.verdict == "risky":
            text = f"Risky: the connection to {nxt.number} cannot be made as booked."
        elif worst.verdict == "tight":
            text = f"Tight: {prev.number} can run only {spare} min late before {nxt.number} is at risk."
        else:
            text = f"Safe: {spare} min to spare between {prev.number} and {nxt.number}."
        return Headline(worst.verdict, text)
    if not exposures:
        return Headline("unknown", "No legs to assess.")
    broken = [s for s in statuses.values() if s.freshness == "live" and s.state in ("cancelled", "diverted")]
    if broken:
        leg = next(leg for leg in legs if leg.id == broken[0].legId)
        return Headline("risky", f"Risky: {leg.number} is {broken[0].state}.")
    if all(_knows_nothing(e.exposure) for e in exposures):
        return Headline("unknown", "No fog history or forecast for this trip; no connection to check.")
    score = max(e.exposure.score for e in exposures)
    verdict: Verdict = (
        "risky" if score >= SINGLE_LEG_RISKY_SCORE else "tight" if score >= SINGLE_LEG_TIGHT_SCORE else "safe"
    )
    return Headline(verdict, f"Fog exposure {score} of 100 for this trip; no connection to check.")


def _knows_nothing(e: FogExposure) -> bool:
    return (
        e.depHourPctBelow550 is None
        and e.arrHourPctBelow550 is None
        and not (e.forecastBandAtDep or e.forecastBandAtArr)
    )


def _fog_actions(
    legs: Sequence[Leg],
    exposures: Mapping[str, LegExposure],
    places: Mapping[str, tuple[Place, Place]],
    now: datetime,
) -> list[Action]:
    actions: list[Action] = []
    for leg in legs:
        exp = exposures[leg.id].exposure
        dep_place, arr_place = places[leg.id]
        for band, place, when, role in (
            (exp.forecastBandAtDep, dep_place, parse_iso(leg.scheduledDep), "departure"),
            (exp.forecastBandAtArr, arr_place, parse_iso(leg.scheduledArr), "arrival"),
        ):
            if band not in ("fog", "dense"):
                continue
            check = "your flight with the airline" if leg.mode == "flight" else "live running status"
            actions.append(
                Action(
                    id=f"fog:{leg.id}:{role}",
                    title=f"{band.capitalize()} expected at {place.label} around your {role} ({ist_hhmm(when)} IST)",
                    detail=(
                        f"The airport weather for that hour (latest report or forecast) puts visibility in the "
                        f"{band} band. "
                        f"Check {check} before you set out."
                    ),
                    deadline=to_ist_iso(when),
                    urgency=urgency_for(when, now),
                )
            )
    return actions


def _connection_actions(
    connections: Sequence[Connection], legs_by_id: Mapping[str, Leg], now: datetime
) -> list[Action]:
    actions: list[Action] = []
    for c in connections:
        nxt = legs_by_id[c.toLegId]
        dep = parse_iso(nxt.scheduledDep)
        if c.verdict == "risky":
            title = f"Your connection to {nxt.number} is at risk"
            detail = " ".join(c.arithmetic[-2:]) + " Look at the later options listed, and the rights below."
        elif c.verdict == "tight":
            title = f"Keep a backup for {nxt.number}"
            detail = " ".join(c.arithmetic[-2:])
        else:
            continue
        actions.append(
            Action(f"connection:{c.fromLegId}:{c.toLegId}", title, detail, to_ist_iso(dep), urgency_for(dep, now))
        )
    return actions


def _collect_sources(*groups: Sequence[SourceRef | None]) -> list[SourceRef]:
    seen: dict[str, SourceRef] = {}
    for group in groups:
        for s in group:
            if s is not None and s.id not in seen:
                seen[s.id] = s
    return list(seen.values())


def assess_trip(inputs: TripInputs) -> TripAssessment:
    legs = list(inputs.legs)
    legs_by_id = {leg.id: leg for leg in legs}

    places: dict[str, tuple[Place, Place]] = {}
    exposures: list[LegExposure] = []
    for leg in legs:
        dep_place = resolve_place(leg.from_, inputs.airports, inputs.stations)
        arr_place = resolve_place(leg.to, inputs.airports, inputs.stations)
        places[leg.id] = (dep_place, arr_place)
        dep_t, arr_t = parse_iso(leg.scheduledDep), parse_iso(leg.scheduledArr)
        exp = leg_exposure(
            leg.mode,
            dep_t,
            arr_t,
            end_fog(dep_place, dep_t, inputs.fog, inputs.climatology),
            end_fog(arr_place, arr_t, inputs.fog, inputs.climatology),
        )
        exposures.append(LegExposure(leg.id, exp))

    connections = [
        assess_connection(a, inputs.statuses.get(a.id), b, inputs.statuses.get(b.id), inputs.transfer_minutes)
        for a, b in pairwise(legs)
    ]
    contexts = [
        LegContext(
            leg=leg,
            status=inputs.statuses.get(leg.id),
            next_leg=legs[i + 1] if i + 1 < len(legs) else None,
            outgoing=connections[i] if i < len(connections) else None,
            incoming=connections[i - 1] if i > 0 else None,
        )
        for i, leg in enumerate(legs)
    ]
    rules_result = evaluate_rules(contexts, inputs.rules, inputs.now)
    actions = sort_actions(
        rules_result.actions
        + _connection_actions(connections, legs_by_id, inputs.now)
        + _fog_actions(legs, {e.legId: e for e in exposures}, places, inputs.now)
    )

    alternatives: list[PlanOption] = []
    for leg in legs:
        if leg.mode == "flight":
            alternatives.extend(inputs.alternatives_for(leg))

    touched = {p.airport.iata for pair in places.values() for p in pair if p.airport is not None}
    fog = [inputs.fog[i] for i in sorted(touched) if i in inputs.fog]
    clim_sources = [
        inputs.climatology[inputs.airports[i].icao].source
        for i in sorted(touched)
        if inputs.airports[i].icao in inputs.climatology
    ]
    statuses = [inputs.statuses[leg.id] for leg in legs if leg.id in inputs.statuses]
    cat3_sources = [
        p.airport.capabilitySource
        for leg in legs
        if leg.mode == "flight"
        for p in places[leg.id]
        if p.airport is not None and p.airport.cat3
    ]
    sources = _collect_sources(
        [f.source for f in fog],
        clim_sources,
        cat3_sources,
        list(inputs.alternative_sources) if alternatives else [],
        [s.source for s in statuses],
        [r.rule.source for r in rules_result.rights],
    )
    return TripAssessment(
        generatedAt=to_ist_iso(inputs.now),
        legs=legs,
        statuses=statuses,
        exposures=exposures,
        fog=fog,
        connections=connections,
        headline=_headline(connections, exposures, legs, inputs.statuses),
        actions=actions,
        rights=rules_result.rights,
        alternatives=alternatives,
        sources=sources,
    )
