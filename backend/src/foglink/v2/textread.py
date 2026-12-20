"""The text-model reader: Amazon Nova Lite on Amazon Bedrock turns free text (a paste, an itinerary, a voice
transcript, ticket text) into a list of legs. The model only READS.

Order: personal details are removed first with the same remover as the rule parser (names, PNRs, booking
references, phones, emails never reach the model); the model answers strict JSON; plain code then validates every
field (number shapes, real dates in a sane window, valid times, codes or names resolved by the mode-aware place
lookup). Anything invalid, a timeout, an error, a throttle, zero legs or the token allowance used up: the caller uses
the rule parser. The model never decides a rule, score, verdict or deadline. Input text is never logged.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Protocol

from foglink.adapters.http import Budget, BudgetExhausted
from foglink.engine.contract import Lang
from foglink.engine.timeutil import IST, to_ist_iso
from foglink.store.base import Store
from foglink.v2.model import (
    AppointmentLegInput,
    FlightLegInput,
    JourneyLeg,
    ParseField,
    ParseResult,
    TrainLegInput,
)
from foglink.v2.parse import (
    _TIME_RE,
    _WHAT_MAP,
    AirportLike,
    StationLike,
    _find_times,
    _only_purpose,
    _Places,
    _time_value,
    scrub,
)
from foglink.v2.stations import OUR_ALIASES, current_code

MODEL_INPUT_MAX_CHARS = 4000
MODEL_MAX_TOKENS = 800
MODEL_TIMEOUT_SECONDS = 6
DAILY_TOKENS = 1_000_000  # across all visitors; over it, rules only
PER_CLIENT_DAILY_TOKENS = 20_000
MONTHLY_TOKENS = 12_000_000
TOKENS_RESERVED_PER_CALL = 2_000  # checked before a call: input (capped) plus the output limit
DATE_WINDOW = (-2, 30)  # the same window the assess endpoint accepts
DEFAULT_REGION = "ap-south-1"

TRAIN_RE = re.compile(r"^\d{5}$")
FLIGHT_RE = re.compile(r"^([A-Z0-9]{2}) ?(\d{1,4})$")
HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

SYSTEM = (
    "You read Indian travel text and return ONLY a JSON object: no prose, no code fence. Shape: "
    '{"legs":[{"mode":"train"|"flight","number":"12230" or "6E 941","fromCode":"","fromName":"","toCode":"",'
    '"toName":"","date":"YYYY-MM-DD","depart":"HH:MM","arrive":"HH:MM","arriveDayOffset":0}],'
    '"mustBeAt":{"place":"","time":"HH:MM","date":"YYYY-MM-DD"}|null,"homeMinutes":null}. '
    "One entry per numbered train or flight, in travel order. Never invent a number, code, date or time: use null "
    "when the text does not give it. Dates are ISO YYYY-MM-DD; a date written without a year is the next one on or "
    "after today. Times are 24-hour HH:MM or null; depart and arrive only when the text writes that time for that "
    "train or flight. A time someone must BE somewhere (an exam, interview, meeting, check-in) is never depart or "
    "arrive: put it in mustBeAt with the place or purpose as written. arriveDayOffset is 0, 1 or 2. "
    "A section header or summary line without a number is not a leg. "
    "A time range before a number is depart-arrive; a date in brackets beside a time dates that time. Use the "
    "year implied by today's date when none is written. Text may mix Hindi and English (kal = tomorrow, "
    "subah = morning, baje = o'clock, se = from)."
)


class Reader(Protocol):
    def read(self, system: str, prompt: str) -> tuple[str, int]: ...


@dataclass(frozen=True)
class NovaReader:
    """Converse on an inference profile id (for example apac.amazon.nova-lite-v1:0): temperature 0, explicit token
    limit, one attempt, short timeouts. Returns the text and the tokens used."""

    model_id: str
    region: str

    def read(self, system: str, prompt: str) -> tuple[str, int]:
        boto3 = importlib.import_module("boto3")
        config = importlib.import_module("botocore.config").Config(
            retries={"max_attempts": 1, "mode": "standard"},
            connect_timeout=2,
            read_timeout=MODEL_TIMEOUT_SECONDS,
        )
        client = boto3.client("bedrock-runtime", region_name=self.region, config=config)
        response = client.converse(
            modelId=self.model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": MODEL_MAX_TOKENS, "temperature": 0},
        )
        parts = response["output"]["message"]["content"]
        usage = response.get("usage") or {}
        return "".join(str(p.get("text", "")) for p in parts), int(usage.get("totalTokens") or 0)


def reader_from_env(env: Mapping[str, str] | None = None) -> NovaReader | None:
    values = os.environ if env is None else env
    model_id = values.get("BEDROCK_MODEL_ID", "").strip()
    if not model_id:
        return None
    return NovaReader(model_id, values.get("AWS_REGION", "").strip() or DEFAULT_REGION)


def token_budget(store: Store) -> Budget:
    return Budget(store, "text-model-tokens", MONTHLY_TOKENS, DAILY_TOKENS, PER_CLIENT_DAILY_TOKENS)


def _json_object(raw: str) -> dict[str, Any] | None:
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(raw[start : end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _hhmm(value: Any) -> time | None:
    """HH:MM, or a common written form ("1pm", "8:50 am", "10 baje") read with the rule parser's time reader."""
    raw = str(value or "").strip()
    m = HHMM_RE.fullmatch(raw)
    if m:
        return time(int(m.group(1)), int(m.group(2)))
    tm = _TIME_RE.fullmatch(raw)
    got = _time_value(tm) if tm else None
    return got[0] if got else None


