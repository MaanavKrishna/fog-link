"""Whole-trip assessment: leave-home time, per-leg ranges, handovers, fog along the route, and the one best move.
Plain code throughout; every number carries a label and a source."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from foglink.adapters.http import BudgetExhausted, SourceUnavailable, next_reset
from foglink.adapters.railradar_v2 import SOURCE as RR_SOURCE
from foglink.adapters.railradar_v2 import RailRadarData
from foglink.data import DataSet
from foglink.engine.contract import Airport, AirportFog, Lang, Leg, LegStatus, SourceRef
from foglink.engine.lookup import lookup_flight
from foglink.engine.metar_fields import parse_fields
from foglink.engine.timeutil import IST, ist_hhmm, parse_iso, to_ist_iso, utc_now
from foglink.store.base import Store
from foglink.v2 import estimate as est
from foglink.v2 import fogprob, track
from foglink.v2 import options as options_mod
from foglink.v2 import risks as risks_mod
from foglink.v2 import trips as trips_mod
from foglink.v2 import verdict as verdict_mod
from foglink.v2.airport_names import airport_city
from foglink.v2.flightfacts import flight_facts
from foglink.v2.model import (
    Alternatives,
    AppointmentLegInput,
    Constant,
    CurrentStop,
    EstimateInput,
    FlightLegInput,
    FogProbability,
    GroundLegInput,
    Handover,
    HandoverRef,
    Journey,
    JourneyAssessment,
    JourneyLeg,
    Label,
    LeaveHome,
    LegEstimate,
    LegHistory,
    LegProblem,
    MinutesRange,
    Move,
    MoveCheck,
    OptionNote,
    ReasonCode,
    ReceiverSummary,
    Risk,
    RouteFogStop,
    Spoken,
    SuggestedStation,
    Temperature,
    TemperatureNote,
    TimeRange,
    TrainAlternative,
    TrainLegInput,
    TrainRoute,
    TripOption,
    TripSummary,
    Verdict,
    WaitAvoided,
    WeakestLink,
)
from foglink.v2.moves import Facts, choose
from foglink.v2.routefog import (
    FAR_LIMIT_KM,
    NEAR_KM,
    RECENT_REPORT_HOURS,
    StopPoint,
    candidate_airports,
    describe,
    km,
    stop_fog,
    supersede,
    worst,
)
from foglink.v2.search import remember_trains
from foglink.v2.stations import nearby_on_route
from foglink.v2.text import duration, t

_LOG = logging.getLogger("foglink.v2.assess")
STATION_SOURCE_IDS = ("osm", "datameet-railways")
TRAIN_CHANGE_MINUTES = 30  # train to train at the same station (as v1 TRANSFER_DEFAULTS)
TIGHT_MARGIN_MINUTES = 15  # a handover with less than this to spare in the worst case is tight
FLIGHT_CONNECTION_MINUTES = 45  # flight to flight at the same airport, domestic (our assumption, label estimate)
CITY_TRANSFER_MINUTES = 45  # between two different stations or airports in one city (our assumption, label estimate)
CITY_TRANSFER_MAX_KM = 40.0  # an arrival and the next departure this close but at different places: same city
ROUTE_FOG_CONSTANTS = [
    Constant("fog-near-km", NEAR_KM, "km", "An airport's report this close is used as the station's fog reading"),
    Constant("fog-far-limit-km", FAR_LIMIT_KM, "km", "Beyond this no airport's report or history is shown"),
    Constant("fog-recent-hours", RECENT_REPORT_HOURS, "hours", "The reading airport must have reported this recently"),
    Constant("flight-connection", FLIGHT_CONNECTION_MINUTES, "minutes", "Changing flights at the same airport"),
    Constant("city-transfer", CITY_TRANSFER_MINUTES, "minutes", "Getting between two places in one city"),
    Constant("tight-margin", TIGHT_MARGIN_MINUTES, "minutes", "Less than this to spare in the worst case is tight"),
]
SPEAK_TTL_SECONDS = 2 * 24 * 3600
LIVE_WINDOW_DAYS = (-2, 1)  # RailRadar has a live run from two days back to tomorrow


@dataclass
class Deps:
    data: DataSet
    store: Store
    rail: RailRadarData
    fog: Callable[[Sequence[Airport]], list[AirportFog]]
    flight_status: Callable[[Leg, datetime, Lang], LegStatus]
    clock: Callable[[], datetime]
    client: str | None = None
    fog_model: Callable[[], fogprob.FogModel | None] | None = None
    # time.monotonic() after which no more RailRadar reads start (the API Lambda answers within 25 s; one outside
    # call can take up to 11 s). Legs not read in time use the timetable, labelled.
    deadline: float | None = None

    def time_left(self) -> bool:
        return self.deadline is None or time.monotonic() < self.deadline


@dataclass
class TrainWork:
    leg: TrainLegInput
    halts: list[est.Halt]
    board: est.Halt | None
    alight: est.Halt | None
    run: est.LiveRun | None
    history: dict[str, tuple[int, int]]
    name: str | None
    schedule_label: str  # "live" when RailRadar answered, "schedule" for the bundled timetable
    notes: list[str]
    live_fetched_at: str | None = None
    problem: tuple[str, dict[str, str]] | None = None  # why this leg cannot be timed (reason code, details)
    now: datetime = field(default_factory=utc_now)
    limit_reset: str | None = None  # when a spent allowance opens again (the live read was refused)
    station_name: Callable[[str, Lang], str] | None = None


def _rng(e: est.StopEstimate) -> TimeRange:
    return TimeRange(to_ist_iso(e.earliest), to_ist_iso(e.likely), to_ist_iso(e.latest), e.label)


def _shift(r: TimeRange, minutes: int, label: str | None = None) -> TimeRange:
    d = timedelta(minutes=minutes)
    return TimeRange(
        to_ist_iso(parse_iso(r.earliest) + d),
        to_ist_iso(parse_iso(r.likely) + d),
        to_ist_iso(parse_iso(r.latest) + d),
        label or r.label,  # type: ignore[arg-type]
    )


# ---------- trains ----------


def _halts_from_timetable(deps: Deps, number: str, start: date) -> tuple[list[est.Halt], str | None]:
    tt = deps.data.trains.get(number)
    if tt is None:
        return [], None
    stations = deps.data.stations
    route = []
    for i, s in enumerate(tt.stops, start=1):
        arr_day = s.day - 1 if (s.arr and s.dep and s.arr > s.dep) else s.day
        route.append(
            {
                "sequence": i,
                "station": {
                    "code": s.code,
                    "name": s.name or s.code,
                    "lat": stations[s.code].lat if s.code in stations else None,
                    "lng": stations[s.code].lon if s.code in stations else None,
                },
                "arrival": s.arr,
                "departure": s.dep,
                "arrivalDay": arr_day,
                "departureDay": s.day,
            }
        )
    return est.halts_from_schedule({"route": route}, start), tt.name


DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _source_problem(e: Exception) -> tuple[str, dict[str, str]]:
    """Why a RailRadar read failed, as a reason code (and when a spent allowance opens again)."""
    if isinstance(e, BudgetExhausted):
        return "train-data-limit", {"resetsAt": to_ist_iso(next_reset(e.scope))}
    text = str(e)
    if isinstance(e, ValueError) or "TRAIN_NOT_FOUND" in text or "answered 404" in text:
        return "train-not-found", {}
    return "source-down", {}


def _train_work(deps: Deps, leg: TrainLegInput, now: datetime) -> TrainWork:
    notes: list[str] = []
    boarding = date.fromisoformat(leg.date)
    schedule: dict[str, Any] | None = None
    limit_reset: str | None = None
    problem: tuple[str, dict[str, str]] | None = None
    if deps.rail.configured and not deps.time_left():
        notes.append("out-of-time")
    if deps.rail.configured and deps.time_left():
        try:
            schedule, _ = deps.rail.schedule(leg.number, deps.client)
        except (SourceUnavailable, ValueError) as e:
            notes.append(str(e)[:160])
            problem = _source_problem(e)
            if isinstance(e, BudgetExhausted):
                notes.append("live-limit")
                limit_reset = to_ist_iso(next_reset(e.scope))
    halts: list[est.Halt] = []
    name: str | None = None
    label = "schedule"
    start = boarding
    if schedule:
        found = est.start_date_for(schedule, leg.from_, boarding)
        start = found or boarding
        halts = est.halts_from_schedule(schedule, start)
        name = (schedule.get("train") or {}).get("name")
        label = "live"
        train = schedule.get("train") or {}
        remember_trains(
            deps.store,
            [
                {
                    "number": leg.number,
                    "name": name or "",
                    "from": (train.get("source") or {}).get("code"),
                    "to": (train.get("destination") or {}).get("code"),
                }
            ],
        )
        run_days = [str(d).lower()[:3] for d in (schedule.get("train") or {}).get("runDays") or []]
        if found is not None and run_days and DAY_NAMES[start.weekday()] not in run_days:
            problem = ("train-does-not-run-that-day", {"runDays": ",".join(run_days)})
    else:
        tt = deps.data.trains.get(leg.number)
        if tt is not None:
            day = next((s.day for s in tt.stops if s.code == leg.from_), 1)
            start = boarding - timedelta(days=day - 1)
        halts, name = _halts_from_timetable(deps, leg.number, start)
        if halts:
            label = "timetable"  # the bundled timetable, not live: said in the leg's inputs
            problem = None
    board = next((h for h in halts if h.code == leg.from_.upper()), None)
    alight = next((h for h in halts if h.code == leg.to.upper()), None)
    if halts and problem is None:
        codes = [h.code for h in halts]
        if board is not None and alight is not None and codes.index(board.code) > codes.index(alight.code):
            problem = ("train-does-not-run-this-way", {"from": halts[0].code, "to": halts[-1].code})
            board = alight = None
        elif board is None or alight is None:
            detail = {"from": halts[0].code, "to": halts[-1].code}
            route = [(h.code, h.lat, h.lon) for h in halts]
            stations = deps.data.stations
            if board is None and (code := nearby_on_route(leg.from_, route, stations)):
                detail["suggestFrom"] = code
            if alight is None and (code := nearby_on_route(leg.to, route, stations)):
                detail["suggestTo"] = code
            sf = detail.get("suggestFrom", leg.from_)
            st = detail.get("suggestTo", leg.to)
            if sf in codes and st in codes and codes.index(sf) >= codes.index(st):
                detail.pop("suggestFrom", None)
                detail.pop("suggestTo", None)  # the nearby stations would run the wrong way: no suggestion
            problem = ("station-not-on-route", detail)

    run: est.LiveRun | None = None
    history: dict[str, tuple[int, int]] = {}
    fetched: str | None = None
    today = now.astimezone(IST).date()
    if deps.rail.configured and board is not None and alight is not None and problem is None and deps.time_left():
        if LIVE_WINDOW_DAYS[0] <= (start - today).days <= LIVE_WINDOW_DAYS[1]:
            try:
                live, fetched = deps.rail.live(leg.number, start.isoformat(), deps.client)
                run = est.live_run(live)
            except (SourceUnavailable, ValueError) as e:
                notes.append(str(e)[:160])
                if isinstance(e, BudgetExhausted):
                    notes.append("live-limit")
                    limit_reset = to_ist_iso(next_reset(e.scope))
        # The delay history (usual further loss) is shared for 12 hours by every visitor; on the last call of a
        # visitor's allowance the live read matters more, so the history is skipped then.
        delay_key = deps.rail.delay_read(leg.number)
        skip = not deps.rail.is_cached(delay_key[0], delay_key[1]) and deps.rail.remaining(deps.client) < 1
        try:
            if not deps.time_left() or skip:
                raise SourceUnavailable("delay history not read")
            hist, _ = deps.rail.delay_history(leg.number, deps.client)
            history = est.delay_history(hist)
        except (SourceUnavailable, ValueError) as e:
            notes.append(str(e)[:160])
    work = TrainWork(leg, halts, board, alight, run, history, name, label, notes, fetched)
    work.now = now
    work.limit_reset = limit_reset
    work.station_name = _station_namer(deps, halts)
    work.problem = problem if (board is None or alight is None or problem is not None) else None
    if work.problem is None and (board is None or alight is None):
        # Nothing read and no timetable: without a key (or out of time) we cannot say the train does not exist.
        work.problem = ("train-not-found", {}) if deps.rail.configured and schedule is not None else ("source-down", {})
    return work


def _station_namer(deps: Deps, halts: list[est.Halt]) -> Callable[[str, Lang], str]:
    on_route = {h.code: h.name for h in halts if h.name}

    def name(code: str, lang: Lang) -> str:
        st = deps.data.stations.get(code)
        if lang == "hi" and st is not None and st.nameHi:
            return st.nameHi
        if st is not None:
            return st.name
        return on_route.get(code, code)

    return name


def _problem_text(w: TrainWork, lang: Lang) -> str:
    assert w.problem is not None
    code, detail = w.problem
    number = w.leg.number
    name = w.station_name or (lambda c, _lang: c)
    if code == "station-not-on-route" and ("suggestFrom" in detail or "suggestTo" in detail):
        parts = []
        if "suggestFrom" in detail:
            parts.append(
                t(
                    lang,
                    "cant.suggest-from",
                    number=number,
                    sug=name(detail["suggestFrom"], lang),
                    asked=name(w.leg.from_, lang),
                )
            )
        if "suggestTo" in detail:
            parts.append(
                t(
                    lang,
                    "cant.suggest-to",
                    number=number,
                    sug=name(detail["suggestTo"], lang),
                    asked=name(w.leg.to, lang),
                )
            )
        return " ".join(parts)
    if code == "train-data-limit":
        return t(lang, "cant.train-data-limit", number=number, reset=detail.get("resetsAt", "")[11:16])
    if code in ("train-does-not-run-this-way", "station-not-on-route"):
        a = next((h.name for h in w.halts if h.code == detail.get("from")), detail.get("from", ""))
        b = next((h.name for h in w.halts if h.code == detail.get("to")), detail.get("to", ""))
        return t(lang, f"cant.{code}", number=number, a=a, b=b, frm=name(w.leg.from_, lang), to=name(w.leg.to, lang))
    if code == "train-does-not-run-that-day":
        return t(
            lang, "cant.train-does-not-run-that-day", number=number, date=w.leg.date, days=detail.get("runDays", "")
        )
    return t(lang, f"cant.{code}", number=number)


def _problem(w: TrainWork, lang: Lang) -> LegProblem:
    code, detail = w.problem or ("train-not-found", {})
    route = None
    if "from" in detail and "to" in detail:
        route = TrainRoute(detail["from"], detail["to"])
    suggestions = []
    for role, key in (("from", "suggestFrom"), ("to", "suggestTo")):
        if key in detail:
            c = detail[key]
            st = w.station_name or (lambda x, _lang: x)
            hi = st(c, "hi")
            suggestions.append(SuggestedStation(c, st(c, "en"), role, nameHi=hi if hi != st(c, "en") else None))  # type: ignore[arg-type]
    return LegProblem(
        code,  # type: ignore[arg-type]
        _problem_text(w, lang),
        detail.get("resetsAt"),
        route,
        suggestedStation=suggestions[0] if suggestions else None,
        suggestedStations=suggestions or None,
    )


def _cannot_assess(w: TrainWork, lang: Lang) -> Move:
    code = (w.problem or ("train-not-found", {}))[0]
    return Move(
        kind="cannot-assess",
        rank=1,
        reasonCode=code,  # type: ignore[arg-type]
        text=_problem_text(w, lang) + " " + t(lang, "cant.no-leave-time"),
        legId=w.leg.id,
    )


def _passed(run: est.LiveRun | None, code: str) -> bool:
    if run is None or run.current_code is None or code not in run.order or run.current_code not in run.order:
        return False
    return run.order.index(code) < run.order.index(run.current_code) or code in run.observed


def _segment(w: TrainWork, upto: est.Halt) -> list[est.Halt]:
    """Halts after the train's current position (or the boarding stop) up to `upto`."""
    start_code = (
        w.run.current_code if (w.run and w.run.live and w.run.current_code) else (w.board.code if w.board else "")
    )
    codes = [h.code for h in w.halts]
    i0 = codes.index(start_code) if start_code in codes else 0
    i1 = codes.index(upto.code)
    return w.halts[i0 + 1 : i1 + 1] if i1 > i0 else []


