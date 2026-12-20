"""v2 service functions behind /api/v2: request checks, the assessment, station board, search, alternatives and the
receiver share. Plain code; RailRadar reads go through RailRadarData's cache and budget."""

from __future__ import annotations

import re
import secrets
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any

from foglink.adapters.railradar_v2 import SOURCE as RR_SOURCE
from foglink.adapters.railradar_v2 import RailRadarData
from foglink.api.requests import BadRequest
from foglink.engine.contract import Lang, SourceRef, Station
from foglink.engine.decode import from_json
from foglink.engine.timeutil import IST, parse_iso, to_ist_iso
from foglink.v2.assess import Deps, assess
from foglink.v2.model import (
    Alternatives,
    AppointmentLegInput,
    BoardStation,
    BoardTrain,
    FlightLegInput,
    GroundLegInput,
    Journey,
    JourneyAssessment,
    Label,
    ParseResult,
    ReceiverRisk,
    ReceiverView,
    StationBoard,
    TimeRange,
    TrainAlternative,
    TrainLegInput,
)
from foglink.v2.stations import OUR_ALIASES, current_code, nearby_on_route
from foglink.v2.text import t

TRAIN_RE = re.compile(r"^\d{5}$")
STATION_RE = re.compile(r"^[A-Z]{1,6}$")
FLIGHT_RE = re.compile(r"^[A-Z0-9]{2} ?\d{1,4}$")
IATA_RE = re.compile(r"^[A-Z]{3}$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
SHARE_RE = re.compile(r"^[a-z0-9]{8}$")
SHARE_TTL_SECONDS = 3 * 24 * 3600
MAX_LEGS = 8
LATE_FROM_MINUTES = 15


def _iso(text: str, field: str) -> datetime:
    try:
        value = parse_iso(text)
    except (ValueError, TypeError) as e:
        raise BadRequest(f"{field} must be an ISO time with offset") from e
    if value.tzinfo is None:
        raise BadRequest(f"{field} must carry a UTC offset")
    return value


def journey_from_body(body: Any, today: date, aliases: Mapping[str, str] | None = None) -> Journey:
    """Strict decode plus range checks. Codes are upper-cased; nothing personal is accepted (no name fields)."""
    if not isinstance(body, dict) or set(body) - {"journey"}:
        raise BadRequest("Body must be { journey }")
    raw = body.get("journey")
    if not isinstance(raw, dict):
        raise BadRequest("journey is required")
    legs = raw.get("legs")
    if isinstance(legs, list):
        for leg in legs:
            if isinstance(leg, dict):
                for k in ("from", "to", "number"):
                    if isinstance(leg.get(k), str):
                        leg[k] = leg[k].strip().upper()
                if leg.get("kind") == "train":
                    for k in ("from", "to"):
                        if isinstance(leg.get(k), str):
                            renamed = current_code(leg[k], OUR_ALIASES if aliases is None else aliases)
                            if renamed != leg[k]:
                                leg.pop(f"{k}Name", None)  # a name sent with the old code no longer applies
                                leg.pop(f"{k}NameHi", None)
                            leg[k] = renamed
    journey = from_json(Journey, raw, "$.journey", strict=True)
    if not 1 <= len(journey.legs) <= MAX_LEGS:
        raise BadRequest(f"journey.legs must have 1 to {MAX_LEGS} legs")
    if not 0 <= journey.homeToFirstMinutes <= 600:
        raise BadRequest("homeToFirstMinutes must be 0 to 600")
    ids = set()
    for i, leg in enumerate(journey.legs):
        where = f"journey.legs[{i}]"
        if not ID_RE.fullmatch(leg.id) or leg.id in ids:
            raise BadRequest(f"{where}.id must be unique, 1-20 letters, digits, - or _")
        ids.add(leg.id)
        if isinstance(leg, TrainLegInput):
            if not TRAIN_RE.fullmatch(leg.number):
                raise BadRequest(f"{where}.number must be a 5-digit train number")
            for code in (leg.from_, leg.to):
                if not STATION_RE.fullmatch(code):
                    raise BadRequest(f"{where}: station codes are 1-6 capital letters")
            _date(leg.date, today, where)
        elif isinstance(leg, FlightLegInput):
            if not FLIGHT_RE.fullmatch(leg.number):
                raise BadRequest(f"{where}.number must be a flight number like 6E 2135")
            for code in (leg.from_, leg.to):
                if not IATA_RE.fullmatch(code):
                    raise BadRequest(f"{where}: airports are 3-letter IATA codes")
            _date(leg.date, today, where)
        elif isinstance(leg, AppointmentLegInput):
            if not 1 <= len(leg.place) <= 80:
                raise BadRequest(f"{where}.place must be 1-80 characters")
            _iso(leg.by, f"{where}.by")
        elif isinstance(leg, GroundLegInput) and not 0 <= leg.minutes <= 600:
            raise BadRequest(f"{where}.minutes must be 0 to 600")
        for key in ("scheduledDep", "scheduledArr"):
            value = getattr(leg, key, None)
            if value:
                _iso(value, f"{where}.{key}")
    return journey


def _date(text: str, today: date, where: str) -> None:
    try:
        d = date.fromisoformat(text)
    except ValueError as e:
        raise BadRequest(f"{where}.date must be YYYY-MM-DD") from e
    if not today - timedelta(days=2) <= d <= today + timedelta(days=30):
        raise BadRequest(f"{where}.date must be within 2 days back and 30 days ahead")


def run_assessment(journey: Journey, deps: Deps) -> JourneyAssessment:
    return assess(journey, deps)


# ---------- station board ----------


def _osm(stations: Mapping[str, Station] | None, code: str) -> SourceRef | None:
    """The OpenStreetMap credit when the board shows a Hindi station name from stations.json."""
    st = (stations or {}).get(code)
    if st is None or not st.nameHi:
        return None
    return SourceRef(
        "osm",
        "Station locations and Hindi names: © OpenStreetMap contributors (ODbL)",
        "https://www.openstreetmap.org/copyright",
        "history",
    )


def _board_time(start: Any, hhmm: Any, day: Any, stop: dict[str, Any], arrival: bool) -> str | None:
    """A board's "23:35" as a full IST time: the run's start date plus the stop's day. An arrival later on the
    clock than the departure, with only one day given, was the evening before (a halt across midnight)."""
    if not isinstance(start, str) or not isinstance(hhmm, str) or not re.fullmatch(r"\d{2}:\d{2}", hhmm):
        return None
    try:
        first = date.fromisoformat(start)
    except ValueError:
        return None
    n = day if isinstance(day, int) else stop.get("day")
    if not isinstance(n, int):
        return None
    if arrival and not isinstance(day, int) and isinstance(stop.get("departure"), str) and hhmm > stop["departure"]:
        n -= 1
    h, m = (int(x) for x in hhmm.split(":"))
    return to_ist_iso(datetime(first.year, first.month, first.day, h, m, tzinfo=IST) + timedelta(days=n - 1))


def station_board(
    rail: RailRadarData,
    code: str,
    hours: int,
    lang: Lang,
    client: str | None,
    stations: Mapping[str, Station] | None = None,
) -> StationBoard:
    code = code.strip().upper()
    if not STATION_RE.fullmatch(code):
        raise BadRequest("a station code is 1-6 capital letters")
    if hours not in (2, 4, 6, 8):
        raise BadRequest("hours must be 2, 4, 6 or 8")
    data, fetched = rail.station_board(code, hours, client)
    station = data.get("station") or {}
    trains: list[BoardTrain] = []
    for item in data.get("trains") or []:
        tr, stop, live = item.get("train") or {}, item.get("stop") or {}, item.get("live") or {}
        delay = live.get("delayMinutes")
        kind = live.get("type")
        state = (
            "cancelled"
            if kind == "cancelled"
            else "departed"
            if kind == "departed"
            else "delayed"
            if isinstance(delay, int) and delay >= LATE_FROM_MINUTES
            else "on-time"
            if isinstance(delay, int)
            else "unknown"
        )
        trains.append(
            BoardTrain(
                number=str(tr.get("number", "")),
                scheduledArr=stop.get("arrival"),
                scheduledDep=stop.get("departure"),
                expectedArr=live.get("expectedArrivalTime"),
                expectedDep=live.get("expectedDepartureTime"),
                delayMinutes=delay if isinstance(delay, int) else None,
                state=state,  # type: ignore[arg-type]
                name=tr.get("name"),
                platform=stop.get("platform"),
                scheduledArrAt=_board_time(
                    live.get("startDate"), stop.get("arrival"), stop.get("arrivalDay"), stop, True
                ),
                scheduledDepAt=_board_time(
                    live.get("startDate"), stop.get("departure"), stop.get("departureDay"), stop, False
                ),
            )
        )
    delays = [x.delayMinutes for x in trains if x.delayMinutes is not None and x.state != "cancelled"]
    return StationBoard(
        # Hindi station name from stations.json (no extra RailRadar call); train names stay as RailRadar gives them.
        station=BoardStation(
            code,
            str(station.get("name") or code),
            nameHi=(stations or {}).get(code).nameHi if (stations or {}).get(code) is not None else None,  # type: ignore[union-attr]
        ),
        windowHours=hours,
        trains=trains,
        lateCount=sum(1 for d in delays if d >= LATE_FROM_MINUTES),
        worstDelayMinutes=max(delays) if delays else None,
        fetchedAt=fetched,
        label="live",
        source=RR_SOURCE,
        sources=[RR_SOURCE, *([osm] if (osm := _osm(stations, code)) is not None else [])],
    )


# ---------- search ----------


# ---------- alternatives ----------


def alternatives(
    rail: RailRadarData,
    origin: str,
    destination: str,
    day: date,
    after: datetime,
    need_by: datetime | None,
    leg_id: str | None,
    client: str | None,
    use_live: bool = True,
    reasons: dict[str, int] | None = None,
) -> Alternatives:
    """Trains between two stations after `after`. With `use_live`, today's live status rules out trains not running or
    cancelled; without it (a date beyond tomorrow) the timetable's running days do, and every train is labelled
    schedule. `reasons` counts why trains were left out, for the log when nothing comes back."""
    skipped = reasons if reasons is not None else {}
    if after.tzinfo is None or (need_by is not None and need_by.tzinfo is None):
        raise BadRequest("after and needBy must carry a UTC offset, e.g. +05:30")
    origin, destination = origin.strip().upper(), destination.strip().upper()
    for code in (origin, destination):
        if not STATION_RE.fullmatch(code):
            raise BadRequest("station codes are 1-6 capital letters")
    data, _ = rail.between(origin, destination, day.isoformat(), client, live=use_live)
    out: list[TrainAlternative] = []
    for item in (data or {}).get("trains") or []:
        tr, frm, to, live = (
            item.get("train") or {},
            item.get("from") or {},
            item.get("to") or {},
            item.get("live") or {},
        )
        if not frm.get("departure") or not to.get("arrival"):
            skipped["no-times"] = skipped.get("no-times", 0) + 1
            continue
        if use_live and live.get("type") in ("not-running", "cancelled"):
            skipped[str(live.get("type"))] = skipped.get(str(live.get("type")), 0) + 1
            continue
        if not use_live and not _runs_on(tr, day.weekday()):
            skipped["not-that-weekday"] = skipped.get("not-that-weekday", 0) + 1
            continue
        dep = _clock(day, frm["departure"], 1)
        arr = _clock(day, to["arrival"], 1 + int(to.get("day", 1)) - int(frm.get("day", 1)))
        delay = live.get("delayMinutes") if use_live and isinstance(live.get("delayMinutes"), int) else None
        exp_dep = parse_iso(live["expectedDepartureTime"]) if use_live and live.get("expectedDepartureTime") else dep
        if exp_dep < after:
            skipped["before-after"] = skipped.get("before-after", 0) + 1
            continue
        exp_arr = arr + timedelta(minutes=delay or 0)
        label: Label = "live" if delay is not None else "schedule"
        spare = round((need_by - exp_arr).total_seconds() / 60) if need_by else None
        out.append(
            TrainAlternative(
                number=str(tr.get("number", "")),
                from_=str(frm.get("code", origin)),
                to=str(to.get("code", destination)),
                depart=TimeRange(to_ist_iso(exp_dep), to_ist_iso(exp_dep), to_ist_iso(exp_dep), label),
                arrive=TimeRange(
                    to_ist_iso(exp_arr), to_ist_iso(exp_arr), to_ist_iso(exp_arr + timedelta(minutes=10)), label
                ),
                liveDelayMinutes=delay,
                spareMinutes=spare,
                replacesLegId=leg_id or "",
                label=label,
                source=RR_SOURCE,
                name=tr.get("name"),
            )
        )
    out.sort(key=lambda a: a.arrive.likely if a.arrive else "")
    return Alternatives(leg_id, out[:6], [], [RR_SOURCE])


def _runs_on(train: dict[str, Any], weekday: int) -> bool:
    """Whether the timetable runs the train on that weekday (0 = Monday): `runDays` ("mon", "Mon", "monday") or the
    `runningDaysBitmap` (bit 0 = Monday). Unknown running days count as running."""
    days = train.get("runDays")
    if isinstance(days, list) and days:
        names = {str(d).strip().lower()[:3] for d in days}
        return ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[weekday] in names
    bitmap = train.get("runningDaysBitmap")
    if isinstance(bitmap, int) and bitmap > 0:
        return bool(bitmap & (1 << weekday))
    return True


def _clock(day: date, hhmm: str, day_no: int) -> datetime:
    h, m = (int(x) for x in hhmm.split(":")[:2])
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST) + timedelta(days=day_no - 1)