def _day(value: Any, today: date) -> date | None:
    """A real date in the window. A model that put a year-less date in the past ("17 Jan" read as last January) gets
    the next year when that lands in the window."""
    try:
        d = date.fromisoformat(str(value or "").strip())
    except ValueError:
        return None
    low, high = today + timedelta(days=DATE_WINDOW[0]), today + timedelta(days=DATE_WINDOW[1])
    if d < low:
        try:
            bumped = d.replace(year=d.year + 1)
        except ValueError:
            return None
        d = bumped
    return d if low <= d <= high else None


def _code(
    code: Any,
    name: Any,
    mode: str,
    places: _Places,
    stations: Mapping[str, StationLike],
    airports: Mapping[str, AirportLike],
    aliases: Mapping[str, str],
    text: str | None = None,
) -> str | None:
    """The place name resolved by the lookup, unless the text itself writes the code. A model's code is trusted only
    when it appears in the text: it gave "MOR" (Mor) for "Moradabad", which the lookup reads as MB."""
    c = str(code or "").strip().upper()
    if c and text is not None and not re.search(rf"(?<![A-Za-z]){re.escape(c)}(?![A-Za-z])", text, re.IGNORECASE):
        by_name = _code("", name, mode, places, stations, airports, aliases) if name else None
        if by_name is not None:
            return by_name
    if mode == "train":
        c = current_code(c, aliases) if c else c
        if c in stations:
            return c
    elif c in airports:
        return c
    text = str(name or "").strip()
    if not text:
        return None
    for m in places.mentions(text):
        got = m.place.code(mode)  # type: ignore[arg-type]
        if got:
            return got
    return None


