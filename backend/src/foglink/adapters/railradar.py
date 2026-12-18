"""RailRadar live train status (https://api.railradar.in, spec at /openapi.json).

Budget: 500 calls a month, errors included. Each train run is fetched at most once every 10 minutes and the
adapter stops at MONTHLY_LIMIT, below the plan's cap. With no RAILRADAR_API_KEY it makes no call and returns the
schedule with a note.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

import httpx

from foglink.adapters.http import Budget, BudgetExhausted, SourceUnavailable, cached, env_int, json_object
from foglink.engine.contract import Lang, Leg, LegState, LegStatus, SourceRef
from foglink.engine.text import t
from foglink.engine.timeutil import IST, minutes_between, parse_iso, to_ist_iso
from foglink.store.base import Store

BASE_URL = "https://api.railradar.in/v1"
TRAIN_NUMBER_RE = re.compile(r"^\d{5}$")  # only this ever reaches the request path
CACHE_SECONDS = 600
# Raised without a code change through FOGLINK_RAILRADAR_MONTHLY / _DAILY (set by infra from CDK context).
MONTHLY_LIMIT = env_int("FOGLINK_RAILRADAR_MONTHLY", 450)
DAILY_LIMIT = env_int("FOGLINK_RAILRADAR_DAILY", 40)  # spread the month: one busy day cannot spend it all
# The same per-client counter as v2 (one share per visitor and day), so the same limit.
PER_CLIENT_DAILY = env_int("FOGLINK_RAILRADAR_PER_CLIENT", 20)
# A train this many minutes behind schedule or more is shown as "delayed".
DELAYED_FROM_MINUTES = 15

SOURCE = SourceRef(
    id="railradar",
    label="Train data: RailRadar (railradar.in), not affiliated with Indian Railways",
    url="https://railradar.in",
    freshness="live",
)


def schedule_status(leg: Leg, note: str) -> LegStatus:
    return LegStatus(
        legId=leg.id,
        freshness="schedule",
        state="unknown",
        delayMinutes=None,
        expectedDep=leg.scheduledDep,
        expectedArr=leg.scheduledArr,
        source=None,
        note=note,
    )


def _stop(route: list[dict[str, Any]], code: str) -> dict[str, Any] | None:
    for stop in sorted(route, key=lambda s: s.get("sequence", 0)):
        if str(stop.get("stationCode", "")).upper() == code.upper():
            return stop
    return None


def _shift(scheduled: str, delay: int | None) -> str:
    base = parse_iso(scheduled)
    return to_ist_iso(base + timedelta(minutes=delay or 0))


def status_from_live(leg: Leg, data: dict[str, Any], fetched_at: str, lang: Lang = "en") -> LegStatus:
    """Map a RailRadar `LiveTrainData` object onto the leg (its boarding and alighting stations)."""
    route = data.get("route") or []
    board, alight = _stop(route, leg.from_), _stop(route, leg.to)
    exceptions = [e.get("type") for e in (data.get("exceptions") or []) if e]
    live = bool(data.get("isLive")) and data.get("trackingMode") == "real-time"

    expected_dep = (board or {}).get("actualDeparture")
    if not expected_dep:
        expected_dep = _shift(leg.scheduledDep, (board or {}).get("delayDeparture"))
    expected_arr = (alight or {}).get("actualArrival")
    delay: int | None = (alight or {}).get("delayArrival")
    if delay is None:
        delay = (board or {}).get("delayDeparture", data.get("delayMinutes"))
    if not expected_arr:
        expected_arr = _shift(leg.scheduledArr, delay)

    state: LegState
    if data.get("status") == "cancelled" or "CANCELLED" in exceptions:
        state = "cancelled"
    elif "DIVERTED" in exceptions or (board or {}).get("status") == "diverted":
        state = "diverted"
    elif alight and alight.get("status") in ("departed", "at-station") and alight.get("provenance") == "observed":
        state = "arrived"
    elif board and board.get("status") == "departed":
        state = "departed"
    elif delay is not None and delay >= DELAYED_FROM_MINUTES:
        state = "delayed"
    elif live:
        state = "on-time"
    else:
        state = "unknown"

    notes = []
    if board is None or alight is None:
        notes.append(t(lang, "status.not_on_route", code=leg.from_ if board is None else leg.to))
    if not live:
        notes.append(t(lang, "status.no_live_position"))
    if exceptions:
        notes.append("; ".join(e.get("message", "") for e in data.get("exceptions") or [] if e))
    return LegStatus(
        legId=leg.id,
        freshness="live" if live else "schedule",
        state=state,
        delayMinutes=delay,
        expectedDep=to_ist_iso(parse_iso(expected_dep)),
        expectedArr=to_ist_iso(parse_iso(expected_arr)),
        source=SourceRef(SOURCE.id, SOURCE.label, SOURCE.url, "live" if live else "schedule", asOf=fetched_at),
        platformOrGate=(board or {}).get("platform") or None,
        note=" ".join(notes) or None,
    )


def journey_start_date(leg: Leg) -> str:
    """RailRadar wants the date the train left its source. Without the timetable, the boarding date is used;
    for a run that started the day before, the API answers 422 TRAIN_NOT_RUNNING, which is reported, not guessed."""
    return parse_iso(leg.scheduledDep).astimezone(IST).date().isoformat()


class RailRadar:
    def __init__(self, client: httpx.Client, store: Store, api_key: str | None) -> None:
        self._client, self._store, self._key = client, store, api_key or None
        self.budget = Budget(store, "railradar", MONTHLY_LIMIT, DAILY_LIMIT, PER_CLIENT_DAILY)

    @property
    def configured(self) -> bool:
        return self._key is not None

    def _fetch(self, number: str, start_date: str, client: str | None) -> dict[str, Any]:
        self.budget.spend(1, client)  # errors count against the RailRadar quota too
        try:
            response = self._client.get(
                f"{BASE_URL}/trains/{number}/live",
                params={"date": start_date},
                headers={"X-Api-Key": self._key or ""},
            )
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise SourceUnavailable(f"RailRadar unreachable: {type(e).__name__}") from e
        body = json_object(response, "RailRadar")
        if response.status_code != 200 or not body.get("success"):
            error = body.get("error")
            code = error.get("code", response.status_code) if isinstance(error, dict) else response.status_code
            raise SourceUnavailable(f"RailRadar answered {code} for train {number} on {start_date}")
        data: dict[str, Any] = body["data"]
        return data

    def status(self, leg: Leg, now: datetime, lang: Lang = "en", client: str | None = None) -> LegStatus:
        if not self.configured:
            return schedule_status(leg, t(lang, "status.no_train_key"))
        if not TRAIN_NUMBER_RE.fullmatch(leg.number):
            return schedule_status(leg, t(lang, "status.not_a_train_number", number=leg.number))
        if minutes_between(now, parse_iso(leg.scheduledDep)) > 2 * 24 * 60:
            return schedule_status(leg, t(lang, "status.train_too_early"))
        start = journey_start_date(leg)
        try:
            data, fetched_at = cached(
                self._store,
                "railradar-live",
                f"{leg.number}:{start}",
                CACHE_SECONDS,
                lambda: self._fetch(leg.number, start, client),
            )
        except BudgetExhausted:
            return schedule_status(leg, t(lang, "status.budget", source="RailRadar"))
        except SourceUnavailable as e:
            return schedule_status(leg, t(lang, "status.source_error_train", detail=str(e)[:200]))
        try:
            return status_from_live(leg, data, fetched_at, lang)
        except (ValueError, TypeError, KeyError, AttributeError):  # a malformed payload is the source's problem
            return schedule_status(leg, t(lang, "status.source_error_train", detail="unreadable answer"))