def _fog_widen(w: TrainWork, target: est.Halt, fog_by_code: dict[str, RouteFogStop]) -> tuple[int, str | None]:
    seg = _segment(w, target)
    stops = [fog_by_code[h.code] for h in seg if h.code in fog_by_code]
    kind, share = worst(stops)
    if not seg or kind is None:
        return 0, None
    first = seg[0].arr or seg[0].dep
    last = target.arr or target.dep
    hours = ((last - first).total_seconds() / 3600 if first and last else 0.0) * share
    return est.fog_widen_minutes(hours, kind), kind


def _train_inputs(
    w: TrainWork, target: est.Halt, e: est.StopEstimate, lang: Lang, fog_kind: str | None
) -> list[EstimateInput]:
    src = replace(RR_SOURCE, freshness="live") if w.schedule_label == "live" else None
    sched = target.arr or target.dep
    out = [
        EstimateInput(
            "schedule",
            0,
            "on-time-so-far",
            t(lang, "in.schedule", time=ist_hhmm(sched)) if sched else "",
            "schedule",
            src,
        )
    ]
    if e.exact:
        out.append(
            EstimateInput(
                "live-delay", None, "on-time-so-far", t(lang, "in.observed", time=ist_hhmm(e.likely)), "live", src
            )
        )
        return out
    if e.live_delay is not None and w.run is not None:
        place = w.run.current_name or w.run.current_code or ""
        key = "in.live" if e.live_delay > 0 else "in.live_ontime"
        reason: ReasonCode = "running-late" if e.live_delay >= 15 else "on-time-so-far"
        out.append(
            EstimateInput(
                "live-delay", e.live_delay, reason, t(lang, key, minutes=e.live_delay, place=place), "live", src
            )
        )
        if e.further_loss is not None:
            key = "in.further_loss" if e.further_loss >= 0 else "in.further_gain"
            out.append(
                EstimateInput(
                    "usual-further-loss",
                    max(0, e.further_loss),
                    "usual-further-loss",
                    t(lang, key, minutes=abs(e.further_loss), stop=target.name or target.code),
                    "history",
                    replace(RR_SOURCE, freshness="history"),
                )
            )
    else:
        out.append(EstimateInput("live-delay", None, "no-live-data", t(lang, "in.no_live"), "schedule", None))
        if e.history_delay is not None:
            out.append(
                EstimateInput(
                    "usual-further-loss",
                    max(0, e.history_delay),
                    "usual-further-loss",
                    t(lang, "in.history_delay", minutes=e.history_delay, stop=target.name or target.code),
                    "history",
                    replace(RR_SOURCE, freshness="history"),
                )
            )
    if e.fog_widen and fog_kind:
        fog_reasons: dict[str, ReasonCode] = {"observed": "fog-observed-on-route", "forecast": "fog-forecast-on-route"}
        reason = fog_reasons.get(fog_kind, "fog-usual-on-route")
        out.append(
            EstimateInput(
                "route-fog",
                0,
                reason,
                t(lang, "in.fog", kind=t(lang, f"fogkind.{fog_kind}"), minutes=e.fog_widen),
                "estimate",
                None,
                widenMinutes=e.fog_widen,
            )
        )
    return out


# ---------- the assessment ----------


def assess(journey: Journey, deps: Deps) -> JourneyAssessment:
    """The whole journey when it is one trip. A longer itinerary is split into trips (trips.split_trips): the current
    or next trip is assessed now, and every trip is listed in `trips`, the later ones to check nearer the day."""
    split = trips_mod.split_trips(journey.legs)
    overlay = _overlay(journey, deps)  # one call for every train leg of every trip
    if len(split) <= 1:
        return _assess_trip(journey, deps, overlay)
    now = deps.clock()
    current = trips_mod.current_trip(split, now)
    result = _assess_trip(replace(journey, legs=split[current]), deps, overlay)
    resolved = {leg.id: leg for leg in result.journey.legs}
    result.journey = replace(journey, legs=[resolved.get(leg.id, leg) for leg in journey.legs])
    result.trips = [_trip_summary(i, trip, current, len(split), journey.lang) for i, trip in enumerate(split)]
    for i, summary in enumerate(result.trips):
        if i == current:
            summary.risks = result.risks
        elif i > current:
            later, line, hists = _later_risks(split[i], deps, overlay, now, journey.lang)
            summary.risks, summary.riskSummary = later or None, line
            summary.verdict = _later_verdict(split[i], later, hists, deps, journey.lang)
            summary.options, summary.optionsNote = _later_options(split[i], later, deps, journey.lang)
    if 0 <= current < len(result.trips):
        result.trips[current].riskSummary = result.riskSummary
        result.trips[current].verdict = result.verdict
        result.trips[current].options = result.options
        result.trips[current].optionsNote = result.optionsNote
        result.trips[current].optionsNotes = result.optionsNotes
    return result


Overlay = tuple[dict[tuple[str, str], dict[str, Any]], dict[str, dict[str, Any]], str | None]


def _overlay(journey: Journey, deps: Deps) -> Overlay:
    """Recorded runs for each train leg at the traveller's boarding and alighting stations (RailRadar journeys
    overlay, one call, cached 12 h). Any failure leaves the answer without history."""
    trains = [leg for leg in journey.legs if isinstance(leg, TrainLegInput)]
    if not trains:
        return {}, {}, None
    pairs = [p for leg in trains for p in ((leg.number, leg.from_), (leg.number, leg.to))]
    dates = sorted({leg.date for leg in trains})
    try:
        return deps.rail.overlay(pairs, dates, deps.client, fetch=deps.time_left())
    except Exception:  # pragma: no cover - history is extra; it never breaks the answer
        return {}, {}, None


def _history_source(overlay: Overlay) -> SourceRef:
    return replace(RR_SOURCE, freshness="history", asOf=overlay[2])


