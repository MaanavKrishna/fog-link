"""Fog along a route: for each stop, the nearest reporting airport, how far it is, its live report, the official
forecast for the hour the train passes, and the historical odds for that hour, with the method in use said plainly.

A station far from any reporting airport, or near one that has not reported recently, is labelled so instead of
borrowing the airport's weather as if it were the station's.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from foglink.engine.contract import Airport, AirportFog, FogBand, FogClimatology, Lang, SourceRef, Station
from foglink.engine.timeutil import IST, parse_iso, to_ist_iso
from foglink.v2.estimate import USUAL_FOG_PCT
from foglink.v2.model import AirportRef, ForecastFog, LiveFog, ReasonCode, RouteFogStop, TimeRange
from foglink.v2.text import t

FAR_KM = 75.0  # beyond this an airport's report says little about the station's fog (same as the data pipeline)
STALE_REPORT_HOURS = 3.0  # no report this recent: the airport "reports rarely" for our purpose
LIVE_WINDOW_MINUTES = 90  # a report counts for a passing time this close to it
# Airports that report every 30 minutes (checked on aviationweather.gov, 18 Dec 2026; plan notes).
HALF_HOURLY = {"VIDP", "VILK", "VIAR", "VIJP", "VEPT", "VECC", "VEGT", "VEBS", "VERP", "VEBN", "VERC"}
FOGGY: set[FogBand] = {"fog", "dense"}


@dataclass(frozen=True)
class StopPoint:
    code: str
    name: str
    lat: float | None
    lon: float | None
    leg_id: str
    pass_at: TimeRange | None


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearest_airport(lat: float, lon: float, airports: Sequence[Airport]) -> tuple[Airport, float] | None:
    best: tuple[Airport, float] | None = None
    for a in airports:
        d = km(lat, lon, a.lat, a.lon)
        if best is None or d < best[1]:
            best = (a, d)
    return best


def _hour_ist(value: datetime) -> int:
    return value.astimezone(IST).hour


CADENCE = {"half-hourly": "30min", "hourly": "hourly", "sparse": "patchy"}
MODEL_FOG_LIKELY = 0.5  # our threshold: a model probability this high counts as forecast fog for widening


def stop_fog(
    stop: StopPoint,
    airports: Sequence[Airport],
    fog: Mapping[str, AirportFog],
    climatology: Mapping[str, FogClimatology],
    now: datetime,
    stations: Mapping[str, Station] | None = None,
) -> RouteFogStop:
    if stop.lat is None or stop.lon is None:
        return RouteFogStop(
            stop.code, stop.leg_id, stop.pass_at, None, None, "unknown", None, None, None, "none", [], [], stop.name
        )
    station = (stations or {}).get(stop.code)
    measured = station.fogAirport if station is not None else None
    found = nearest_airport(stop.lat, stop.lon, airports)
    if measured is not None:
        # The data pipeline's nearest airport that actually reports, with its measured cadence.
        chosen = next((a for a in airports if a.icao == measured.icao), None)
        if chosen is not None:
            found = (chosen, measured.distanceKm)
    if found is None:
        return RouteFogStop(
            stop.code, stop.leg_id, stop.pass_at, None, None, "unknown", None, None, None, "none", [], [], stop.name
        )
    airport, dist = found
    caveats: list[ReasonCode] = []
    far = (
        station.fogAirportDistant
        if (measured is not None and station is not None and station.fogAirportDistant is not None)
        else dist > FAR_KM
    )
    if far:
        caveats.append("airport-far")
    af = fog.get(airport.iata)
    when = parse_iso(stop.pass_at.likely) if stop.pass_at else now
    sources: list[SourceRef] = []

    live: LiveFog | None = None
    if af is not None and af.observedAt:
        observed = parse_iso(af.observedAt)
        if now - observed > timedelta(hours=STALE_REPORT_HOURS):
            caveats.append("airport-reports-rarely")
        live = LiveFog(af.visibilityM if af.source.freshness == "live" else None, af.band, af.observedAt)
        if af.source.freshness != "live":
            live = None
    elif af is not None:
        caveats.append("airport-reports-rarely")

    forecast: ForecastFog | None = None
    if af is not None:
        for point in af.timeline:
            start = parse_iso(point.time)
            if point.freshness == "forecast" and start <= when < start + timedelta(hours=1):
                band = point.band
                vis = point.visibilityM
                if point.variation is not None and _worse(point.variation.band, band):
                    band, vis = point.variation.band, point.variation.visibilityM
                forecast = ForecastFog(vis, band, to_ist_iso(start))
                break
        sources.append(af.source)

    clim = climatology.get(airport.icao)
    pct: float | None = None
    if clim is not None:
        for h in clim.byHour:
            if h.hourIST == _hour_ist(when):
                pct = h.pctBelow550
        sources.append(clim.source)

    method: str
    if live is not None and abs((when - parse_iso(live.observedAt)).total_seconds()) <= LIVE_WINDOW_MINUTES * 60:
        method = "live"
    elif forecast is not None:
        method = "forecast"
    elif pct is not None:
        method = "climatology"
    else:
        method = "none"
    return RouteFogStop(
        code=stop.code,
        legId=stop.leg_id,
        passAt=stop.pass_at,
        airport=AirportRef(airport.iata, airport.icao, airport.name, airport.city),
        distanceKm=round(dist, 1),
        reportsEvery=CADENCE.get(measured.cadence, "unknown")
        if measured is not None
        else ("30min" if airport.icao in HALF_HOURLY else "unknown"),  # type: ignore[arg-type]
        live=live,
        forecast=forecast,
        historicalPctBelow550=pct,
        method=method,  # type: ignore[arg-type]
        caveats=caveats,
        sources=_unique(sources),
        name=stop.name,
    )


def evidence(stop: RouteFogStop) -> str | None:
    """The fog evidence used to widen estimates near this stop: observed, forecast, usual, or None.
    A far airport's report counts as no better than usual fog."""
    far = "airport-far" in stop.caveats
    if stop.method == "live" and stop.live is not None and stop.live.band in FOGGY:
        return "usual" if far else "observed"
    if stop.method in ("live", "forecast") and stop.forecast is not None and stop.forecast.band in FOGGY:
        return "usual" if far else "forecast"
    p = stop.fogProbability
    if p is not None and p.method == "model" and p.probability >= MODEL_FOG_LIKELY:
        return "usual" if far else "forecast"
    if stop.historicalPctBelow550 is not None and stop.historicalPctBelow550 >= USUAL_FOG_PCT:
        return "usual"
    return None


