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
from foglink.v2.parse import AirportLike, StationLike, _Places, scrub
from foglink.v2.stations import OUR_ALIASES, current_code

MODEL_INPUT_MAX_CHARS = 4000
MODEL_MAX_TOKENS = 800
MODEL_TIMEOUT_SECONDS = 6
DAILY_TOKENS = 200_000  # across all visitors; over it, rules only
PER_CLIENT_DAILY_TOKENS = 20_000
MONTHLY_TOKENS = 3_000_000
TOKENS_RESERVED_PER_CALL = 2_000  # checked before a call: input (capped) plus the output limit
DATE_WINDOW = (-2, 30)  # the same window the assess endpoint accepts
DEFAULT_REGION = "ap-south-1"

TRAIN_RE = re.compile(r"^\d{5}$")
FLIGHT_RE = re.compile(r"^([A-Z0-9]{2}) ?(\d{1,4})$")
HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

SYSTEM = (
    "You read Indian travel text and return ONLY a JSON object, no prose. Shape: "
    '{"legs":[{"mode":"train"|"flight","number":"12230" or "6E 941","fromCode":"","fromName":"","toCode":"",'
    '"toName":"","date":"YYYY-MM-DD","depart":"HH:MM","arrive":"HH:MM","arriveDayOffset":0}],'
    '"mustBeAt":{"place":"","time":"HH:MM","date":"YYYY-MM-DD"}|null,"homeMinutes":null}. '
    "One entry per numbered train or flight, in travel order. Never invent a number, code, date or time: leave a "
    "field empty when the text does not give it. A section header or summary line without a number is not a leg. "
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
    m = HHMM_RE.fullmatch(str(value or "").strip())
    return time(int(m.group(1)), int(m.group(2))) if m else None


def _day(value: Any, today: date) -> date | None:
    try:
        d = date.fromisoformat(str(value or "").strip())
    except ValueError:
        return None
    return d if today + timedelta(days=DATE_WINDOW[0]) <= d <= today + timedelta(days=DATE_WINDOW[1]) else None


def _code(
    code: Any,
    name: Any,
    mode: str,
    places: _Places,
    stations: Mapping[str, StationLike],
    airports: Mapping[str, AirportLike],
    aliases: Mapping[str, str],
) -> str | None:
    """A station or airport code the model gave, or the one its place name resolves to; None when neither checks."""
    c = str(code or "").strip().upper()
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
) -> list[JourneyLeg] | None:
    """Every leg checked by code; one bad leg rejects the whole reading (the rule parser then answers)."""
    raw_legs = data.get("legs")
    if not isinstance(raw_legs, list) or not raw_legs or len(raw_legs) > 12:
        return None
    legs: list[JourneyLeg] = []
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
        frm = _code(item.get("fromCode"), item.get("fromName"), mode, places, stations, airports, aliases)
        to = _code(item.get("toCode"), item.get("toName"), mode, places, stations, airports, aliases)
        if day is None or frm is None or to is None or frm == to:
            return None
        dep_t, arr_t = _hhmm(item.get("depart")), _hhmm(item.get("arrive"))
        if (item.get("depart") and dep_t is None) or (item.get("arrive") and arr_t is None):
            return None
        offset = item.get("arriveDayOffset") or 0
        if not isinstance(offset, int) or not 0 <= offset <= 3:
            return None
        dep = to_ist_iso(datetime.combine(day, dep_t, IST)) if dep_t else None
        arr = None
        if dep_t and arr_t:
            arr_dt = datetime.combine(day + timedelta(days=offset), arr_t, IST)
            if arr_dt <= datetime.combine(day, dep_t, IST):
                return None
            arr = to_ist_iso(arr_dt)
        leg_id = f"l{i}"
        if mode == "train":
            legs.append(TrainLegInput(leg_id, number, frm, to, day.isoformat(), scheduledDep=dep, scheduledArr=arr))
        else:
            legs.append(FlightLegInput(leg_id, number, frm, to, day.isoformat(), scheduledDep=dep, scheduledArr=arr))
    must = data.get("mustBeAt")
    if isinstance(must, dict) and must.get("place") and must.get("time"):
        at = _hhmm(must.get("time"))
        on = _day(must.get("date"), today) or (date.fromisoformat(getattr(legs[-1], "date", today.isoformat())))
        place = str(must["place"]).strip()[:80]
        if at is not None and place:
            legs.append(AppointmentLegInput(f"l{len(legs) + 1}", place, to_ist_iso(datetime.combine(on, at, IST))))
    return legs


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
    prompt = f"Today is {today.isoformat()} (India).\n\nText:\n{cleaned}"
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
    legs = _validate(data, today, places, stations, airports, OUR_ALIASES if aliases is None else aliases)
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
