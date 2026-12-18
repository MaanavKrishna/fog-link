"""Scheduled jobs. On AWS each runs as its own Lambda on an EventBridge Scheduler rate; locally run
`uv run python -m foglink.jobs weather` or `... pulse`.

- weather: refresh the airport reports and forecasts for FOGLINK_WEATHER_AIRPORTS (one call per endpoint for the set,
  at most every 5 minutes because of the cache), so API requests read a warm cache. Once an hour it also keeps an
  11-day report history for the fog model's airports (data/out/fog_model.json `modelAirports`).
- backfill: by hand after a deploy (also automatic inside `weather` when history is missing): the last 168 hours of
  reports for the fog model's airports, so the model can issue at the next 18:00 without waiting a week.
- pulse: take one adsb.fi snapshot for each airport in FOGLINK_PULSE_AIRPORTS (at most once a minute each), so the
  airport pulse fills even when nobody is looking.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any

from foglink.adapters.aviationweather import history_status, record_history
from foglink.adapters.http import SourceUnavailable
from foglink.service import Services, pulse_airports, services_from_env

DEFAULT_WEATHER_AIRPORTS = "DEL,LKO,JAI,ATQ,VNS,PAT,IXC,CCU,BLR"

log = logging.getLogger("foglink.jobs")
_services: Services | None = None


def _get_services() -> Services:
    global _services  # one per Lambda container, reused across invocations
    if _services is None:
        _services = services_from_env()
    return _services


def _airports(variable: str, default: str) -> list[str]:
    return [c.strip().upper() for c in os.environ.get(variable, default).split(",") if c.strip()]


def refresh_weather(services: Services) -> dict[str, Any]:
    airports = [services.airport(code) for code in _airports("FOGLINK_WEATHER_AIRPORTS", DEFAULT_WEATHER_AIRPORTS)]
    try:
        fog = services.fog(airports)
    except SourceUnavailable as e:
        return {"job": "weather", "ok": False, "error": str(e)}
    result: dict[str, Any] = {"job": "weather", "ok": True, "airports": [f.airport.iata for f in fog]}
    # The fog model needs 7 days of reports before its 18:00 issue; keep them for the airports it covers only.
    model = services.data.fog_model
    icaos = sorted(set((model or {}).get("modelAirports") or []))
    if icaos:
        try:
            result["historyRefreshed"] = len(record_history(services.weather, icaos, services.clock()))
        except SourceUnavailable as e:
            result["historyError"] = str(e)
    return result


def backfill_history(services: Services) -> dict[str, Any]:
    """One-off (and safe to re-run): load the last 168 hours of reports for the fog model's airports from
    aviationweather.gov, stored exactly as the weather job stores them. The weather job does the same on its own when
    an airport has no history, too little, or a gap."""
    model = services.data.fog_model
    icaos = sorted(set((model or {}).get("modelAirports") or []))
    if not icaos:
        return {"job": "backfill", "ok": True, "airports": [], "note": "no fog model shipped"}
    try:
        done = record_history(services.weather, icaos, services.clock(), force=True, backfill=True)
    except SourceUnavailable as e:
        return {"job": "backfill", "ok": False, "error": str(e)}
    status = {i: history_status(services.store, i) for i in done}
    return {"job": "backfill", "ok": True, "airports": done, "reports": {i: s["reports"] for i, s in status.items()}}


def poll_pulse(services: Services) -> dict[str, Any]:
    done, failed = [], []
    for code in pulse_airports():
        try:
            services.aircraft.poll(services.airport(code), services.clock())
            done.append(code)
        except SourceUnavailable:
            failed.append(code)
    return {"job": "pulse", "ok": not failed, "airports": done, "failed": failed}


def weather_handler(event: Any, context: Any) -> dict[str, Any]:
    """The scheduled weather refresh; invoked by hand with {"job": "backfill"} it runs the history backfill."""
    if isinstance(event, dict) and event.get("job") == "backfill":
        result = backfill_history(_get_services())
        log.info(json.dumps(result))
        return result
    result = refresh_weather(_get_services())
    log.info(json.dumps(result))
    return result


def pulse_handler(event: Any, context: Any) -> dict[str, Any]:
    result = poll_pulse(_get_services())
    log.info(json.dumps(result))
    return result


if __name__ == "__main__":
    job = sys.argv[1] if len(sys.argv) > 1 else ""
    runners = {"weather": refresh_weather, "pulse": poll_pulse, "backfill": backfill_history}
    if job not in runners:
        sys.exit("usage: python -m foglink.jobs weather|pulse|backfill")
    print(json.dumps(runners[job](services_from_env())))