def _later_risks(
    trip: list[JourneyLeg], deps: Deps, overlay: Overlay, now: datetime, lang: Lang
) -> tuple[list[Risk], str | None, dict[str, LegHistory | None]]:
    """Risks for a trip days away: recorded runs (they do not need the day to be near) and fog climatology for that
    calendar date and hour at the airports reporting for each end. Handovers are judged on the day."""
    names = namer(deps, {})
    model = deps.fog_model() if deps.fog_model else None
    out: list[Risk] = []
    histories: list[tuple[str, LegHistory | None]] = []
    for leg in trip:
        if not isinstance(leg, TrainLegInput | FlightLegInput):
            continue
        label = _label(leg, lang, names, {})
        if isinstance(leg, TrainLegInput):
            hist = risks_mod.leg_history(
                leg, overlay[0], overlay[1], _history_source(overlay), lambda c, lg: names(c, lg, "train"), lang
            )
            histories.append((leg.number, hist))
            out += risks_mod.history_risks(leg.id, label, hist, lang)
        worst: tuple[FogProbability, str] | None = None
        ends: list[tuple[str, bool, str | None, FogProbability | None]] = []
        for code, when in ((leg.from_, leg.scheduledDep), (leg.to, leg.scheduledArr)):
            if not when or model is None:
                continue
            icao: str | None = None
            iata: str | None = None
            if isinstance(leg, FlightLegInput):
                airport = deps.data.airports.get(code)
                if airport is not None:
                    icao, iata = airport.icao, airport.iata
            else:
                st = deps.data.stations.get(code)
                ref = st.fogAirport if st is not None else None
                if ref is not None:
                    icao, iata = ref.icao, ref.iata
            if icao is None or iata is None:
                continue
            fp = fogprob.probability(model, deps.store, icao, parse_iso(when), now, lang)
            if isinstance(leg, FlightLegInput):
                ap = deps.data.airports.get(code)
                ends.append((names(code, lang, "flight"), bool(ap and ap.cat3), None, fp))
            if fp is not None and (worst is None or fp.probability > worst[0].probability):
                worst = (fp, names(iata, lang, "flight"))
        if isinstance(leg, FlightLegInput):
            out.append(risks_mod.flight_band(leg.id, label, ends, lang, False))  # days away: no forecast yet
        elif worst is not None:
            r = risks_mod.fog_risk(leg.id, False, worst[0], worst[1], lang)
            if r is not None:
                out.append(r)
    ranked = risks_mod.rank(out)
    hist_by_leg = {
        leg.id: h for leg, (_, h) in zip([lg for lg in trip if isinstance(lg, TrainLegInput)], histories, strict=False)
    }
    return ranked, risks_mod.summary(ranked, histories, lang), hist_by_leg


MAX_RISK_ALTERNATIVES = 3


def _cancel_check(
    move: Move,
    ranked: list[Risk],
    by_leg: dict[str, JourneyLeg],
    alternatives: Alternatives | None,
    deps: Deps,
    names: Namer,
    trains: dict[str, TrainWork],
    lang: Lang,
) -> MoveCheck | None:
    """Keep the move (the traveller still has to leave) but add one line when a train leg is high risk for
    cancellation: check it runs before setting out, what to do if not, and the cancelled-train rule's own text."""
    if move.kind in ("cancel-and-refund", "fix-handover"):
        return None  # those moves already speak to the trouble
    high = next((r for r in ranked if r.kind == "cancellation" and r.level == "high" and r.legId), None)
    leg = by_leg.get(high.legId or "") if high else None
    if high is None or not isinstance(leg, TrainLegInput):
        return None
    first = alternatives.trains[0] if alternatives and alternatives.trains else None
    only = alternatives.note if alternatives is not None and not alternatives.trains else None
    plan = ""
    if only:
        pass
    elif first is not None and first.depart is not None:
        title = f"{first.number} {first.name}" if first.name else first.number
        plan = t(lang, "check.plan.alt", train=title, time=first.depart.likely[11:16])
    else:
        plan = t(lang, "check.plan.ask", place=names(leg.to, lang, "train"))
    rule = next((r for r in deps.data.rules if r.trigger == "train-cancelled"), None)
    rule_text = ""
    if rule is not None:
        entitlement = rule.hi.entitlement if lang == "hi" and rule.hi is not None else rule.entitlement
        rule_text = t(lang, "check.rule", entitlement=entitlement)
    label = _label(leg, lang, names, trains)
    if only:
        text = t(lang, "check.cancel.only", leg=label, note=only, rule=rule_text).strip()
    else:
        text = t(lang, "check.cancel", leg=label, plan=plan, rule=rule_text).strip()
    return MoveCheck(text, leg.id, rule.id if rule else None)


def _top_risk_said(
    ranked: list[Risk],
    by_leg: dict[str, JourneyLeg],
    estimates: dict[str, LegEstimate],
    route_fog: list[RouteFogStop],
    names: Namer,
    trains: dict[str, TrainWork],
) -> dict[Lang, str] | None:
    """The one risk sentence for the spoken summary: the top medium or high risk that is a count (recorded runs or
    fog mornings), in both languages. A tight or missed change is already said by the handover sentence."""
    top = next((r for r in ranked if r.level != "low" and r.count is not None and r.kind != "tight-change"), None)
    if top is None or top.legId is None or top.legId not in by_leg:
        return None
    leg = by_leg[top.legId]
    e = estimates.get(leg.id)
    out: dict[Lang, str] = {}
    for lg in ("en", "hi"):
        label = _label(leg, lg, names, trains)
        if top.kind in ("cancellation", "long-delay") and e is not None:
            same = [r for r in risks_mod.history_risks(leg.id, label, e.history, lg) if r.kind == top.kind]
        else:
            stops = [
                st
                for st in route_fog
                if st.legId == leg.id and st.fogProbability is not None and st.fogProbability.supersededBy is None
            ]
            best = max(stops, key=lambda st: st.fogProbability.probability if st.fogProbability else 0.0, default=None)
            r = None
            if best is not None:
                place = best.name or names(best.code, lg, getattr(leg, "kind", None))
                r = risks_mod.fog_risk(leg.id, top.kind == "flight-fog", best.fogProbability, place, lg)
            same = [r] if r is not None else []
        if not same:
            return None
        out[lg] = same[0].text
    return out


def _risk_alternatives(
    journey: Journey,
    deps: Deps,
    estimates: dict[str, LegEstimate],
    handovers: list[Handover],
    move: Move,
    ranked: list[Risk],
    names: Namer,
    lang: Lang,
) -> Alternatives | None:
    """Up to three later trains for the leg after a change likely to be missed, or for a train leg at high risk of
    cancellation, each with its own recorded runs. Uses the alternatives service (trains between two stations)."""
    by_id = {leg.id: leg for leg in journey.legs}
    target: TrainLegInput | None = None
    after: datetime | None = None
    if move.kind == "fix-handover" and isinstance(by_id.get(move.legId or ""), TrainLegInput):
        target = by_id[move.legId or ""]  # type: ignore[assignment]
        h = next((h for h in handovers if h.toLegId == move.legId), None)
        ea = estimates.get(h.fromLegId) if h else None
        if ea is not None and ea.arrive is not None and h is not None:
            after = parse_iso(ea.arrive.latest) + timedelta(minutes=h.neededMinutes + (h.transferMinutes or 0))
    else:
        high = next((r for r in ranked if r.kind == "cancellation" and r.level == "high"), None)
        if high is not None and isinstance(by_id.get(high.legId or ""), TrainLegInput):
            found_leg = by_id[high.legId or ""]
            assert isinstance(found_leg, TrainLegInput)
            target = found_leg
            e = estimates.get(found_leg.id)
            sched = (e.scheduledDep if e else None) or found_leg.scheduledDep
            after = parse_iso(sched) if sched else None
    if target is None or after is None or not deps.rail.configured or not deps.time_left():
        return None
    from foglink.v2.service import alternatives as find_alternatives  # late import: service imports this module

    day = date.fromisoformat(target.date)
    today = deps.clock().astimezone(IST).date()
    use_live = LIVE_WINDOW_DAYS[0] <= (day - today).days <= LIVE_WINDOW_DAYS[1]  # no live run beyond tomorrow
    reasons: dict[str, int] = {}
    notes: list[str] = []
    trains: list[TrainAlternative] = []
    found: Alternatives | None = None
    only_same = False
    for offset in (0, 1):  # the same day after the leg, then the next day when that gives fewer than three
        when = day + timedelta(days=offset)
        start = after if offset == 0 else datetime.combine(when, datetime.min.time(), IST)
        try:
            got = find_alternatives(
                deps.rail, target.from_, target.to, when, start, None, target.id, deps.client, use_live, reasons
            )
        except Exception as e:  # alternatives are extra; they never break the answer
            reasons[f"error:{type(e).__name__}"] = reasons.get(f"error:{type(e).__name__}", 0) + 1
            continue
        found = found or got
        if any(a.number == target.number for a in got.trains):
            reasons["same-train"] = reasons.get("same-train", 0) + 1
            only_same = only_same or len(got.trains) == 1
        new = [a for a in got.trains if a.number != target.number and a.number not in {x.number for x in trains}]
        if offset == 1 and new:
            notes.append(t(lang, "alt.next_day", day=f"{when.day} {_MONTHS[lang][when.month - 1]}"))
        trains += new
        if len(trains) >= MAX_RISK_ALTERNATIVES or not deps.time_left():
            break
    trains = trains[:MAX_RISK_ALTERNATIVES]
    if not trains and only_same and found is not None:
        # A fact, not silence: no other direct train exists between these two stations.
        _LOG.warning("risk-alternatives same-train-only %s", json.dumps({"train": target.number, "reasons": reasons}))
        note = t(
            lang,
            "alt.only_direct",
            leg=_label(target, lang, names, {}).split(" (")[0],
            a=names(target.from_, lang, "train"),
            b=names(target.to, lang, "train"),
        )
        return replace(found, trains=[], note=note)
    if not trains or found is None:
        _LOG.warning(
            "risk-alternatives empty %s",
            json.dumps(
                {
                    "train": target.number,
                    "from": target.from_,
                    "to": target.to,
                    "date": target.date,
                    "live": use_live,
                    "reasons": reasons,
                }
            ),
        )
        return None
    if not use_live:
        notes.insert(0, t(lang, "alt.timetable", day=f"{day.day} {_MONTHS[lang][day.month - 1]}"))
    pairs = [p for a in trains for p in ((a.number, target.from_), (a.number, target.to))]
    try:
        delays, rel, fetched = deps.rail.overlay(pairs, [target.date], deps.client, fetch=deps.time_left())
    except Exception:
        delays, rel, fetched = {}, {}, None
    for a in trains:
        stand_in = TrainLegInput(a.number, a.number, target.from_, target.to, target.date)
        a.history = risks_mod.leg_history(
            stand_in, delays, rel, _history_source(({}, {}, fetched)), lambda c, lg: names(c, lg, "train"), lang
        )
    return replace(found, trains=trains, note=" ".join(notes) or None)