# ---------- share (receiver view) ----------


def create_share(store: Any, journey: Journey) -> str:
    code = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))
    from foglink.engine.contract import to_json

    store.put("share", code, {"journey": to_json(journey)}, SHARE_TTL_SECONDS)
    return code


def load_share(store: Any, code: str) -> Journey:
    from foglink.service import NotFound

    if not SHARE_RE.fullmatch(code):
        raise NotFound("share not found")
    hit = store.get("share", code)
    if hit is None:
        raise NotFound("share not found")
    return from_json(Journey, hit["journey"], strict=True)


def receiver_view(code: str, a: JourneyAssessment, travel: int | None, lang: Lang) -> ReceiverView:
    r = a.receiver
    arrival = r.arrival if r else None
    leave_at = None
    if arrival is not None and travel is not None:
        d = timedelta(minutes=travel)
        leave_at = TimeRange(
            to_ist_iso(parse_iso(arrival.earliest) - d),
            to_ist_iso(parse_iso(arrival.likely) - d),
            to_ist_iso(parse_iso(arrival.latest) - d),
            "estimate",
        )
    last = next((leg for leg in reversed(a.legs) if leg.kind in ("train", "flight")), None)
    if arrival is None:
        text = t(lang, "recv.unknown")
    else:
        text = t(
            lang,
            "recv.text",
            place=(f"{r.placeName} ({r.place})" if r.placeName and r.placeName != r.place else r.place) if r else "",
            likely=arrival.likely[11:16],
            earliest=arrival.earliest[11:16],
            latest=arrival.latest[11:16],
        )
        if leave_at is not None:
            text += t(
                lang,
                "recv.leave",
                for_likely=leave_at.likely[11:16],
                likely=arrival.likely[11:16],
                earliest=arrival.earliest[11:16],
                for_earliest=leave_at.earliest[11:16],
            )
    return ReceiverView(
        code=code,
        place=r.place if r else "",
        arrival=arrival,
        leaveAt=leave_at,
        state=last.state if last else "unknown",
        updatedAt=a.generatedAt,
        lang=lang,
        text=text,
        sources=a.sources,
        placeName=r.placeName if r else None,
        risk=_receiver_risk(a),
    )