def _validate(
    data: dict[str, Any],
    today: date,
    places: _Places,
    stations: Mapping[str, StationLike],
    airports: Mapping[str, AirportLike],
    aliases: Mapping[str, str],
    text: str | None = None,
) -> list[JourneyLeg] | None:
    """Every leg checked by code; one bad leg rejects the whole reading (the rule parser then answers)."""
    raw_legs = data.get("legs")
    if not isinstance(raw_legs, list) or not raw_legs or len(raw_legs) > 12:
        return None
    legs: list[JourneyLeg] = []
    # Times must be written in the text: a model time that is not there (an invented 00:00) is dropped, and a
    # must-be-there time (the exam at 10) never becomes a train's departure or arrival.
    written = {h.value for h in _find_times(text)} if text is not None else None
    must_raw = data.get("mustBeAt")
    must_at = _hhmm(must_raw.get("time")) if isinstance(must_raw, dict) else None

    def grounded(value: Any) -> time | None:
        tv = _hhmm(value)
        if tv is None or (written is not None and tv not in written) or (must_at is not None and tv == must_at):
            return None
        return tv

    for i, item in enumerate(raw_legs, start=1):
        if not isinstance(item, dict):
            return None
        mode = str(item.get("mode") or "").lower()
        number = str(item.get("number") or "").strip().upper()
        if mode == "train" and not TRAIN_RE.fullmatch(number):
            return None
        if mode == "flight":
            fm = FLIGHT_RE.fullmatch(number.replace("-", " "))
            if not fm:
                return None
            number = f"{fm.group(1)} {fm.group(2)}"
        if mode not in ("train", "flight"):
            return None
        day = _day(item.get("date"), today)
        frm = _code(item.get("fromCode"), item.get("fromName"), mode, places, stations, airports, aliases, text)
        to = _code(item.get("toCode"), item.get("toName"), mode, places, stations, airports, aliases, text)
        if day is None or frm is None or to is None or frm == to:
            return None
        dep_t, arr_t = grounded(item.get("depart")), grounded(item.get("arrive"))
        offset = item.get("arriveDayOffset") or 0
        if not isinstance(offset, int) or not 0 <= offset <= 2:
            arr_t = None  # an impossible day offset: the arrival is left to the timetable
        dep = to_ist_iso(datetime.combine(day, dep_t, IST)) if dep_t else None
        arr = None
        if dep_t and arr_t:
            arr_dt = datetime.combine(day + timedelta(days=offset), arr_t, IST)
            if arr_dt <= datetime.combine(day, dep_t, IST) and offset == 0:
                arr_dt += timedelta(days=1)  # overnight, as the rule parser reads it
            arr = to_ist_iso(arr_dt) if arr_dt > datetime.combine(day, dep_t, IST) else None
        leg_id = f"l{i}"
        if mode == "train":
            legs.append(TrainLegInput(leg_id, number, frm, to, day.isoformat(), scheduledDep=dep, scheduledArr=arr))
        else:
            legs.append(FlightLegInput(leg_id, number, frm, to, day.isoformat(), scheduledDep=dep, scheduledArr=arr))
    if isinstance(must_raw, dict) and must_at is not None and (written is None or must_at in written):
        on = _day(must_raw.get("date"), today) or date.fromisoformat(getattr(legs[-1], "date", today.isoformat()))
        place = str(must_raw.get("place") or "").strip()[:80]
        if not place or _only_purpose(place):  # "exam" is what it is, not where: the last leg's destination
            place = str(getattr(legs[-1], "to", "")) or place or "?"
        what = next((w for rx, w in _WHAT_MAP if rx.search(text or "")), None)
        appt = AppointmentLegInput(f"l{len(legs) + 1}", place, to_ist_iso(datetime.combine(on, must_at, IST)))
        appt.what = what
        legs.append(appt)
    return legs


def build_prompt(cleaned: str, today: date) -> str:
    """Today's date and weekday in India, so "kal" (tomorrow), "17th of jan" and weekdays resolve."""
    tomorrow = today + timedelta(days=1)
    return (
        f"Today is {today.strftime('%A')} {today.isoformat()} in India (IST). Tomorrow (kal) is "
        f"{tomorrow.strftime('%A')} {tomorrow.isoformat()}.\n\nText:\n{cleaned}"
    )


