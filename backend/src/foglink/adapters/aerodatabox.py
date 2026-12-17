"""AeroDataBox airport board (FIDS) through RapidAPI, for flight status.

One board call covers a 12-hour local window and costs 2 units of a 400-unit monthly budget, so boards are cached
for 20 minutes and every flight is looked up inside a cached board; there is never a call per flight.
Live feeds in India exist only at Delhi, Mumbai and Bengaluru (AeroDataBox coverage map, Feb 2026); elsewhere the
board carries schedule data, which is labelled as such.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import httpx

from foglink.adapters.http import MonthlyBudget, SourceUnavailable, cached, json_object
from foglink.adapters.railradar import DELAYED_FROM_MINUTES, schedule_status
from foglink.engine.contract import Leg, LegState, LegStatus, SourceRef
from foglink.engine.timeutil import IST, minutes_between, parse_iso, to_ist_iso
from foglink.store.base import Store

HOST = "aerodatabox.p.rapidapi.com"
BOARD_CACHE_SECONDS = 20 * 60
UNITS_PER_BOARD = 2
MONTHLY_UNITS = 400
WINDOW_HOURS = 12

SOURCE = SourceRef(
    id="aerodatabox", label="Flight data by AeroDataBox", url="https://aerodatabox.com", freshness="live"
)

_STATE: dict[str, LegState] = {
    "Canceled": "cancelled",
    "CanceledUncertain": "cancelled",
    "Diverted": "diverted",
    "Departed": "departed",
    "EnRoute": "departed",
    "Approaching": "departed",
    "Arrived": "arrived",
    "Delayed": "delayed",
}


def normalise_flight_number(number: str) -> str:
    return "".join(number.upper().split()).replace("-", "")


def board_window(when: datetime) -> tuple[str, str]:
    """The fixed 12-hour local block containing `when` (00:00-11:59 or 12:00-23:59 IST), so boards are shared."""
    local = when.astimezone(IST)
    start = local.replace(hour=0 if local.hour < WINDOW_HOURS else WINDOW_HOURS, minute=0, second=0, microsecond=0)
    end = start + timedelta(hours=WINDOW_HOURS) - timedelta(minutes=1)
    return start.strftime("%Y-%m-%dT%H:%M"), end.strftime("%Y-%m-%dT%H:%M")


def _time(movement: dict[str, Any] | None, field: str) -> str | None:
    value = ((movement or {}).get(field) or {}).get("local")
    return to_ist_iso(parse_iso(value)) if value else None


def status_from_board(leg: Leg, flight: dict[str, Any], fetched_at: str) -> LegStatus:
    dep, arr = flight.get("departure"), flight.get("arrival")
    live = "Live" in ((dep or {}).get("quality") or [])
    sched_dep = _time(dep, "scheduledTime") or leg.scheduledDep
    expected_dep = _time(dep, "revisedTime") or sched_dep
    delay = minutes_between(parse_iso(sched_dep), parse_iso(expected_dep))
    expected_arr = _time(arr, "revisedTime") or _time(arr, "predictedTime")
    if expected_arr is None:
        expected_arr = to_ist_iso(parse_iso(leg.scheduledArr) + timedelta(minutes=max(delay, 0)))
    state = _STATE.get(str(flight.get("status")))
    if state is None:
        state = "delayed" if delay >= DELAYED_FROM_MINUTES else ("on-time" if live else "unknown")
    gate = " ".join(x for x in ((dep or {}).get("terminal"), (dep or {}).get("gate")) if x) or None
    return LegStatus(
        legId=leg.id,
        freshness="live" if live else "schedule",
        state=state,
        delayMinutes=delay,
        expectedDep=expected_dep,
        expectedArr=expected_arr,
        source=SourceRef(SOURCE.id, SOURCE.label, SOURCE.url, "live" if live else "schedule", asOf=fetched_at),
        platformOrGate=gate,
        note=None if live else "The airport board has schedule data only for this flight, not live updates.",
    )


class AeroDataBox:
    def __init__(self, client: httpx.Client, store: Store, api_key: str | None) -> None:
        self._client, self._store, self._key = client, store, api_key or None
        self.budget = MonthlyBudget(store, "aerodatabox", MONTHLY_UNITS)

    @property
    def configured(self) -> bool:
        return self._key is not None

    def _board(self, icao: str, start: str, end: str) -> list[dict[str, Any]]:
        self.budget.spend(UNITS_PER_BOARD)
        try:
            response = self._client.get(
                f"https://{HOST}/flights/airports/icao/{icao}/{start}/{end}",
                params={
                    "withLeg": "true",
                    "direction": "Departure",
                    "withCancelled": "true",
                    "withCodeshared": "false",
                    "withCargo": "false",
                    "withPrivate": "false",
                },
                headers={"X-RapidAPI-Key": self._key or "", "X-RapidAPI-Host": HOST},
            )
        except httpx.HTTPError as e:
            raise SourceUnavailable(f"AeroDataBox unreachable: {type(e).__name__}") from e
        if response.status_code == 204:
            return []
        if response.status_code != 200:
            raise SourceUnavailable(f"AeroDataBox answered {response.status_code} for the {icao} board")
        departures: list[dict[str, Any]] = json_object(response, "AeroDataBox").get("departures") or []
        return departures

    def status(self, leg: Leg, origin_icao: str | None, now: datetime) -> LegStatus:
        if not self.configured:
            return schedule_status(leg, "No live flight key configured; showing the schedule only.")
        if origin_icao is None:
            return schedule_status(leg, f"{leg.from_} is not a known airport; showing the schedule only.")
        dep = parse_iso(leg.scheduledDep)
        if dep - now > timedelta(hours=24):
            return schedule_status(leg, "The airport board is checked from 24 hours before departure.")
        if now - dep > timedelta(hours=12):
            return schedule_status(leg, "This flight left more than 12 hours ago; the board is no longer checked.")
        start, end = board_window(dep)
        try:
            board, fetched_at = cached(
                self._store,
                "adb-board",
                f"{origin_icao}:{start}",
                BOARD_CACHE_SECONDS,
                lambda: self._board(origin_icao, start, end),
            )
        except SourceUnavailable as e:
            return schedule_status(leg, f"{e}; showing the schedule only.")
        wanted = normalise_flight_number(leg.number)
        match = next((f for f in board if normalise_flight_number(str(f.get("number", ""))) == wanted), None)
        if match is None:
            return schedule_status(leg, f"{leg.number} is not on the {leg.from_} departures board for that window.")
        return status_from_board(leg, match, fetched_at)
