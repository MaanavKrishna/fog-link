"""Request validation: every value a caller sends is checked against a known format and a size limit before any
code, cache key or outside call sees it. Messages name the field and never echo more than a short prefix."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

from foglink.engine.contract import Lang, Leg, TripAssessment
from foglink.engine.decode import from_json
from foglink.engine.timeutil import IST, parse_iso

MAX_LEGS = 6
MAX_TICKET_CHARS = 5000
MAX_AIRPORTS = 10
MAX_LEG_HOURS = 96  # the longest Indian train runs are about three days
PAST_DAYS = 3  # a leg may have started up to this long ago
FUTURE_DAYS = 400  # the DGCA winter schedule runs to March 2027
MAX_FARE = 1_000_000

CODE_RE = re.compile(r"^[A-Z0-9]{2,5}$")  # station codes (2-5) and airport codes (3 or 4)
ICAO_RE = re.compile(r"^[A-Z]{4}$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
NUMBER_RE = re.compile(r"^[A-Za-z0-9 -]{1,20}$")
TRAIN_NUMBER_RE = re.compile(r"^\d{5}$")
FLIGHT_NUMBER_RE = re.compile(r"^[A-Z0-9]{2}[ -]?\d{1,4}[A-Z]?$")
TEXT_LIMITS = {"name": 80, "fromName": 80, "toName": 80, "classOrFare": 40}


class BadRequest(ValueError):
    """The request is malformed. The message is safe to show."""


def _short(value: object) -> str:
    return repr(value)[:40]


def lang_of(value: object) -> Lang:
    if value is None or value == "en":
        return "en"
    if value == "hi":
        return "hi"
    raise BadRequest("lang must be 'en' or 'hi'")


def code(value: str, field: str) -> str:
    upper = value.strip().upper()
    if not CODE_RE.fullmatch(upper):
        raise BadRequest(f"{field}: {_short(value)} is not a station or airport code")
    return upper


def number(value: str) -> str:
    cleaned = value.strip()
    if not NUMBER_RE.fullmatch(cleaned):
        raise BadRequest(f"number: {_short(value)} is not a train or flight number")
    return cleaned


def icao(value: str) -> str:
    upper = value.strip().upper()
    if not ICAO_RE.fullmatch(upper):
        raise BadRequest(f"icao: {_short(value)} is not a four-letter ICAO code")
    return upper


def airport_list(value: str) -> list[str]:
    codes = [code(c, "airports") for c in value.split(",") if c.strip()]
    if not 1 <= len(codes) <= MAX_AIRPORTS:
        raise BadRequest(f"airports: give between 1 and {MAX_AIRPORTS} codes")
    return codes


def plan_date(value: date, today: date) -> date:
    if not today - timedelta(days=1) <= value <= today + timedelta(days=FUTURE_DAYS):
        raise BadRequest(f"date must be between yesterday and {FUTURE_DAYS} days ahead")
    return value


def _check_leg(i: int, leg: Leg, now: datetime) -> Leg:
    where = f"$.legs[{i}]"
    if not ID_RE.fullmatch(leg.id):
        raise BadRequest(f"{where}.id: letters, digits, '-' and '_' only, at most 40")
    if not NUMBER_RE.fullmatch(leg.number):
        raise BadRequest(f"{where}.number: {_short(leg.number)} is not a train or flight number")
    for field, limit in TEXT_LIMITS.items():
        text = getattr(leg, field)
        if text is not None and len(text) > limit:
            raise BadRequest(f"{where}.{field}: at most {limit} characters")
    if leg.farePaid is not None and not 0 <= leg.farePaid <= MAX_FARE:
        raise BadRequest(f"{where}.farePaid: must be between 0 and {MAX_FARE}")
    times = []
    for field in ("scheduledDep", "scheduledArr"):
        value = getattr(leg, field)
        try:
            times.append(parse_iso(value))
        except ValueError as e:
            raise BadRequest(f"{where}.{field}: {_short(value)} is not an ISO 8601 time") from e
    dep, arr = times
    if arr <= dep:
        raise BadRequest(f"{where}: scheduledArr must be after scheduledDep")
    if arr - dep > timedelta(hours=MAX_LEG_HOURS):
        raise BadRequest(f"{where}: a leg can last at most {MAX_LEG_HOURS} hours")
    if not now - timedelta(days=PAST_DAYS) <= dep <= now + timedelta(days=FUTURE_DAYS):
        raise BadRequest(f"{where}.scheduledDep: must be between {PAST_DAYS} days ago and {FUTURE_DAYS} days ahead")
    from_, to = code(leg.from_, f"{where}.from"), code(leg.to, f"{where}.to")
    return replace(leg, from_=from_, to=to)


MAX_ASSUMED_DELAY = 1440


def assumed_delays(value: object, legs: list[Leg]) -> dict[str, int]:
    """`assumeDelayMinutes`: a what-if delay (0 to 1440) for any of the request's own legs."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise BadRequest("assumeDelayMinutes must be an object of leg id to minutes")
    ids = {leg.id for leg in legs}
    out: dict[str, int] = {}
    for key, minutes in value.items():
        if key not in ids:
            raise BadRequest(f"assumeDelayMinutes: {_short(key)} is not one of the legs")
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 0 <= minutes <= MAX_ASSUMED_DELAY:
            raise BadRequest(f"assumeDelayMinutes.{key}: a whole number from 0 to {MAX_ASSUMED_DELAY}")
        out[key] = minutes
    return out