RECEIVER_RISK_KINDS = ("diverted", "cancellation", "long-delay")


def _receiver_risk(a: JourneyAssessment) -> ReceiverRisk | None:
    """The top medium or high risk to the arrival the receiver is meeting: the last leg's cancellation, diversion or
    long delay, or a tight or missed change into that leg. Already in the receiver's language (assessed in it)."""
    last = next((leg for leg in reversed(a.legs) if leg.kind in ("train", "flight")), None)
    if last is None or not a.risks:
        return None
    for risk in a.risks:  # ranked
        if risk.level == "low":
            continue
        on_last = risk.legId == last.legId and risk.kind in RECEIVER_RISK_KINDS
        into_last = risk.kind == "tight-change" and risk.handover is not None and risk.handover.toLegId == last.legId
        if on_last or into_last:
            return ReceiverRisk(risk.level, risk.text)
    return None


# ---------- parse results fitted to a train's real stops ----------


def fit_to_schedule(
    result: ParseResult, rail: RailRadarData, stations: Mapping[str, Station], lang: Lang
) -> ParseResult:
    """When the text named a city's station the train does not use ("Lucknow" read as Lucknow Charbagh for a train
    that stops at Lucknow Junction), and the train's schedule is already cached, use the station of the same city
    that the train stops at. No RailRadar call is made here."""
    for leg in result.legs:
        if not isinstance(leg, TrainLegInput) or not TRAIN_RE.fullmatch(leg.number or ""):
            continue
        hit = rail.cached_value("rr-schedule", leg.number)
        if not isinstance(hit, dict):
            continue
        route = [
            (
                str((r.get("station") or {}).get("code", "")).upper(),
                (r.get("station") or {}).get("lat"),
                (r.get("station") or {}).get("lng"),
            )
            for r in hit.get("route") or []
            if r.get("isHalt") is not False
        ]
        codes = [c for c, _, _ in route]
        for attr, field in (("from_", "from"), ("to", "to")):
            asked = getattr(leg, attr)
            if not asked or asked in codes:
                continue
            better = nearby_on_route(asked, route, stations)
            if better is None:
                continue
            setattr(leg, attr, better)
            # The names travel with the code: never "LJN" shown as "Lucknow Charbagh".
            new_station = stations.get(better)
            prefix = "from" if attr == "from_" else "to"
            setattr(leg, f"{prefix}Name", new_station.name if new_station is not None else None)
            setattr(leg, f"{prefix}NameHi", getattr(new_station, "nameHi", None) or None)
            for f in result.fields:
                if f.legId == leg.id and f.field == field:
                    f.value, f.confidence = better, "medium"
            old = stations[asked].name if asked in stations else asked
            new = stations[better].name if better in stations else better
            if lang == "hi":
                old = getattr(stations.get(asked), "nameHi", None) or old
                new = getattr(stations.get(better), "nameHi", None) or new
            result.notes.append(t(lang, "fit.changed", old=old, new=new, number=leg.number))
    return result