def read_with_model(
    text: str,
    today: date,
    stations: Mapping[str, StationLike],
    airports: Mapping[str, AirportLike],
    reader: Reader | None,
    budget: Budget | None,
    client: str | None,
    lang: Lang = "en",
    aliases: Mapping[str, str] | None = None,
) -> ParseResult | None:
    """Legs read by the text model and validated by code, or None (then the rule parser answers)."""
    if reader is None or not isinstance(text, str) or not text.strip():
        return None
    cleaned, discarded = scrub(text[:MODEL_INPUT_MAX_CHARS])  # personal details out BEFORE the model sees anything
    if budget is not None and budget.remaining(client) < TOKENS_RESERVED_PER_CALL:
        return None
    prompt = build_prompt(cleaned, today)
    try:
        raw, tokens = reader.read(SYSTEM, prompt)
    except Exception:  # timeout, throttle, access, anything: rules answer
        return None
    if budget is not None and tokens > 0:
        with contextlib.suppress(BudgetExhausted):  # this answer is used; the next request reads with rules
            budget.spend(tokens, client)
    data = _json_object(raw)
    if data is None:
        return None
    places = _Places(stations, airports)
    legs = _validate(data, today, places, stations, airports, OUR_ALIASES if aliases is None else aliases, cleaned)
    if not legs:
        return None
    fields: list[ParseField] = []
    for leg in legs:
        if isinstance(leg, TrainLegInput | FlightLegInput):
            for name, value in (("number", leg.number), ("from", leg.from_), ("to", leg.to), ("date", leg.date)):
                fields.append(ParseField(leg.id, name, value, "medium"))
    return ParseResult(legs, fields, [], discarded, [], "text", [], None, readBy="text-model")


def _keys(result: ParseResult) -> list[tuple[str, str]]:
    return [(leg.number, leg.date) for leg in result.legs if isinstance(leg, TrainLegInput | FlightLegInput)]


def choose(
    model: ParseResult | None,
    rules: ParseResult,
    known_train: Any,
    known_flight: Any,
    lang: Lang = "en",
) -> ParseResult:
    """The model's reading when it validated, else the rules'. When both found legs but disagree on numbers or dates,
    the reading whose numbers all check against the schedule data wins (the model's on a tie), with a note.
    `known_train(number)` / `known_flight(number, date)` say whether the schedule data knows a number."""
    rules.readBy = "rules"
    if model is None:
        return rules
    a, b = _keys(model), _keys(rules)
    if not b or a == b:
        return model

    def checks(result: ParseResult) -> int:
        ok = 0
        for leg in result.legs:
            if isinstance(leg, TrainLegInput):
                ok += 1 if known_train(leg.number) else 0
            elif isinstance(leg, FlightLegInput):
                ok += 1 if known_flight(leg.number, leg.date) else 0
        return ok

    winner = rules if checks(rules) > checks(model) else model
    other = set(b if winner is model else a)
    differing = [number for number, day in _keys(winner) if (number, day) not in other]
    for number in differing or [k[0] for k in _keys(winner)[:1]]:
        winner.notes.append(NOTE_DIFFER[lang].format(number=number))
    return winner


NOTE_DIFFER: dict[str, str] = {
    "en": "Two readings differed for {number}; check this.",
    "hi": "{number} के लिए दो पढ़ाइयाँ अलग थीं; इसे जाँच लें।",
}


def fill_names(
    result: ParseResult, stations: Mapping[str, StationLike], airports: Mapping[str, AirportLike]
) -> ParseResult:
    """Station names (English and Hindi) for train legs and airport cities for flight legs, whichever reader read
    them, so the confirm screen never shows a bare code where the data has a name."""
    from foglink.v2.airport_names import airport_city

    for leg in result.legs:
        if isinstance(leg, TrainLegInput):
            for attr, code in (("from", leg.from_), ("to", leg.to)):
                st = stations.get(code)
                if st is None:
                    continue
                if not getattr(leg, f"{attr}Name"):
                    setattr(leg, f"{attr}Name", st.name)
                if not getattr(leg, f"{attr}NameHi") and getattr(st, "nameHi", None):
                    setattr(leg, f"{attr}NameHi", st.nameHi)  # type: ignore[attr-defined]
        elif isinstance(leg, FlightLegInput):
            for attr, code in (("from", leg.from_), ("to", leg.to)):
                ap = airports.get(code)
                if ap is None:
                    continue
                city = str(getattr(ap, "city", "") or "")
                if not getattr(leg, f"{attr}Name") and city:
                    setattr(leg, f"{attr}Name", airport_city(code, city, "en"))
                if not getattr(leg, f"{attr}NameHi") and city:
                    setattr(leg, f"{attr}NameHi", airport_city(code, city, "hi"))
    return result