def assess_request(body: dict[str, Any], now: datetime) -> tuple[list[Leg], int | None, Lang]:
    _only(body, {"legs", "transferMinutes", "lang", "assumeDelayMinutes"})
    raw_legs = body.get("legs")
    if not isinstance(raw_legs, list) or not 1 <= len(raw_legs) <= MAX_LEGS:
        raise BadRequest(f"$.legs: give between 1 and {MAX_LEGS} legs")
    legs = [_check_leg(i, leg, now) for i, leg in enumerate(from_json(list[Leg], raw_legs, "$.legs", strict=True))]
    if len({leg.id for leg in legs}) != len(legs):
        raise BadRequest("$.legs: leg ids must be unique")
    transfer = body.get("transferMinutes")
    if transfer is not None and (
        not isinstance(transfer, int) or isinstance(transfer, bool) or not 0 <= transfer <= 1440
    ):
        raise BadRequest("transferMinutes must be a whole number from 0 to 1440")
    return legs, transfer, lang_of(body.get("lang"))


def ticket_request(body: dict[str, Any]) -> tuple[str, Lang]:
    _only(body, {"text", "lang"})
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        raise BadRequest("text must be a non-empty string")
    if len(text) > MAX_TICKET_CHARS:
        raise BadRequest(f"text must be at most {MAX_TICKET_CHARS} characters")
    return text, lang_of(body.get("lang"))


def explain_request(
    body: dict[str, Any], now: datetime
) -> tuple[TripAssessment | None, tuple[list[Leg], int | None] | None, Lang]:
    """Either `trip` (legs the server assesses itself) or `assessment` (an earlier answer sent back, explained from
    the template only). Exactly one must be given."""
    _only(body, {"assessment", "trip", "lang"})
    lang = lang_of(body.get("lang"))
    if ("trip" in body) == ("assessment" in body):
        raise BadRequest("give either trip or assessment")
    if "trip" in body:
        trip = body["trip"]
        if not isinstance(trip, dict):
            raise BadRequest("$.trip: expected an object")
        legs, transfer, _ = assess_request(trip, now)
        return None, (legs, transfer), lang
    assessment = from_json(TripAssessment, body.get("assessment"), "$.assessment", strict=True)
    if not 1 <= len(assessment.legs) <= MAX_LEGS:
        raise BadRequest(f"$.assessment.legs: between 1 and {MAX_LEGS} legs")
    for i, leg in enumerate(assessment.legs):
        _check_leg(i, leg, now)
    for i, action in enumerate(assessment.actions):
        if action.deadline is not None:
            _time(action.deadline, f"$.assessment.actions[{i}].deadline")
    for i, right in enumerate(assessment.rights):
        if right.deadline is not None:
            _time(right.deadline, f"$.assessment.rights[{i}].deadline")
    return assessment, None, lang


def _time(value: str, where: str) -> None:
    try:
        parse_iso(value)
    except ValueError as e:
        raise BadRequest(f"{where}: {_short(value)} is not an ISO 8601 time") from e


WATCH_ID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{20,100}")
MAX_EMAIL_CHARS = 254


def watch_request(body: dict[str, Any], now: datetime) -> tuple[list[Leg], int | None, Lang, str]:
    """A watch needs a trip and an address. The address is checked by the watch service and never echoed back."""
    _only(body, {"trip", "email", "lang"})
    trip = body.get("trip")
    if not isinstance(trip, dict):
        raise BadRequest("$.trip: expected an object")
    legs, transfer, _ = assess_request(trip, now)
    _watchable(legs, now)
    email = body.get("email")
    if not isinstance(email, str) or not 3 <= len(email) <= MAX_EMAIL_CHARS:
        raise BadRequest("email: expected an address")
    return legs, transfer, lang_of(body.get("lang")), email


WATCH_HORIZON_DAYS = 14  # a watch is for a trip coming up soon, not a standing subscription
WATCH_MAX_SPAN_HOURS = 96


def _watchable(legs: list[Leg], now: datetime) -> None:
    """Stricter than an assessment, because a watch sends email and runs checks for its whole life: real train
    (five digits) and flight numbers only, legs in order without overlap, starting within two weeks, at most four
    days end to end."""
    for i, leg in enumerate(legs):
        ok = TRAIN_NUMBER_RE.fullmatch(leg.number) if leg.mode == "train" else FLIGHT_NUMBER_RE.fullmatch(leg.number)
        if not ok:
            raise BadRequest(f"$.trip.legs[{i}].number: a watch needs a real {leg.mode} number")
    times = [(parse_iso(leg.scheduledDep), parse_iso(leg.scheduledArr)) for leg in legs]
    for i in range(1, len(times)):
        if times[i][0] < times[i - 1][1]:
            raise BadRequest(f"$.trip.legs[{i}]: must leave after the previous leg arrives")
    if times[0][0] > now + timedelta(days=WATCH_HORIZON_DAYS):
        raise BadRequest(f"a watch can start at most {WATCH_HORIZON_DAYS} days before the trip")
    if times[-1][1] - times[0][0] > timedelta(hours=WATCH_MAX_SPAN_HOURS):
        raise BadRequest(f"a watched trip can last at most {WATCH_MAX_SPAN_HOURS} hours")


def watch_id(value: str) -> str:
    if not WATCH_ID_RE.fullmatch(value):
        raise BadRequest("not a watch id")
    return value


def watch_token(value: object) -> str:
    if not isinstance(value, str) or not TOKEN_RE.fullmatch(value):
        raise BadRequest("token: missing or malformed")
    return value


def _only(body: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(str(k) for k in body if k not in allowed)
    if unknown:
        raise BadRequest(f"$: unknown field {unknown[0][:40]!r}")


def today_ist(now: datetime) -> date:
    return now.astimezone(IST).date()