def _fog_statement(risks: list[Risk], has_fog_data: bool, lang: Lang) -> str | None:
    """The worst fog statement (medium or high), or "fog is unusual" when fog figures exist and none is notable."""
    top = next((r for r in risks if r.kind in ("fog", "flight-fog") and r.level != "low"), None)
    if top is not None:
        return top.text
    return t(lang, "ans.fog.unusual") if has_fog_data else None


def _later_verdict(
    trip: list[JourneyLeg], risks: list[Risk], hists: dict[str, LegHistory | None], deps: Deps, lang: Lang
) -> Verdict:
    """A later trip: the answers history and climatology can give now; the leave time opens with live train data."""
    names = namer(deps, {})
    start = trips_mod.trip_start(trip)
    check_from = start - timedelta(days=LIVE_WINDOW_DAYS[1]) if start is not None else None
    has_fog = any(r.kind in ("fog", "flight-fog") for r in risks)
    answers = verdict_mod.answers(
        trip, {}, hists, risks, [], None, None, _fog_statement(risks, has_fog, lang), names, lang, check_from
    )
    return verdict_mod.verdict(risks, trip, [], answers, names, lang)


def _widen_from_history(e: LegEstimate, lang: Lang) -> None:
    """Latest departure and arrival gain a share of the gap between worst and mean recorded lateness at the
    boarding and alighting stops (risks.history_widen); no history, no change. Live observed times stay as they are."""
    hist = e.history
    if hist is None:
        return
    for attr, stop in (("depart", hist.departure), ("arrive", hist.arrival)):
        rng: TimeRange | None = getattr(e, attr)
        minutes = risks_mod.history_widen(stop)
        if rng is None or not minutes or stop is None or (rng.label == "live" and rng.earliest == rng.latest):
            continue
        setattr(e, attr, replace(rng, latest=to_ist_iso(parse_iso(rng.latest) + timedelta(minutes=minutes))))
        if attr == "arrive":
            e.inputs.append(
                EstimateInput(
                    "history-spread",
                    minutes,
                    "history-spread",
                    t(lang, "in.history_spread", minutes=minutes, worst=stop.worstLateMinutes),
                    "estimate",
                    hist.source,
                    widenMinutes=minutes,
                )
            )


def _next_fixed_point(legs: list[JourneyLeg], leg: JourneyLeg, estimates: dict[str, LegEstimate]) -> datetime | None:
    """When the traveller must be ready for what follows `leg`: the next leg's earliest departure less the minutes a
    change needs, or the must-be-there time. None for the last leg."""
    ids = [x.id for x in legs]
    for nxt in legs[ids.index(leg.id) + 1 :]:
        if isinstance(nxt, GroundLegInput):
            continue
        if isinstance(nxt, AppointmentLegInput):
            return parse_iso(nxt.by)
        e = estimates.get(nxt.id)
        dep = (e.depart.earliest if e and e.depart else None) or getattr(nxt, "scheduledDep", None)
        return parse_iso(dep) - timedelta(minutes=_needed(leg, nxt)) if dep else None
    return None


def _ready_at(
    legs: list[JourneyLeg], leg: JourneyLeg, estimates: dict[str, LegEstimate], handovers: list[Handover]
) -> datetime | None:
    """When the traveller can be at `leg`'s origin: the leg before it arriving at its latest, plus the minutes the
    change needs (and any transfer across the city). None for the first leg (they come from home)."""
    h = next((x for x in handovers if x.toLegId == leg.id), None)
    if h is None:
        return None
    e = estimates.get(h.fromLegId)
    arr = e.arrive.latest if e and e.arrive else None
    if arr is None:
        return None
    return parse_iso(arr) + timedelta(minutes=h.neededMinutes + (h.transferMinutes or 0))


def _trip_options(
    journey: Journey,
    deps: Deps,
    estimates: dict[str, LegEstimate],
    handovers: list[Handover],
    risks: list[Risk],
    names: Namer,
    lang: Lang,
) -> tuple[list[TripOption], str | None, list[OptionNote]]:
    """Steadier options for the medium and high risks of the assessed trip (options.py), with a note when none and
    a note for each risky train leg that has no steadier option of its own."""
    by_id = {leg.id: leg for leg in journey.legs}
    found: list[TripOption] = []
    notes: list[str] = []
    leg_notes: list[OptionNote] = []
    risky_trains = [
        r.legId for r in risks if r.kind in ("cancellation", "long-delay") and r.level != "low" and r.legId in by_id
    ]
    today = deps.clock().astimezone(IST).date()
    for leg_id in dict.fromkeys(risky_trains):
        leg = by_id[str(leg_id)]
        if not isinstance(leg, TrainLegInput):
            continue
        if not deps.rail.configured or not deps.time_left():
            continue
        if deps.rail.remaining(deps.client) < options_mod.MAX_EXTRA_CALLS:
            notes.append(t(lang, "opt.none.allowance"))
            continue
        day = date.fromisoformat(leg.date)
        use_live = LIVE_WINDOW_DAYS[0] <= (day - today).days <= LIVE_WINDOW_DAYS[1]
        from foglink.v2.service import alternatives as find_alternatives  # late import: service imports this module

        def find(
            o: str, d: str, on: date, after: datetime, leg_id: str = leg.id, live: bool = use_live
        ) -> list[TrainAlternative]:
            try:
                return find_alternatives(deps.rail, o, d, on, after, None, leg_id, deps.client, live, None).trains
            except Exception:  # an unreadable answer means no option from it
                return []

        def overlay(
            pairs: list[tuple[str, str]], dates: list[str]
        ) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[str, dict[str, Any]]]:
            try:
                got = deps.rail.overlay(pairs, dates, deps.client, fetch=deps.time_left())
            except Exception:
                return {}, {}
            return got[0], got[1]

        e = estimates.get(leg.id)
        old_arrival = (e.arrive.likely if e and e.arrive else None) or leg.scheduledArr
        opts, note = options_mod.train_options(
            leg,
            e.history if e else None,
            old_arrival,
            _next_fixed_point(journey.legs, leg, estimates),
            find,
            overlay,
            deps.data,
            names,
            lang,
            earliest=_ready_at(journey.legs, leg, estimates, handovers),
        )
        found += opts
        if note and not opts:
            notes.append(note)
            leg_notes.append(OptionNote(leg.id, note))
    for h in handovers:
        a, b = by_id.get(h.fromLegId), by_id.get(h.toLegId)
        if h.verdict in ("tight", "miss") and isinstance(a, FlightLegInput) and isinstance(b, FlightLegInput):
            ea, eb = estimates.get(a.id), estimates.get(b.id)
            found += options_mod.flight_change_options(
                a,
                b,
                h,
                (eb.scheduledDep if eb else None) or b.scheduledDep,
                (ea.scheduledArr if ea else None) or a.scheduledArr,
                _next_fixed_point(journey.legs, b, estimates),
                deps.data,
                names,
                lang,
                first_leg=a is next((x for x in journey.legs if not isinstance(x, GroundLegInput)), None),
            )
    for r in risks:
        fleg = by_id.get(r.legId or "")
        if r.kind == "flight-fog" and r.level != "low" and isinstance(fleg, FlightLegInput):
            for code in (fleg.from_, fleg.to):
                ap = deps.data.airports.get(code)
                if ap is not None and not ap.cat3:
                    opt = options_mod.fog_flight_option(
                        fleg, code, _next_fixed_point(journey.legs, fleg, estimates), deps.data, names, lang
                    )
                    if opt is not None:
                        found.append(opt)
                        break
    ranked = options_mod.rank_all(found)
    if ranked:
        return ranked, None, leg_notes
    if any(r.level != "low" for r in risks):
        return [], notes[0] if notes else t(lang, "opt.none.generic"), leg_notes
    return [], None, leg_notes


def _later_options(
    trip: list[JourneyLeg], risks: list[Risk], deps: Deps, lang: Lang
) -> tuple[list[TripOption] | None, str | None]:
    """Later trips: train options are looked up nearer the day (no calls now); flight options need only the schedule."""
    names = namer(deps, {})
    found: list[TripOption] = []
    by_id = {leg.id: leg for leg in trip}
    for r in risks:
        leg = by_id.get(r.legId or "")
        if r.kind == "flight-fog" and r.level != "low" and isinstance(leg, FlightLegInput):
            for code in (leg.from_, leg.to):
                ap = deps.data.airports.get(code)
                if ap is not None and not ap.cat3:
                    opt = options_mod.fog_flight_option(leg, code, None, deps.data, names, lang)
                    if opt is not None:
                        found.append(opt)
                        break
    ranked = options_mod.rank_all(found)
    if ranked:
        return ranked, None
    if any(r.kind in ("cancellation", "long-delay") and r.level != "low" for r in risks):
        return None, t(lang, "opt.none.later")
    return None, None


def _scheduled_slack(legs: list[JourneyLeg], h: Handover, estimates: dict[str, LegEstimate]) -> int | None:
    """Next departure (earliest) minus the arriving leg's scheduled arrival, minus ground and transfer minutes."""
    ids = [leg.id for leg in legs]
    a, b = legs[ids.index(h.fromLegId)], legs[ids.index(h.toLegId)]
    ea = estimates.get(a.id)
    sched = (ea.scheduledArr if ea else None) or getattr(a, "scheduledArr", None)
    nxt: str | None
    if isinstance(b, AppointmentLegInput):
        nxt = b.by
    else:
        eb = estimates.get(b.id)
        nxt = eb.depart.earliest if eb and eb.depart else None
    if not sched or not nxt:
        return None
    between = legs[ids.index(a.id) + 1 : ids.index(b.id)]
    ground = sum(g.minutes for g in between if isinstance(g, GroundLegInput)) + (h.transferMinutes or 0)
    return round((parse_iso(nxt) - parse_iso(sched)).total_seconds() / 60) - ground


def _trip_summary(index: int, trip: list[JourneyLeg], current: int, total: int, lang: Lang) -> TripSummary:
    start, end = trips_mod.trip_start(trip), trips_mod.trip_end(trip)
    n = index + 1
    watch_from = None
    if index < current:
        state, text = "done", t(lang, "trip.done", n=n, total=total)
    elif index == current:
        state, text = "now", t(lang, "trip.now", n=n, total=total)
    else:
        day = start.astimezone(IST).date() if start else None
        label = f"{day.day} {_MONTHS[lang][day.month - 1]}" if day else "?"
        state, text = "later", t(lang, "trip.later", n=n, total=total, day=label)
        if start is not None:
            watch_from = to_ist_iso(start - timedelta(days=trips_mod.WATCH_MAX_DAYS_AHEAD))
    return TripSummary(
        index=n,
        legIds=[leg.id for leg in trip],
        state=state,  # type: ignore[arg-type]
        start=to_ist_iso(start) if start else None,
        end=to_ist_iso(end) if end else None,
        text=text,
        watchFrom=watch_from,
    )


_MONTHS: dict[Lang, tuple[str, ...]] = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "hi": ("जन॰", "फ़र॰", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अग॰", "सित॰", "अक्टू॰", "नव॰", "दिस॰"),
}