ORDER = {"observed": 3, "forecast": 2, "usual": 1}


def worst(stops: Sequence[RouteFogStop]) -> tuple[str | None, float]:
    """Worst evidence among stops, and the share of stops with any evidence."""
    found = [e for e in (evidence(s) for s in stops) if e]
    if not found:
        return None, 0.0
    return max(found, key=lambda e: ORDER[e]), len(found) / len(stops)


def _worse(a: FogBand, b: FogBand) -> bool:
    rank = {"clear": 0, "mist": 1, "fog": 2, "dense": 3}
    return rank[a] > rank[b]


def _unique(sources: list[SourceRef]) -> list[SourceRef]:
    seen: set[str] = set()
    out = []
    for s in sources:
        if s.id not in seen:
            seen.add(s.id)
            out.append(s)
    return out


def describe(stop: RouteFogStop, lang: Lang) -> RouteFogStop:
    """Sentences the app can show as they are: where the fog figure comes from, and one per caveat."""
    if stop.airport is not None and stop.distanceKm is not None:
        city = stop.airport.city or stop.airport.name.removesuffix(" Airport").removesuffix(" International")
        stop.airportText = t(lang, "rf.airport", city=city, km=round(stop.distanceKm))
    stop.caveatTexts = [t(lang, f"rf.{c}") for c in stop.caveats]
    return stop


def supersede(stop: RouteFogStop, lang: Lang) -> RouteFogStop:
    """Plain rule: the official forecast (TAF) for the passing hour, or the airport's own report at that time, wins
    over odds when it says fog below 550 m. The odds stay in the response for reference, marked `supersededBy`, and
    their `text` says why; the app shows the forecast or report instead of the number."""
    fp = stop.fogProbability
    if fp is None:
        return stop
    if stop.method == "live" and stop.live is not None and stop.live.band in FOGGY:
        vis = t(lang, "rf.vis", m=stop.live.visibilityM) if stop.live.visibilityM is not None else ""
        stop.fogProbability = replace(fp, supersededBy="live", text=t(lang, "rf.superseded.live", vis=vis))
    elif stop.method in ("live", "forecast") and stop.forecast is not None and stop.forecast.band in FOGGY:
        vis = t(lang, "rf.vis", m=stop.forecast.visibilityM) if stop.forecast.visibilityM is not None else ""
        stop.fogProbability = replace(fp, supersededBy="forecast", text=t(lang, "rf.superseded.forecast", vis=vis))
    return stop
