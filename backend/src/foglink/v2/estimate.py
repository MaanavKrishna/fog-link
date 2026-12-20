"""Train time estimates as ranges, in plain code.

Arrival (or departure) at the user's stop = scheduled time + live delay now + usual further loss between the train's
current stop and the user's stop (RailRadar's historical average delay per stop), as a range that widens when fog is
observed, forecast or usual at reporting airports near the remaining stops.

Every widening number below is our own estimate, not a measured figure; they are listed in the API output
(`JourneyAssessment.constants`) and will be replaced once our own track record calibrates them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from foglink.engine.timeutil import IST, parse_iso
from foglink.v2.model import Constant, Label

# ---- named estimates (minutes unless stated)
SPREAD_BASE_MINUTES = 10  # every estimate: the latest time is at least this much after the likely time
SPREAD_SHARE_OF_FURTHER_LOSS = 0.5  # the latest time adds half the usual further loss again
RECOVERY_SHARE = 0.5  # where history shows the train usually gains time, the earliest time takes half that gain
FOG_OBSERVED_WIDEN_PER_HOUR = 15  # remaining running hours near stops where fog is reported now
FOG_FORECAST_WIDEN_PER_HOUR = 10  # ... where the official forecast (TAF) has fog at the passing hour
FOG_USUAL_WIDEN_PER_HOUR = 5  # ... where fog below 550 m is usual at that hour (climatology)
USUAL_FOG_PCT = 30.0  # climatology share of reports below 550 m from which fog counts as "usual"
FOG_WIDEN_CAP_MINUTES = 120
PLATFORM_MARGIN_MINUTES = 20  # be on the platform this long before the earliest plausible departure
AIRPORT_MARGIN_MINUTES = 90  # be at the airport this long before a domestic departure (our assumption)
LATE_OVER_REFUND_MINUTES = 180  # IRCTC refund rules clause 6: 3 hours late at the boarding station

CONSTANTS: list[Constant] = [
    Constant("spread-base", SPREAD_BASE_MINUTES, "minutes", "Minimum gap between likely and latest time"),
    Constant("spread-share", SPREAD_SHARE_OF_FURTHER_LOSS, "factor", "Share of usual further loss added to latest"),
    Constant("recovery-share", RECOVERY_SHARE, "factor", "Share of a usual gain allowed in the earliest time"),
    Constant("fog-observed", FOG_OBSERVED_WIDEN_PER_HOUR, "minutes", "Widening per hour run near reported fog"),
    Constant("fog-forecast", FOG_FORECAST_WIDEN_PER_HOUR, "minutes", "Widening per hour run near forecast fog"),
    Constant("fog-usual", FOG_USUAL_WIDEN_PER_HOUR, "minutes", "Widening per hour run where fog is usual"),
    Constant("fog-usual-pct", USUAL_FOG_PCT, "factor", "Climatology percent below 550 m counted as usual fog"),
    Constant("fog-cap", FOG_WIDEN_CAP_MINUTES, "minutes", "Most the fog widening can add"),
    Constant("platform-margin", PLATFORM_MARGIN_MINUTES, "minutes", "On the platform before earliest departure"),
    Constant("airport-margin", AIRPORT_MARGIN_MINUTES, "minutes", "At the airport before a domestic departure"),
]


@dataclass(frozen=True)
class Halt:
    seq: int
    code: str
    name: str
    lat: float | None
    lon: float | None
    arr: datetime | None  # scheduled
    dep: datetime | None


@dataclass
class LiveRun:
    """What the live feed says about one run."""

    status: str  # running, not-started, completed, cancelled
    live: bool  # a live provider answered with a real-time position
    delay_now: int | None
    current_code: str | None
    current_name: str | None
    updated_at: str | None
    observed: dict[str, tuple[datetime | None, datetime | None]] = field(default_factory=dict)  # code -> (arr, dep)
    platforms: dict[str, str] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)  # halt codes in route order
    cancelled_codes: set[str] = field(default_factory=set)
    diverted: bool = False  # isDiverted or a DIVERTED exception
    partly_cancelled: bool = False  # a PARTIALLY_CANCELLED exception (route stops marked cancelled say where)
    rescheduled: bool = False  # a RESCHEDULED exception: the run leaves later than its timetable


@dataclass(frozen=True)
class StopEstimate:
    earliest: datetime
    likely: datetime
    latest: datetime
    label: Label
    live_delay: int | None  # minutes, when a live delay was used
    further_loss: int | None  # usual further loss used (may be negative: usual gain)
    history_delay: int | None  # usual delay at the stop, when no live delay was used
    fog_widen: int
    exact: bool  # already happened (observed)


def _at(start: date, hhmm: str | None, day: int | None) -> datetime | None:
    if not hhmm:
        return None
    h, m = (int(p) for p in hhmm.split(":")[:2])
    return datetime(start.year, start.month, start.day, h, m, tzinfo=IST) + timedelta(days=(day or 1) - 1)


def halts_from_schedule(data: dict[str, Any], start: date) -> list[Halt]:
    """Halting stops from `GET /trains/{n}` for the run that leaves its source on `start`."""
    out = []
    for r in sorted(data.get("route") or [], key=lambda r: r.get("sequence", 0)):
        if r.get("isHalt") is False:
            continue
        st = r.get("station") or {}
        out.append(
            Halt(
                seq=int(r.get("sequence", 0)),
                code=str(st.get("code", "")).upper(),
                name=str(st.get("name", "")),
                lat=st.get("lat"),
                lon=st.get("lng"),
                arr=_at(start, r.get("arrival"), r.get("arrivalDay")),
                dep=_at(start, r.get("departure"), r.get("departureDay")),
            )
        )
    return out


def start_date_for(halts_template: dict[str, Any], board_code: str, boarding_date: date) -> date | None:
    """The source departure date of the run that is at `board_code` on `boarding_date`."""
    for r in halts_template.get("route") or []:
        if str((r.get("station") or {}).get("code", "")).upper() == board_code.upper():
            day = r.get("departureDay") or r.get("arrivalDay") or 1
            return boarding_date - timedelta(days=int(day) - 1)
    return None


def live_run(data: dict[str, Any]) -> LiveRun:
    """Read `GET /trains/{n}/live`. Only observed actual times are taken as facts; RailRadar's own predictions are
    not used (our estimate is computed from the delay now and the delay history)."""
    current = data.get("currentLocation") or {}
    observed: dict[str, tuple[datetime | None, datetime | None]] = {}
    platforms: dict[str, str] = {}
    order: list[str] = []
    cancelled: set[str] = set()
    for r in sorted(data.get("route") or [], key=lambda r: r.get("sequence", 0)):
        if r.get("isHalt") is False:
            continue
        code = str(r.get("stationCode", "")).upper()
        order.append(code)
        if r.get("platform"):
            platforms[code] = str(r["platform"])
        if r.get("status") == "cancelled":
            cancelled.add(code)
        if r.get("provenance") == "observed" and r.get("status") in ("departed", "at-station"):
            arr = parse_iso(r["actualArrival"]) if r.get("actualArrival") else None
            dep = (
                parse_iso(r["actualDeparture"]) if r.get("actualDeparture") and r.get("status") == "departed" else None
            )
            observed[code] = (arr, dep)
    delay = current.get("delayMinutes", data.get("delayMinutes"))
    live = bool(data.get("isLive")) and data.get("trackingMode") == "real-time"
    status = str(data.get("status") or "unknown")
    kinds = {str((e or {}).get("type") or "").upper() for e in data.get("exceptions") or [] if isinstance(e, dict)}
    if "CANCELLED" in kinds:
        status = "cancelled"
    return LiveRun(
        status=status,
        live=live,
        delay_now=int(delay) if isinstance(delay, int | float) else None,
        current_code=str(current["stationCode"]).upper() if current.get("stationCode") else None,
        current_name=current.get("stationName"),
        updated_at=data.get("lastUpdatedAt"),
        observed=observed,
        platforms=platforms,
        order=order,
        cancelled_codes=cancelled,
        diverted=bool(data.get("isDiverted")) or "DIVERTED" in kinds,
        partly_cancelled="PARTIALLY_CANCELLED" in kinds,
        rescheduled="RESCHEDULED" in kinds,
    )


def delay_history(data: dict[str, Any]) -> dict[str, tuple[int, int]]:
    """Station code -> (usual arrival delay, usual departure delay) in minutes, from `GET /trains/{n}/delay`."""
    out: dict[str, tuple[int, int]] = {}
    for r in data.get("route") or []:
        code = str(r.get("stationCode", "")).upper()
        arr = r.get("arrivalDelayMinutes", r.get("delayArrival"))
        dep = r.get("departureDelayMinutes", r.get("delayDeparture"))
        if code and isinstance(arr, int | float) and isinstance(dep, int | float):
            out[code] = (int(arr), int(dep))
    return out


def fog_widen_minutes(hours: float, worst: str | None) -> int:
    """Widening for `hours` of remaining running past stops whose worst fog evidence is `worst`."""
    rate = {"observed": FOG_OBSERVED_WIDEN_PER_HOUR, "forecast": FOG_FORECAST_WIDEN_PER_HOUR}.get(
        worst or "", FOG_USUAL_WIDEN_PER_HOUR if worst == "usual" else 0
    )
    return min(FOG_WIDEN_CAP_MINUTES, round(max(0.0, hours) * rate))


def estimate_stop(
    halt: Halt,
    which: str,  # "arr" or "dep"
    run: LiveRun | None,
    history: dict[str, tuple[int, int]],
    fog_widen: int,
) -> StopEstimate | None:
    """The time the train arrives at (or leaves) `halt`, as a range. None when there is no scheduled time."""
    sched = halt.arr if which == "arr" else halt.dep
    if sched is None:
        sched = halt.dep if which == "arr" else halt.arr
    if sched is None:
        return None
    if run is not None and halt.code in run.observed:
        a, d = run.observed[halt.code]
        fact = a if which == "arr" else d
        if fact is not None:
            return StopEstimate(fact, fact, fact, "live", None, None, None, 0, True)
    hist_here = history.get(halt.code)
    hist_value = (hist_here[0] if which == "arr" else hist_here[1]) if hist_here else None

    if run is not None and run.live and run.status == "running" and run.delay_now is not None:
        live_delay = run.delay_now
        cur = history.get(run.current_code or "")
        further = (hist_value - cur[1]) if (hist_value is not None and cur is not None) else None
        gain = min(0, further or 0)
        loss = max(0, further or 0)
        likely = sched + timedelta(minutes=live_delay + loss)
        earliest = sched + timedelta(minutes=live_delay + round(RECOVERY_SHARE * gain))
        spread = SPREAD_BASE_MINUTES + round(SPREAD_SHARE_OF_FURTHER_LOSS * loss)
        latest = likely + timedelta(minutes=spread + fog_widen)
        label: Label = "estimate"
        used_live: int | None = live_delay
        hist_used = None
    else:
        hd = max(0, hist_value or 0)
        likely = sched + timedelta(minutes=hd)
        earliest = sched
        latest = likely + timedelta(minutes=SPREAD_BASE_MINUTES + round(SPREAD_SHARE_OF_FURTHER_LOSS * hd) + fog_widen)
        label = "history" if hist_value is not None else "schedule"
        used_live, further, hist_used = None, None, hist_value
    if which == "dep":
        earliest = max(earliest, sched)  # a train does not leave before its scheduled time
    earliest = min(earliest, likely)
    return StopEstimate(earliest, likely, latest, label, used_live, further, hist_used, fog_widen, False)