def _assess_trip(journey: Journey, deps: Deps, overlay: Overlay | None = None) -> JourneyAssessment:
    now = deps.clock()
    lang = journey.lang
    # Schedules and delay histories for every train do not depend on each other: read them side by side first.
    train_legs = [leg for leg in journey.legs if isinstance(leg, TrainLegInput)]
    if train_legs and deps.rail.configured and deps.time_left():
        reads = []
        for tl in train_legs:
            try:
                reads += [deps.rail.schedule_read(tl.number), deps.rail.delay_read(tl.number)]
            except ValueError:
                continue
        deps.rail.prefetch(reads, deps.client)
    trains = {tl.id: _train_work(deps, tl, now) for tl in train_legs}
    flights = {leg.id: _flight_leg(deps, leg, lang) for leg in journey.legs if isinstance(leg, FlightLegInput)}

    # Stops along each train leg and the flight airports, then one weather fetch for every nearest airport.
    airports = list(deps.data.airports.values())
    points: list[StopPoint] = []
    for leg_id, w in trains.items():
        if w.board is None or w.alight is None:
            continue
        codes = [h.code for h in w.halts]
        for h in w.halts[codes.index(w.board.code) : codes.index(w.alight.code) + 1]:
            e = est.estimate_stop(h, "arr" if h is not w.board else "dep", w.run, w.history, 0)
            lat, lon = h.lat, h.lon
            if lat is None and h.code in deps.data.stations:
                lat, lon = deps.data.stations[h.code].lat, deps.data.stations[h.code].lon
            points.append(StopPoint(h.code, h.name, lat, lon, leg_id, _rng(e) if e else None))
    for leg_id, (v1leg, _) in flights.items():
        if v1leg is None:
            continue
        for code, when in ((v1leg.from_, v1leg.scheduledDep), (v1leg.to, v1leg.scheduledArr)):
            a = deps.data.airports.get(code)
            if a is not None:
                pass_at = TimeRange(when, when, when, "schedule")
                points.append(StopPoint(code, a.name, a.lat, a.lon, leg_id, pass_at))
    # Every airport within reach of a stop is fetched in one weather call, so each stop can use the nearest one that
    # has actually reported (see routefog.stop_fog).
    wanted: dict[str, Airport] = {}
    for p in points:
        if p.lat is not None and p.lon is not None:
            for a in candidate_airports(p.lat, p.lon, airports):
                wanted[a.iata] = a
    fog_list: list[AirportFog] = []
    fetched = True
    if wanted:
        try:
            fog_list = deps.fog(sorted(wanted.values(), key=lambda a: a.iata))
        except SourceUnavailable:
            fog_list, fetched = [], False
    fog = {f.airport.iata: f for f in fog_list}
    model = deps.fog_model() if deps.fog_model else None
    known = model.has_history if model is not None else None
    route_fog = [
        stop_fog(p, airports, fog, deps.data.climatology, now, deps.data.stations, fetched, known) for p in points
    ]
    if model is not None:
        for stop in route_fog:
            hist = stop.historyAirport
            if hist is None or stop.passAt is None:
                continue
            fp = fogprob.probability(model, deps.store, hist.icao, parse_iso(stop.passAt.likely), now, lang)
            # Only the history airport's own latest report is blended into its odds (the weights are per airport).
            af_live = fog.get(hist.iata)
            if fp is not None and af_live is not None and af_live.source.freshness == "live" and af_live.observedAt:
                fp = fogprob.blend_live(
                    fp,
                    model,
                    deps.data.fog_blend_weights,
                    hist.icao,
                    parse_iso(af_live.observedAt),
                    af_live.visibilityM,
                    now,
                    lang,
                )
            if fp is not None:
                stop.fogProbability = fp
                stop.sources = [*stop.sources, fp.source]
                if fp.method == "climatology" or stop.historicalPctBelow550 is None:
                    # The 11-winter figure (1 Nov to 28 Feb) replaces the 3-winter one where both exist.
                    clim = model.climatology(hist.icao, parse_iso(stop.passAt.likely).astimezone(IST).hour)
                    if clim is not None:
                        stop.historicalPctBelow550 = round(clim * 100, 1)
    route_fog = [describe(supersede(s, lang), lang) for s in route_fog]
    fog_by_leg_code = {(s.legId, s.code): s for s in route_fog}

    # Keep score: settle earlier estimates from arrivals the live feed has observed (no extra calls).
    for w in trains.values():
        if w.run is None:
            continue
        for h in w.halts:
            observed = w.run.observed.get(h.code)
            if observed and observed[0] is not None and h.arr is not None:
                track.settle(deps.store, w.leg.number, h.code, to_ist_iso(h.arr), observed[0])

    # Per-leg estimates.
    estimates: dict[str, LegEstimate] = {}
    first_train_delay: int | None = None
    for leg in journey.legs:
        if isinstance(leg, TrainLegInput):
            estimates[leg.id] = _train_estimate(trains[leg.id], fog_by_leg_code, lang)
        elif isinstance(leg, FlightLegInput):
            estimates[leg.id] = _flight_estimate(deps, leg, flights[leg.id], fog, now, lang)

    for leg in journey.legs:
        e_log = estimates.get(leg.id)
        if (
            isinstance(leg, TrainLegInput)
            and e_log
            and e_log.arrive
            and e_log.scheduledArr
            and e_log.arrive.label != "live"
        ):
            track.log_estimate(deps.store, leg.number, leg.to, e_log.scheduledArr, e_log.arrive, now)

    timed = [leg for leg in journey.legs if not isinstance(leg, GroundLegInput)]
    names = namer(deps, trains)
    # Recorded runs first: where this train's lateness has a long tail, the latest bounds widen before any
    # handover is judged.
    if overlay is None:
        overlay = _overlay(journey, deps)
    for leg in journey.legs:
        if isinstance(leg, TrainLegInput) and leg.id in estimates:
            e_h = estimates[leg.id]
            e_h.history = risks_mod.leg_history(
                leg, overlay[0], overlay[1], _history_source(overlay), lambda c, lg: names(c, lg, "train"), lang
            )
            _widen_from_history(e_h, lang)
    handovers = _handovers(journey.legs, estimates, lang, deps.data, names)

    # Leave home for the first timed leg.
    leave: LeaveHome | None = None
    wait: WaitAvoided | None = None
    first = timed[0] if timed else None
    if first is not None and first.id in estimates and estimates[first.id].depart is not None:
        dep = estimates[first.id].depart
        assert dep is not None
        margin = est.PLATFORM_MARGIN_MINUTES if isinstance(first, TrainLegInput) else est.AIRPORT_MARGIN_MINUTES
        # Ground legs before the first train or flight (taxi, metro) add to the time from home.
        before = journey.legs[: journey.legs.index(first)]
        travel = journey.homeToFirstMinutes + sum(g.minutes for g in before if isinstance(g, GroundLegInput))
        sched_dep = parse_iso(estimates[first.id].scheduledDep or dep.earliest)
        advised = parse_iso(dep.earliest) - timedelta(minutes=margin + travel)
        by_schedule = sched_dep - timedelta(minutes=margin + travel)
        same = ist_hhmm(by_schedule) == ist_hhmm(advised)  # "between 06:40 and 06:40" reads as "by 06:40"
        if isinstance(first, TrainLegInput):
            text = t(
                lang,
                "leave.text.by" if same else "leave.text",
                earliest=ist_hhmm(by_schedule),
                latest=ist_hhmm(advised),
                time=ist_hhmm(parse_iso(dep.earliest)),
            )
        else:
            key = "leave.flight.by" if same else "leave.flight"
            text = t(lang, key, earliest=ist_hhmm(by_schedule), latest=ist_hhmm(advised), margin=margin)
        leave = LeaveHome(
            TimeRange(to_ist_iso(by_schedule), to_ist_iso(advised), to_ist_iso(advised), "estimate"),
            travel,
            margin,
            first.id,
            text,
        )
        saved = round((advised - by_schedule).total_seconds() / 60)
        if saved > 0:
            wait = WaitAvoided(saved, t(lang, "wait.text", hours=duration(lang, saved)), "estimate")
        # "Running late" and the 3-hour refund rest on a live delay only, never on the usual (history) delay.
        work = trains.get(first.id) if isinstance(first, TrainLegInput) else None
        if work is not None and work.run is not None and work.run.live and work.run.delay_now is not None:
            first_train_delay = round((parse_iso(dep.likely) - sched_dep).total_seconds() / 60)

    # Recorded runs per train leg, how much delay each change absorbs, and the ranked risks.
    by_leg = {leg.id: leg for leg in journey.legs}
    for ho in handovers:
        a_leg = by_leg[ho.fromLegId]
        ea = estimates.get(a_leg.id)
        risks_mod.absorb(
            ho,
            _label(a_leg, lang, names, trains),
            ea.history if ea else None,
            _scheduled_slack(journey.legs, ho, estimates),
            lang,
            flight=isinstance(a_leg, FlightLegInput),
        )
    risk_list: list[Risk] = []
    for leg in journey.legs:
        e_r = estimates.get(leg.id)
        if e_r is None or not isinstance(leg, TrainLegInput | FlightLegInput):
            continue
        label = _label(leg, lang, names, trains)
        if e_r.state == "diverted":
            risk_list.append(risks_mod.diverted_risk(leg.id, label, lang))
        if isinstance(leg, TrainLegInput):
            risk_list += risks_mod.history_risks(leg.id, label, e_r.history, lang)
        else:
            e_r.facts = flight_facts(leg, deps.data, route_fog, lang) or None
        if isinstance(leg, FlightLegInput):
            ends: list[tuple[str, bool, str | None, FogProbability | None]] = []
            covered = False
            for end_code, end_at in ((leg.from_, e_r.scheduledDep), (leg.to, e_r.scheduledArr)):
                covered = covered or (bool(end_at) and _airport_covers(fog.get(end_code), parse_iso(end_at or "")))
                end_ap = deps.data.airports.get(end_code)
                end_stop = next((st for st in route_fog if st.legId == leg.id and st.code == end_code), None)
                end_kind = _airport_fog_kind(fog.get(end_code), parse_iso(end_at)) if end_at else None
                end_fp = end_stop.fogProbability if end_stop else None
                ends.append((names(end_code, lang, "flight"), bool(end_ap and end_ap.cat3), end_kind, end_fp))
            risk_list.append(risks_mod.flight_band(leg.id, label, ends, lang, covered))
            continue
        fogged = [
            s
            for s in route_fog
            if s.legId == leg.id and s.fogProbability is not None and s.fogProbability.supersededBy is None
        ]
        if fogged:
            top = max(fogged, key=lambda s: s.fogProbability.probability if s.fogProbability else 0.0)
            place = top.name or names(top.code, lang, leg.kind)
            r_fog = risks_mod.fog_risk(leg.id, isinstance(leg, FlightLegInput), top.fogProbability, place, lang)
            if r_fog is not None:
                risk_list.append(r_fog)
    for ho in handovers:
        ea = estimates.get(ho.fromLegId)
        worst = ea.history.arrival.worstLateMinutes if ea and ea.history and ea.history.arrival else None
        r_h = risks_mod.handover_risk(
            ho,
            _label(by_leg[ho.fromLegId], lang, names, trains),
            _label(by_leg[ho.toLegId], lang, names, trains),
            worst,
            lang,
        )
        if r_h is not None:
            risk_list.append(r_h)
    ranked_risks = risks_mod.rank(risk_list)
    risk_line = risks_mod.summary(
        ranked_risks,
        [
            (leg.number, estimates[leg.id].history)
            for leg in journey.legs
            if isinstance(leg, TrainLegInput) and leg.id in estimates
        ],
        lang,
    )

    weakest = _weakest(handovers, estimates, journey.legs, lang, names, trains)

    # Moves.
    facts = Facts(lang=lang, now=now, handovers=handovers)
    by_id = {leg.id: leg for leg in journey.legs}
    missed = next((h for h in handovers if h.verdict == "miss"), None)
    if missed is not None and missed.bufferMinutes is not None:
        facts.missed_handover = (
            missed.fromLegId,
            missed.toLegId,
            missed.bufferMinutes.likely,
            missed.neededMinutes,
            {
                lg: (
                    _label(by_id[missed.fromLegId], lg, names, trains),
                    _label(by_id[missed.toLegId], lg, names, trains),
                )
                for lg in ("en", "hi")
            },
        )
    rule_ids = {r.trigger: r.id for r in deps.data.rules if r.trigger}
    facts.refund_rule_id = rule_ids.get("train-late-over-3h")
    facts.cancel_rule_id = rule_ids.get("train-cancelled")
    facts.flight_rule_id = rule_ids.get("flight-delayed-over-6h")
    if isinstance(first, TrainLegInput):
        fe = estimates[first.id]
        facts.first_train_id, facts.first_train_number = first.id, first.number
        facts.first_train_state = fe.state
        facts.first_train_departed = fe.state in ("departed", "arrived")
        facts.first_train_delay_at_board = first_train_delay
        facts.first_train_earliest_departure = parse_iso(fe.depart.earliest) if fe.depart else None
    if leave is not None:
        facts.leave_home_latest = parse_iso(leave.range.latest)
        facts.leave_home_earliest = parse_iso(leave.range.earliest)
    for leg in journey.legs:
        e2 = estimates.get(leg.id)
        if e2 is None:
            continue
        if isinstance(leg, TrainLegInput) and e2.state in ("cancelled", "diverted") and facts.cancelled_train is None:
            facts.cancelled_train = (leg.id, leg.number)
            facts.cancelled_is_diversion = e2.state == "diverted"
        if isinstance(leg, FlightLegInput) and facts.flight_trouble is None and e2.depart and e2.scheduledDep:
            late = (parse_iso(e2.depart.likely) - parse_iso(e2.scheduledDep)).total_seconds() / 60
            if e2.state == "cancelled" or late > 360:
                facts.flight_trouble = (leg.id, leg.number)
    final = _final_arrival(journey.legs, estimates)
    if final is not None:
        facts.final_arrival = final[0]
        facts.final_arrival_late_minutes = final[1]
    recommended, others = choose(facts)
    other: Lang = "hi" if lang == "en" else "en"
    in_both: dict[Lang, Move] = {lang: recommended, other: choose(replace(facts, lang=other))[0]}
    # A train we could not time makes the whole answer say so: no "leave as planned", no invented leave time.
    blocked = next((trains[tl.id] for tl in train_legs if trains[tl.id].problem is not None), None)
    if blocked is not None:
        recommended = _cannot_assess(blocked, lang)
        others = []
        in_both = {lang: recommended, other: _cannot_assess(blocked, other)}
        leave, wait = (leave if leave is not None and blocked.leg.id != (first.id if first else None) else None), None

    alternatives = _risk_alternatives(journey, deps, estimates, handovers, recommended, ranked_risks, names, lang)
    recommended.check = _cancel_check(recommended, ranked_risks, by_leg, alternatives, deps, names, trains, lang)
    trip_options, options_note, leg_notes = _trip_options(
        journey, deps, estimates, handovers, ranked_risks, names, lang
    )
    recommended.optionsCount = len(trip_options) or None

    receiver = None
    if final is not None:
        receiver = ReceiverSummary(final[0], final[2], None, placeName=names(final[2], lang, final[3]))

    temperature, temperature_note = _temperature(first, deps, fog, route_fog, now, lang, fetched)
    has_fog_data = any(st.fogProbability is not None for st in route_fog) or any(
        r.kind in ("fog", "flight-fog") for r in ranked_risks
    )
    histories = {leg.id: estimates[leg.id].history for leg in journey.legs if leg.id in estimates}
    final_place = (final[0], final[2], final[3]) if final is not None else None
    override = recommended.text if recommended.kind == "cannot-assess" else None
    trip_answers = verdict_mod.answers(
        journey.legs,
        estimates,
        histories,
        ranked_risks,
        handovers,
        final_place,
        leave,
        _fog_statement(ranked_risks, has_fog_data, lang),
        names,
        lang,
    )
    for ans in trip_answers:
        ans.answer = speech_times(ans.answer, lang)  # "Leave home by 6:25 am", as said aloud
    trip_verdict = verdict_mod.verdict(ranked_risks, journey.legs, handovers, trip_answers, names, lang, override)
    headlines: dict[Lang, str] = {}
    for lg in ("en", "hi"):
        line = verdict_mod.headline(ranked_risks, by_leg, handovers, names, lg)[1]
        headlines[lg] = in_both[lg].text if recommended.kind == "cannot-assess" else line
    risk_say = _top_risk_said(ranked_risks, by_leg, estimates, route_fog, names, trains)
    if recommended.check is not None:
        # The check line says the cancellation risk and what to do: it replaces the bare risk sentence.
        check_en = _cancel_check(recommended, ranked_risks, by_leg, alternatives, deps, names, trains, "en")
        check_hi = _cancel_check(recommended, ranked_risks, by_leg, alternatives, deps, names, trains, "hi")
        if check_en is not None and check_hi is not None:
            risk_say = {"en": check_en.text, "hi": check_hi.text}
    check_say = risk_say if recommended.check is not None else None
    if trip_options:
        option_line = {
            lg: t(lg, "say.option", title=options_mod.title_in(trip_options[0], lg, names)) for lg in ("en", "hi")
        }
        check_say = {lg: " ".join(x for x in ((check_say or {}).get(lg), option_line[lg]) if x) for lg in ("en", "hi")}
    spoken = _spoken(estimates, trains, leave, in_both, route_fog, final, deps, headlines, check_say)

    sources = _sources(estimates, route_fog, temperature, deps)
    return JourneyAssessment(
        generatedAt=to_ist_iso(now),
        journey=_resolved(journey, estimates),
        leaveHome=leave,
        legs=[estimates[leg.id] for leg in journey.legs if leg.id in estimates],
        handovers=handovers,
        weakestLink=weakest,
        routeFog=route_fog,
        temperature=temperature,
        temperatureNote=temperature_note,
        recommendedMove=recommended,
        otherMoves=others,
        waitAvoided=wait,
        receiver=receiver,
        spoken=spoken,
        constants=[*est.CONSTANTS, *ROUTE_FOG_CONSTANTS, *risks_mod.CONSTANTS],
        sources=[*sources, _history_source(overlay)] if overlay[0] or overlay[1] else sources,
        risks=ranked_risks or None,
        riskSummary=risk_line,
        verdict=trip_verdict,
        options=trip_options or None,
        optionsNote=options_note,
        optionsNotes=leg_notes or None,
        alternatives=alternatives,
    )


