"""Which airport gives a stop its fog reading: the nearest one that reported in the last 3 hours, with range rules."""

from __future__ import annotations

from datetime import datetime, timedelta

from foglink.engine.contract import Airport, AirportFog, FogClimatology, FogDays, FogHour, SourceRef
from foglink.engine.timeutil import IST, to_ist_iso
from foglink.v2.routefog import FAR_LIMIT_KM, NEAR_KM, RECENT_REPORT_HOURS, StopPoint, describe, stop_fog

NOW = datetime(2026, 12, 19, 2, 0, tzinfo=IST)
SRC = SourceRef("noaa-awc", "x", "https://aviationweather.gov", "live")


def airport(iata: str, icao: str, lat: float, lon: float, city: str) -> Airport:
    return Airport(iata, icao, f"{city} Airport", city, lat, lon, False, "", SRC)


# A stop at (28.0, 79.0); airports placed due north at known distances (1 degree latitude is about 111 km).
STOP = StopPoint("XYZ", "Test Station", 28.0, 79.0, "l1", None)
NEAR_SILENT = airport("AAA", "VAAA", 28.09, 79.0, "Silent")  # about 10 km, has not reported for 5 h
NEAR_OK = airport("BBB", "VBBB", 28.36, 79.0, "Nearby")  # about 40 km, reported 20 min ago
FAR_OK = airport("CCC", "VCCC", 28.9, 79.0, "Farther")  # about 100 km, reported
TOO_FAR = airport("DDD", "VDDD", 29.5, 79.0, "Distant")  # about 167 km, reported


def report(a: Airport, minutes_ago: int, vis: int = 300) -> AirportFog:
    at = to_ist_iso(NOW - timedelta(minutes=minutes_ago))
    return AirportFog(a, at, vis, "fog", [], f"METAR {a.icao}", None, [], SourceRef("noaa-awc", "x", "u", "live"))


def clim(icao: str) -> FogClimatology:
    hours = [FogHour(h, 100, 40.0, 30.0, 10.0) for h in range(24)]
    return FogClimatology(icao, "10 Dec to 10 Feb", ["2025-26"], 100, FogDays(10, 5, 2), hours, SRC)


def test_nearest_recent_report_wins_over_a_silent_nearer_airport() -> None:
    fog = {"AAA": report(NEAR_SILENT, 5 * 60), "BBB": report(NEAR_OK, 20), "CCC": report(FAR_OK, 10)}
    s = stop_fog(STOP, [NEAR_SILENT, NEAR_OK, FAR_OK, TOO_FAR], fog, {}, NOW)
    assert s.airport is not None and s.airport.iata == "BBB" and s.distanceKm is not None and s.distanceKm < NEAR_KM
    assert s.caveats == [] and s.live is not None and s.live.visibilityM == 300


def test_between_near_and_far_limit_carries_the_caveat() -> None:
    s = stop_fog(STOP, [NEAR_SILENT, FAR_OK, TOO_FAR], {"CCC": report(FAR_OK, 10)}, {}, NOW)
    assert s.airport is not None and s.airport.iata == "CCC"
    assert s.distanceKm is not None and NEAR_KM < s.distanceKm <= FAR_LIMIT_KM and s.caveats == ["airport-far"]


def test_beyond_the_far_limit_no_reading_is_shown() -> None:
    s = stop_fog(STOP, [TOO_FAR], {"DDD": report(TOO_FAR, 10)}, {"VDDD": clim("VDDD")}, NOW)
    assert s.airport is None and s.live is None and s.caveats == ["no-fog-reading-near"]
    assert s.historyAirport is None and s.historicalPctBelow550 is None and s.method == "none"
    text = describe(s, "en").caveatTexts or []
    assert f"within {round(FAR_LIMIT_KM)} km" in text[0] and f"{round(RECENT_REPORT_HOURS)} hours" in text[0]


def test_history_airport_may_differ_from_the_live_one() -> None:
    fog = {"BBB": report(NEAR_OK, 20)}
    s = stop_fog(STOP, [NEAR_SILENT, NEAR_OK], fog, {"VAAA": clim("VAAA")}, NOW)
    assert s.airport is not None and s.airport.iata == "BBB"
    assert s.historyAirport is not None and s.historyAirport.iata == "AAA" and s.historicalPctBelow550 == 30.0
    d = describe(s, "en")
    assert d.airportText is not None and "Nearby airport" in d.airportText and "Silent airport" in d.airportText


def test_failed_fetch_never_claims_an_airport_was_silent() -> None:
    s = stop_fog(STOP, [NEAR_OK], {}, {}, NOW, fetched=False)
    assert s.caveats == ["weather-unavailable"]