def _train_estimate(w: TrainWork, fog_by_leg_code: dict[tuple[str, str], RouteFogStop], lang: Lang) -> LegEstimate:
    leg = w.leg
    by_code = {code: s for (lid, code), s in fog_by_leg_code.items() if lid == leg.id}
    src = RR_SOURCE if w.schedule_label == "live" else None
    if w.problem is not None or w.board is None or w.alight is None:
        return LegEstimate(leg.id, "train", "unknown", None, None, [], src, name=w.name, problem=_problem(w, lang))
    dep_widen, _ = _fog_widen(w, w.board, by_code)
    arr_widen, arr_kind = _fog_widen(w, w.alight, by_code)
    dep = est.estimate_stop(w.board, "dep", w.run, w.history, dep_widen)
    arr = est.estimate_stop(w.alight, "arr", w.run, w.history, arr_widen)
    state = "unknown"
    run = w.run
    if run is not None:
        if run.status == "cancelled" or w.board.code in run.cancelled_codes:
            state = "cancelled"
        elif w.alight.code in run.cancelled_codes:
            state = "cancelled"  # partly cancelled: the run stops short of the traveller's station
        elif run.diverted and run.order and w.alight.code not in run.order:
            state = "diverted"  # diverted away from the traveller's station
        elif run.status == "not-started":
            state = "not-started"
        elif w.alight.code in run.observed and run.observed[w.alight.code][0] is not None:
            state = "arrived"
        elif _passed(run, w.board.code):
            state = "departed"
        elif run.live and run.delay_now is not None:
            state = "delayed" if run.delay_now >= 15 else "on-time"
    # A run that has not left its source yet is not a failure to read: say so, from the timetable and usual running.
    source_dep = w.halts[0].dep if w.halts else None
    not_started = (
        state in ("unknown", "not-started")
        and source_dep is not None
        and source_dep > w.now
        and (run is None or run.status == "not-started")
        and "live-limit" not in w.notes
    )
    if not_started:
        state = "not-started"
    if state in ("cancelled", "diverted"):
        dep = arr = None
    inputs = _train_inputs(w, w.alight, arr, lang, arr_kind) if arr else []
    if run is not None:
        if run.partly_cancelled and state == "cancelled" and run.status != "cancelled":
            inputs.insert(
                0,
                EstimateInput(
                    "live-delay", None, "partially-cancelled", t(lang, "in.partly_cancelled"), "live", RR_SOURCE
                ),
            )
        elif run.diverted:
            key = "in.diverted_past" if state == "diverted" else "in.diverted"
            inputs.insert(0, EstimateInput("live-delay", None, "diverted", t(lang, key), "live", RR_SOURCE))
        if run.rescheduled:
            inputs.insert(
                0, EstimateInput("live-delay", None, "rescheduled", t(lang, "in.rescheduled"), "live", RR_SOURCE)
            )
    if not_started:
        inputs = [i for i in inputs if i.reasonCode != "no-live-data"]
        inputs.insert(0, EstimateInput("schedule", None, "not-started-yet", t(lang, "in.not_started"), "schedule", src))
    if "out-of-time" in w.notes:
        inputs.insert(0, EstimateInput("schedule", None, "no-live-data", t(lang, "in.out_of_time"), "schedule", None))
    elif "live-limit" in w.notes:
        # The real cause: this visitor's (or today's) train-data allowance, and when it opens again.
        reset = (w.limit_reset or "")[11:16]
        inputs = [i for i in inputs if i.reasonCode != "no-live-data"]
        inputs.insert(
            0, EstimateInput("schedule", None, "train-data-limit", t(lang, "in.limit", reset=reset), "schedule", None)
        )
    elif w.schedule_label == "timetable" and not not_started:
        inputs.insert(
            0, EstimateInput("schedule", None, "timetable-not-live", t(lang, "in.timetable"), "schedule", None)
        )
    current = None
    if run is not None and run.current_code:
        current = CurrentStop(run.current_code, run.updated_at, "live" if run.live else "schedule", run.current_name)
    live_src = replace(RR_SOURCE, freshness="live", asOf=w.live_fetched_at) if run is not None and run.live else src
    return LegEstimate(
        legId=leg.id,
        kind="train",
        state=state,  # type: ignore[arg-type]
        depart=_rng(dep) if dep else None,
        arrive=_rng(arr) if arr else None,
        inputs=inputs,
        source=live_src,
        currentStop=current,
        platform=(run.platforms.get(w.board.code) if run else None),
        scheduledDep=to_ist_iso(w.board.dep) if w.board.dep else None,
        scheduledArr=to_ist_iso(w.alight.arr) if w.alight.arr else None,
        name=w.name,
    )


def _flight_leg(deps: Deps, leg: FlightLegInput, lang: Lang) -> tuple[Leg | None, str | None]:
    if leg.scheduledDep and leg.scheduledArr:
        return Leg(leg.id, "flight", leg.number, leg.from_, leg.to, leg.scheduledDep, leg.scheduledArr), None
    found = lookup_flight(
        deps.data.schedule, leg.number, date.fromisoformat(leg.date), deps.data.source("dgca-schedule"), lang
    )
    for f in found.legs:
        if (f.from_ == leg.from_ and f.to == leg.to) or not leg.from_:
            return replace(f, id=leg.id), None
    return None, found.note


def _flight_estimate(
    deps: Deps,
    leg: FlightLegInput,
    resolved: tuple[Leg | None, str | None],
    fog: dict[str, AirportFog],
    now: datetime,
    lang: Lang,
) -> LegEstimate:
    v1, note = resolved
    if v1 is None:
        return LegEstimate(leg.id, "flight", "unknown", None, None, [], None)
    status = deps.flight_status(v1, now, lang)
    sched_dep, sched_arr = parse_iso(v1.scheduledDep), parse_iso(v1.scheduledArr)
    block = sched_arr - sched_dep
    likely = parse_iso(status.expectedDep) if status.expectedDep else sched_dep
    af = fog.get(v1.from_)
    kind = _airport_fog_kind(af, likely)
    widen = est.fog_widen_minutes(4.0, kind) if kind else 0  # a fogged-in departure: up to 4 h of hold-ups
    label: Label = "live" if status.freshness == "live" else "schedule"
    # Earliest stays at the scheduled departure: an airline can still close check-in on schedule.
    dep = TimeRange(
        to_ist_iso(min(sched_dep, likely)),
        to_ist_iso(likely),
        to_ist_iso(likely + timedelta(minutes=est.SPREAD_BASE_MINUTES + widen)),
        label,
    )
    arr = _shift(dep, round(block.total_seconds() / 60), label)
    # Fog at the arrival airport around the likely landing widens the latest arrival too (holding, diversion).
    af_arr = fog.get(v1.to)
    arr_kind = _airport_fog_kind(af_arr, parse_iso(arr.likely))
    arr_widen = est.fog_widen_minutes(4.0, arr_kind) if arr_kind else 0
    if arr_widen:
        arr = TimeRange(
            arr.earliest, arr.likely, to_ist_iso(parse_iso(arr.latest) + timedelta(minutes=arr_widen)), arr.label
        )
    inputs = [
        EstimateInput(
            "schedule",
            0,
            "on-time-so-far",
            t(lang, "in.schedule", time=ist_hhmm(sched_dep)),
            "schedule",
            deps.data.source("dgca-schedule"),
        ),
        EstimateInput(
            "live-delay",
            status.delayMinutes,
            "running-late"
            if (status.delayMinutes or 0) >= 15
            else ("on-time-so-far" if label == "live" else "no-live-data"),
            t(lang, "in.flight_live", state=status.state)
            if label == "live"
            else t(lang, "in.flight_schedule", note=status.note or note or ""),
            label,
            status.source,
        ),
    ]
    if widen and kind:
        inputs.append(
            EstimateInput(
                "route-fog",
                0,
                "fog-observed-on-route" if kind == "observed" else "fog-forecast-on-route",
                t(lang, "in.fog", kind=t(lang, f"fogkind.{kind}"), minutes=widen),
                "estimate",
                af.source if af else None,
                widenMinutes=widen,
            )
        )
    if arr_widen and arr_kind:
        inputs.append(
            EstimateInput(
                "route-fog",
                0,
                "fog-observed-on-route" if arr_kind == "observed" else "fog-forecast-on-route",
                t(lang, "in.fog_arrival", kind=t(lang, f"fogkind.{arr_kind}"), minutes=arr_widen, airport=v1.to),
                "estimate",
                af_arr.source if af_arr else None,
                widenMinutes=arr_widen,
            )
        )
    state_map = {
        "on-time": "on-time",
        "delayed": "delayed",
        "cancelled": "cancelled",
        "diverted": "diverted",
        "departed": "departed",
        "arrived": "arrived",
    }
    return LegEstimate(
        leg.id,
        "flight",
        state_map.get(status.state, "unknown"),  # type: ignore[arg-type]
        dep,
        arr,
        inputs,
        status.source or deps.data.source("dgca-schedule"),
        platform=status.platformOrGate,
        scheduledDep=v1.scheduledDep,
        scheduledArr=v1.scheduledArr,
        name=v1.name,
    )


def _airport_fog_kind(af: AirportFog | None, at: datetime) -> str | None:
    """ "observed" or "forecast" when the airport's report or forecast for the hour containing `at` is fog or dense
    fog (a TEMPO or PROB group counts), else None."""
    if af is None:
        return None
    for p in af.timeline:
        start = parse_iso(p.time)
        if start <= at < start + timedelta(hours=1):
            bad = p.band in ("fog", "dense") or (p.variation is not None and p.variation.band in ("fog", "dense"))
            return ("observed" if p.freshness == "live" else "forecast") if bad else None
    return None


def _airport_covers(af: AirportFog | None, at: datetime) -> bool:
    """Whether the airport's latest report or forecast has an hour containing `at`."""
    if af is None:
        return False
    return any(parse_iso(p.time) <= at < parse_iso(p.time) + timedelta(hours=1) for p in af.timeline)


def _needed(a: JourneyLeg, b: JourneyLeg) -> int:
    if isinstance(b, AppointmentLegInput):
        return 0
    if isinstance(b, FlightLegInput):
        if isinstance(a, FlightLegInput) and a.to == b.from_:
            return FLIGHT_CONNECTION_MINUTES  # already airside or at the terminal: not the 90 min from outside
        return est.AIRPORT_MARGIN_MINUTES
    return TRAIN_CHANGE_MINUTES


def _point(data: DataSet, leg: TrainLegInput | FlightLegInput, code: str) -> tuple[float, float] | None:
    if isinstance(leg, TrainLegInput):
        st = data.stations.get(code)
        return (st.lat, st.lon) if st is not None else None
    ap = data.airports.get(code)
    return (ap.lat, ap.lon) if ap is not None else None


def _city_transfer(a: JourneyLeg, b: JourneyLeg, data: DataSet) -> tuple[str, str] | None:
    """The arrival place and the next departure place when they differ but lie in one city (a flight into Agra
    airport, the train from Agra Cantt): the traveller must get across. A station and an airport are different places
    even under the same code (Lucknow station LKO, Lucknow airport LKO)."""
    if not isinstance(a, TrainLegInput | FlightLegInput) or not isinstance(b, TrainLegInput | FlightLegInput):
        return None
    if a.to == b.from_ and type(a) is type(b):
        return None
    pa, pb = _point(data, a, a.to), _point(data, b, b.from_)
    if pa is None or pb is None or km(pa[0], pa[1], pb[0], pb[1]) > CITY_TRANSFER_MAX_KM:
        return None
    return a.to, b.from_


def _place_label(leg: JourneyLeg, code: str, lang: Lang, name: Namer, data: DataSet | None) -> str:
    """ "Agra Cantonment (AGC)" for a station, "Agra airport (AGR)" for an airport."""
    if isinstance(leg, FlightLegInput) and data is not None and code in data.airports:
        city = airport_city(code, data.airports[code].city, lang)
        return f"{t(lang, 'place.airport', city=city)} ({code})"
    return f"{name(code, lang, getattr(leg, 'kind', None))} ({code})"


def _handovers(
    legs: list[JourneyLeg],
    estimates: dict[str, LegEstimate],
    lang: Lang,
    data: DataSet | None = None,
    names: Namer | None = None,
) -> list[Handover]:
    out: list[Handover] = []
    prev: JourneyLeg | None = None
    ground = 0
    given = False
    for leg in legs:
        if isinstance(leg, GroundLegInput):
            ground += leg.minutes
            given = True
            continue
        if prev is not None:
            transfer = None if given or data is None else _city_transfer(prev, leg, data)
            h = _handover(prev, leg, ground + (CITY_TRANSFER_MINUTES if transfer else 0), estimates, lang)
            if transfer is not None:
                place: Namer = names or (lambda code, _lang, _mode=None: code)
                h.transferMinutes = CITY_TRANSFER_MINUTES
                h.text = " ".join(
                    [
                        h.text,
                        t(
                            lang,
                            "ho.transfer",
                            a=_place_label(prev, transfer[0], lang, place, data),
                            b=_place_label(leg, transfer[1], lang, place, data),
                            minutes=CITY_TRANSFER_MINUTES,
                        ),
                    ]
                )
            elif h.neededMinutes == FLIGHT_CONNECTION_MINUTES and isinstance(leg, FlightLegInput):
                h.text = " ".join([h.text, t(lang, "ho.flight_connection", airport=leg.from_, needed=h.neededMinutes)])
            out.append(h)
        prev, ground, given = leg, 0, False
    return out


def _handover(a: JourneyLeg, b: JourneyLeg, ground: int, estimates: dict[str, LegEstimate], lang: Lang) -> Handover:
    needed = _needed(a, b)
    arr = estimates[a.id].arrive if a.id in estimates else None
    nxt: TimeRange | None
    if isinstance(b, AppointmentLegInput):
        nxt = TimeRange(b.by, b.by, b.by, "schedule")
    else:
        nxt = estimates[b.id].depart if b.id in estimates else None
    if arr is None or nxt is None:
        return Handover(a.id, b.id, "unknown", None, needed, "no-live-data", t(lang, "ho.unknown"))

    def gap(x: str, y: str) -> int:
        return round((parse_iso(y) - parse_iso(x)).total_seconds() / 60) - ground

    # The next train or flight can only leave later, never earlier than its earliest; an appointment is fixed.
    worst_case = gap(arr.latest, nxt.earliest)
    likely = gap(arr.likely, nxt.likely)
    best = gap(arr.earliest, nxt.latest)
    rng = MinutesRange(min(worst_case, likely), likely, max(best, likely))
    if rng.min >= needed + TIGHT_MARGIN_MINUTES or (rng.min >= needed and isinstance(b, AppointmentLegInput)):
        verdict, reason, text = "safe", "handover-safe", t(lang, "ho.safe", min=rng.min - needed, max=rng.max - needed)
    elif rng.likely >= needed:
        verdict, reason, text = (
            "tight",
            "handover-tight",
            t(lang, "ho.tight", likely=rng.likely - needed, min=rng.min - needed),
        )
    else:
        verdict, reason, text = "miss", "handover-miss", t(lang, "ho.miss", likely=rng.likely, needed=needed)
    if isinstance(b, AppointmentLegInput) and verdict != "safe":
        reason = "appointment-at-risk"
    return Handover(a.id, b.id, verdict, rng, needed, reason, text)  # type: ignore[arg-type]


class Namer(Protocol):
    def __call__(self, code: str, lang: Lang, mode: str | None = None) -> str: ...


def namer(deps: Deps, trains: dict[str, TrainWork]) -> Namer:
    """Station or airport name for a code. Many airport codes are also station codes (MAA is Chennai airport and Maval
    station), so a flight's place is named only from the airport table (its city) and a train's only from the station
    list or the train's schedule. Without a mode (an appointment place): station first, then airport. The code is the
    last resort."""
    halts = {h.code: h.name for w in trains.values() for h in w.halts if h.name}

    def name(code: str, lang: Lang, mode: str | None = None) -> str:
        airport = deps.data.airports.get(code)
        if mode == "flight":
            return airport_city(code, airport.city, lang) if airport is not None else code
        st = deps.data.stations.get(code)
        if lang == "hi" and st is not None and st.nameHi:
            return st.nameHi
        if st is not None:
            return st.name  # stations.json first, so a place reads the same in every trip of a list
        if code in halts:
            return halts[code]
        if mode == "train":
            return code
        return airport_city(code, airport.city, lang) if airport is not None else code

    return name


def _label(leg: JourneyLeg, lang: Lang, name: Namer, trains: dict[str, TrainWork]) -> str:
    if isinstance(leg, TrainLegInput | FlightLegInput):
        work = trains.get(leg.id)
        known = work.name if work is not None and work.name else None
        title = f"{leg.number} {known}" if known and not known.startswith(leg.number) else leg.number
        return t(lang, "label.leg", title=title, a=name(leg.from_, lang, leg.kind), b=name(leg.to, lang, leg.kind))
    if isinstance(leg, AppointmentLegInput):
        return name(leg.place, lang) if leg.place.isupper() else leg.place
    return t(lang, "label.ground")


def _weakest(
    handovers: list[Handover],
    estimates: dict[str, LegEstimate],
    legs: list[JourneyLeg],
    lang: Lang,
    name: Namer,
    trains: dict[str, TrainWork],
) -> WeakestLink | None:
    by_id = {leg.id: leg for leg in legs}
    rank = {"miss": 0, "tight": 1, "unknown": 2, "safe": 3}
    if handovers:
        h = min(handovers, key=lambda h: (rank[h.verdict], h.bufferMinutes.min if h.bufferMinutes else 0))
        target = by_id[h.toLegId]
        if isinstance(target, AppointmentLegInput):
            text = t(lang, "weak.appointment", place=_label(target, lang, name, trains), time=target.by[11:16])
        else:
            text = t(
                lang,
                "weak.handover",
                a=_label(by_id[h.fromLegId], lang, name, trains),
                b=_label(target, lang, name, trains),
            )
        return WeakestLink(h.reasonCode, text, handover=HandoverRef(h.fromLegId, h.toLegId))
    widest: tuple[int, str] | None = None
    for leg_id, e in estimates.items():
        if e.arrive:
            spread = round((parse_iso(e.arrive.latest) - parse_iso(e.arrive.earliest)).total_seconds() / 60)
            if widest is None or spread > widest[0]:
                widest = (spread, leg_id)
    if widest is None:
        return None
    e = estimates[widest[1]]
    fallback: ReasonCode = "running-late" if e.state == "delayed" else "on-time-so-far"
    reason = next((i.reasonCode for i in e.inputs if i.kind == "route-fog"), fallback)
    return WeakestLink(reason, t(lang, "weak.leg", a=_label(by_id[widest[1]], lang, name, trains)), legId=widest[1])


def _final_arrival(legs: list[JourneyLeg], estimates: dict[str, LegEstimate]) -> tuple[TimeRange, int, str, str] | None:
    for leg in reversed(legs):
        if isinstance(leg, TrainLegInput | FlightLegInput):
            e = estimates.get(leg.id)
            if e is None or e.arrive is None:
                return None
            late = 0
            if e.scheduledArr:
                late = round((parse_iso(e.arrive.likely) - parse_iso(e.scheduledArr)).total_seconds() / 60)
            return e.arrive, late, leg.to, leg.kind
    return None


def _temperature(
    first: JourneyLeg | None,
    deps: Deps,
    fog: dict[str, AirportFog],
    route_fog: list[RouteFogStop],
    now: datetime,
    lang: Lang,
    fetched: bool = True,
) -> tuple[Temperature | None, TemperatureNote | None]:
    """Temperature outside at the start, from the airport giving the first stop's live fog reading (the nearest one
    that reported in the last 3 hours, in the weather just fetched), or why there is none. It never says an airport
    did not report unless the fetch just made shows that."""
    if first is None:
        return None, None
    stop = next((s for s in route_fog if s.legId == first.id), None)
    if stop is None:
        return None, None
    if not fetched:
        return None, TemperatureNote("weather-unavailable", t(lang, "rf.weather-unavailable"))
    if stop.airport is None:
        return None, TemperatureNote(
            "no-fog-reading-near",
            t(lang, "temp.none-near", km=round(FAR_LIMIT_KM), hours=round(RECENT_REPORT_HOURS)),
        )
    af = fog.get(stop.airport.iata)
    city = airport_city(stop.airport.iata, stop.airport.city or stop.airport.name, lang)
    if af is None or not af.rawObservation or not af.observedAt:
        return None, TemperatureNote("no-temperature-report", t(lang, "temp.none", city=city))
    try:
        fields = parse_fields(af.rawObservation, parse_iso(af.observedAt))
    except Exception:  # an unreadable report gives no temperature, nothing else changes
        fields = None
    if fields is None or fields.temperatureC is None:
        return None, TemperatureNote("no-temperature-report", t(lang, "temp.none", city=city))
    temp = Temperature(fields.temperatureC, af.observedAt, stop.airport.iata, "live", af.source)
    if "airport-far" in stop.caveats:
        km = round(stop.distanceKm or 0)
        return temp, TemperatureNote("airport-far", t(lang, "temp.far", city=city, km=km))
    return temp, None


def _spoken(
    estimates: dict[str, LegEstimate],
    trains: dict[str, TrainWork],
    leave: LeaveHome | None,
    move: dict[Lang, Move],
    route_fog: list[RouteFogStop],
    final: tuple[TimeRange, int, str, str] | None,
    deps: Deps,
    headline: dict[Lang, str] | None = None,
    check_say: dict[Lang, str] | None = None,
) -> Spoken:
    """Verdict headline first, then the arrival, the leave time, the check line, then the estimates caveat."""
    out: dict[Lang, list[str]] = {"en": [], "hi": []}
    for lang in ("en", "hi"):
        if headline is not None:
            out[lang].append(headline[lang])
        if final is not None:
            a = final[0]
            out[lang].append(
                t(
                    lang,
                    "say.arrive",
                    place=namer(deps, trains)(final[2], lang, final[3]),
                    likely=a.likely[11:16],
                    earliest=a.earliest[11:16],
                    latest=a.latest[11:16],
                )
            )
        if leave is not None and move[lang].kind != "cannot-assess":
            out[lang].append(t(lang, "say.leave", latest=leave.range.latest[11:16]))
        if check_say is not None:
            out[lang].append(check_say[lang])
        if move[lang].kind != "cannot-assess":  # no "estimates" tail after "we could not read the train"
            out[lang].append(t(lang, "say.estimate"))
    en, hi = speech_times(" ".join(out["en"]), "en"), speech_times(" ".join(out["hi"]), "hi")
    key = hashlib.sha256(json.dumps([en, hi], ensure_ascii=False).encode()).hexdigest()[:24]
    deps.store.put("speak-text", key, {"en": en, "hi": hi}, SPEAK_TTL_SECONDS)
    return Spoken(en, hi, key)


HHMM = re.compile(r"\b([01]\d|2[0-3]):([0-5]\d)\b")


def speech_times(text: str, lang: Lang) -> str:
    """HH:MM in a spoken sentence as a 12-hour time read naturally: "1:12 am", "7:31 am"; in Hindi with the part of
    the day before it ("रात 1:12", "सुबह 7:31")."""

    def say(m: re.Match[str]) -> str:
        h, minute = int(m.group(1)), m.group(2)
        twelve = h % 12 or 12
        clock = f"{twelve}:{minute}" if minute != "00" else f"{twelve}"
        if lang == "en":
            return f"{clock} {'am' if h < 12 else 'pm'}"
        part = "रात" if h < 4 or h >= 20 else "सुबह" if h < 12 else "दोपहर" if h < 16 else "शाम"
        return f"{part} {clock} बजे" if minute == "00" else f"{part} {clock}"

    return HHMM.sub(say, text)


def _ev(stop: RouteFogStop) -> str | None:
    from foglink.v2.routefog import evidence

    return evidence(stop)


def _sources(
    estimates: dict[str, LegEstimate], route_fog: list[RouteFogStop], temp: Temperature | None, deps: Deps
) -> list[SourceRef]:
    seen: dict[str, SourceRef] = {}
    for e in estimates.values():
        if e.source:
            seen.setdefault(e.source.id, e.source)
        for i in e.inputs:
            if i.source:
                seen.setdefault(i.source.id, i.source)
    for s in route_fog:
        for src in s.sources:
            seen.setdefault(src.id, src)
    if temp:
        seen.setdefault(temp.source.id, temp.source)
    # Station names, Hindi names, positions and fog airports come from stations.json: print its credits.
    # Airport positions (the distances shown) come from airports.json, built from OurAirports.
    if any(s.airport is not None or s.historyAirport is not None for s in route_fog):
        found = deps.data.source("ourairports")
        if found is not None:
            seen.setdefault(found.id, found)
    if any(s.code in deps.data.stations for s in route_fog):
        for source_id in STATION_SOURCE_IDS:
            found = deps.data.source(source_id)
            if found is not None:
                seen.setdefault(found.id, found)
    return list(seen.values())


def _resolved(journey: Journey, estimates: dict[str, LegEstimate]) -> Journey:
    legs: list[JourneyLeg] = []
    for leg in journey.legs:
        e = estimates.get(leg.id)
        if isinstance(leg, TrainLegInput | FlightLegInput) and e is not None:
            leg = replace(
                leg, scheduledDep=leg.scheduledDep or e.scheduledDep, scheduledArr=leg.scheduledArr or e.scheduledArr
            )
        legs.append(leg)
    return replace(journey, legs=legs)
