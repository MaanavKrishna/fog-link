"""Talking with the traveller about their trip. The text model only TALKS and CHOOSES which tool to call; code runs
every tool and produces every fact, option, verdict and number. The reply text is checked in code: any number, time,
train or flight number, or station code that is not in this turn's tool results or the journey drops the model's
text, and the reply is built from the tool results with templates instead. Option cards are always built by code.
Without a model (not configured, over the allowance, an error), the same endpoint answers the starter questions
from code alone. Message text is never logged."""

from __future__ import annotations

import concurrent.futures
import contextlib
import importlib
import json
import os
import re
import time
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from foglink.adapters.http import Budget, BudgetExhausted
from foglink.engine.contract import Lang, to_json
from foglink.engine.timeutil import IST, parse_iso
from foglink.v2 import options as options_mod
from foglink.v2.model import (
    FlightLegInput,
    Journey,
    JourneyAssessment,
    JourneyLeg,
    OptionLeg,
    TrainAlternative,
    TrainLegInput,
    TripOption,
)
from foglink.v2.parse import scrub
from foglink.v2.risks import leg_history
from foglink.v2.text import clock_12, duration, t

CHAT_MAX_TURNS = 12
CHAT_MAX_CHARS = 600
CHAT_MAX_TOKENS = 500
CHAT_TIMEOUT_SECONDS = 5
ERGO_TIMEOUT_SECONDS = 7
CHAT_MODEL_SECONDS = 8.0  # wall-clock bound on all model calls of one turn; then the code reply
_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="chat-model")
ERGO_MAX_TOKENS = 3000  # reasoning counts as output: too low a limit leaves no text (treated as a failure)
CHAT_PER_CLIENT_DAILY_TOKENS = 80_000  # its own per-visitor share of the text-model daily cap
CHAT_RESERVE_TOKENS = 4_000  # checked before a conversation turn starts
TRAIN_RE = re.compile(r"^\d{5}$")
FLIGHT_RE = re.compile(r"^([A-Z0-9]{2}) ?(\d{1,4})$")
# "my name is Rahul Sharma", "I am Priya", "mera naam ...": a name introduced in a sentence (the shared remover only
# knows labelled names) never reaches the model.
NAME_INTRO_RE = re.compile(
    r"(?i)\b(my name is|my name's|i am|i'm|this is|mera naam|mera nam|मेरा नाम)\s+"
    r"(?!(?:flying|going|travelling|traveling|taking|on|in|at|from|to|late|not|a|an|the)\b)"
    r"[A-Za-z\u0900-\u097F]+(?:\s+(?!(?:pnr|and|from|to|on)\b)[A-Z\u0900-\u097F][A-Za-z\u0900-\u097F]*)?"
)
THINKING_RE = re.compile(r"<thinking>.*?</thinking>|</?response>", re.S | re.I)
REFUSAL = "I can only help with this trip."
ON_TOPIC_RE = re.compile(
    r"\d{3,5}|trip|check|plan|train|flight|leg|change|cancel|late|delay|fog|safe|option|earlier|later|arrive|leave"
    r"|station|airport|यात्रा|risk|watch out|careful|worr|weak|day|journey|connection|layover"
    r"|ट्रेन|उड़ान|फ़्लाइट|फ्लाइट|रद्द|देर|लेट|कोहरा|धुंध|विकल्प|पहुँच|निकल|गाड़ी|रिफ़ंड|gaadi|der|kohra|udaan",
    re.I,
)
NUMBER_RE = re.compile(r"(?<![\d:])(\d{1,2}:\d{2}|\d+)(?![\d:])")


class ChatModel(Protocol):
    def converse(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class NovaChat:
    model_id: str
    region: str

    def converse(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        boto3 = importlib.import_module("boto3")
        reasoning = "ergo" in self.model_id  # a reasoning model: no temperature, room for its reasoning, more time
        config = importlib.import_module("botocore.config").Config(
            retries={"max_attempts": 1, "mode": "standard"},
            connect_timeout=2,
            read_timeout=ERGO_TIMEOUT_SECONDS if reasoning else CHAT_TIMEOUT_SECONDS,
        )
        client = boto3.client("bedrock-runtime", region_name=self.region, config=config)
        extra: dict[str, Any] = {"toolConfig": {"tools": tools}} if tools else {}
        inference = {"maxTokens": ERGO_MAX_TOKENS} if reasoning else {"maxTokens": CHAT_MAX_TOKENS, "temperature": 0}
        response: dict[str, Any] = client.converse(
            modelId=self.model_id,
            system=[{"text": system}],
            messages=messages,
            inferenceConfig=inference,
            **extra,
        )
        return response


def chat_models_from_env(env: Mapping[str, str] | None = None) -> list[ChatModel]:
    """The conversation model (BEDROCK_CHAT_MODEL_ID, e.g. Ergo), then its fallback (BEDROCK_CHAT_FALLBACK_MODEL_ID,
    e.g. Nova Pro); then answers from code."""
    values = os.environ if env is None else env
    region = values.get("AWS_REGION", "").strip() or "ap-south-1"
    ids = [values.get("BEDROCK_CHAT_MODEL_ID", "").strip(), values.get("BEDROCK_CHAT_FALLBACK_MODEL_ID", "").strip()]
    return [NovaChat(m, region) for m in dict.fromkeys(i for i in ids if i)]


def chat_budget(store: Any) -> Budget:
    from foglink.v2.textread import DAILY_TOKENS, MONTHLY_TOKENS

    return Budget(store, "text-model-tokens", MONTHLY_TOKENS, DAILY_TOKENS, CHAT_PER_CLIENT_DAILY_TOKENS)


@dataclass
class ChatCard:
    title: str
    legs: list[OptionLeg]
    why: str
    tradeoff: str
    label: str
    note: str
    variant: list[dict[str, Any]]
    evidence: Any = None
    better: list[str] | None = None
    worse: list[str] | None = None


@dataclass
class ChatReply:
    reply: str
    cards: list[ChatCard]
    suggestions: list[str]
    readBy: str
    proposedJourney: Journey | None = None
    offer: Any = None  # the option (a replace list) or question ({kind: "question", action, ...}) offered this turn
    capReached: str | None = None  # "visitor" or "daily": the model's allowance is used, the reply is code alone


def _strip(text: str) -> str:
    return THINKING_RE.sub("", text or "").strip()


def _numbers(text: str) -> set[str]:
    out: set[str] = set()
    iso_times = [f"{h}:{m}" for h, m in re.findall(r"(\d{2}):(\d{2}):\d{2}", text)]  # 2027-01-09T19:10:00
    for tok in [*NUMBER_RE.findall(text), *iso_times]:
        out.add(tok)
        if tok.isdigit():
            out.add(str(int(tok)))  # "09" in 2027-01-09 grounds "9 January"
        if ":" in tok:
            h, m = tok.split(":")
            hour = int(h)
            out.add(f"{hour}:{m}")
            out.add(f"{hour:02d}:{m}")
            if hour > 12:
                out.add(f"{hour - 12}:{m}")
            if hour == 0:
                out.add(f"12:{m}")
    return out


def grounded(reply: str, corpus: str, codes: set[str]) -> bool:
    """Every number and time in the reply appears in the corpus (tool results and journey); every station or
    airport code in the reply appears there too. Small counts (0 to 3) pass: "two options"."""
    allowed = _numbers(corpus)
    for tok in NUMBER_RE.findall(reply):
        if tok.isdigit() and int(tok) <= 3:
            continue
        if tok not in allowed:
            return False
    for code in re.findall(r"(?<![A-Za-z])[A-Z]{2,5}(?![A-Za-z])", reply):
        if code in codes and code not in corpus:
            return False
    return True


class Tools:
    """The tools the model may call; each returns compact JSON with ready sentences and raw counts."""

    def __init__(self, journey: Journey, a: JourneyAssessment, deps: Any, lang: Lang) -> None:
        from foglink.v2.assess import namer

        self.journey, self.a, self.deps, self.lang = journey, a, deps, lang
        self.names = namer(deps, {})
        self.by_id = {leg.id: leg for leg in journey.legs}
        self.estimates = {e.legId: e for e in a.legs}
        self.cards: list[ChatCard] = []
        self.proposed: Journey | None = None
        self.results: list[dict[str, Any]] = []
        self.last_user = ""
        self.trips: list[Any] | None = None
        self.next_offer: dict[str, Any] | None = None

    def run(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        method = getattr(self, f"t_{name}", None)
        if method is None:
            out: dict[str, Any] = {"error": "unknown tool"}
        else:
            try:
                out = method(**{k: v for k, v in (args or {}).items() if isinstance(k, str)})
            except Exception:  # a tool error is an answer too, never a crash
                out = {"error": "could not run that check"}
        self.results.append({"tool": name, "result": out})
        return out

    # ---- tools
    def t_get_trip_check(self) -> dict[str, Any]:
        v = self.a.verdict
        return {
            "headline": v.headline if v else "",
            "level": v.level if v else None,
            "answers": [{"question": x.question, "answer": x.answer} for x in (v.answers if v else [])],
            "risks": [r.text for r in (self.a.risks or []) if r.level != "low"],
            "options": [o.title for o in (self.a.options or [])],
        }

    def _top_leg(self) -> JourneyLeg | None:
        for r in self.a.risks or []:
            if r.level != "low" and r.legId in self.by_id:
                return self.by_id[r.legId]
        return next((leg for leg in self.journey.legs if isinstance(leg, TrainLegInput)), None)

    def t_find_options(
        self,
        legId: str | None = None,
        handoverTo: str | None = None,
        allowChange: bool = True,
        earliestDepart: str | None = None,
        latestArrive: str | None = None,
        dayShift: int = 0,
        **_: Any,
    ) -> dict[str, Any]:
        from foglink.v2.assess import LIVE_WINDOW_DAYS, _next_fixed_point, _ready_at

        if handoverTo and handoverTo in self.by_id:
            h = next((x for x in self.a.handovers if x.toLegId == handoverTo), None)
            a_leg, b_leg = (self.by_id.get(h.fromLegId) if h else None), self.by_id[handoverTo]
            if h is not None and isinstance(a_leg, FlightLegInput) and isinstance(b_leg, FlightLegInput):
                ea, eb = self.estimates.get(a_leg.id), self.estimates.get(b_leg.id)
                opts = options_mod.flight_change_options(
                    a_leg,
                    b_leg,
                    h,
                    (eb.scheduledDep if eb else None) or b_leg.scheduledDep,
                    (ea.scheduledArr if ea else None) or a_leg.scheduledArr,
                    None,
                    self.deps.data,
                    self.names,
                    self.lang,
                )
                return self._present(opts, a_leg if opts and opts[0].kind == "earlier-flight" else b_leg)
            legId = handoverTo
        leg = self.by_id.get(legId or "") or self._top_leg()
        if not isinstance(leg, TrainLegInput | FlightLegInput):
            return {"options": [], "note": t(self.lang, "opt.none.generic")}
        shift = dayShift if dayShift in (-1, 0, 1) else 0
        day = date.fromisoformat(leg.date) + timedelta(days=shift)
        moved = replace(leg, date=day.isoformat(), scheduledDep=None, scheduledArr=None)

        def at(hhmm: str | None) -> datetime | None:
            if not hhmm or not re.fullmatch(r"\d{1,2}:\d{2}", hhmm.strip()):
                return None
            hh, mm = hhmm.strip().split(":")
            return datetime(day.year, day.month, day.day, int(hh) % 24, int(mm) % 60, tzinfo=IST)

        estimates = {e.legId: e for e in self.a.legs}
        ready = _ready_at(self.journey.legs, leg, estimates, self.a.handovers) if shift == 0 else None
        asked = at(earliestDepart)
        # Never earlier than the traveller can be at the station (the leg before must arrive first).
        earliest = max(x for x in (asked, ready) if x is not None) if (asked or ready) else None
        deadline = at(latestArrive) or (_next_fixed_point(self.journey.legs, leg, estimates) if shift == 0 else None)
        if isinstance(moved, FlightLegInput):
            return self._present(self._flights(moved, earliest, deadline, leg.scheduledArr), leg)
        assert isinstance(moved, TrainLegInput)
        deps = self.deps
        if not deps.rail.configured or deps.rail.remaining(deps.client) < options_mod.MAX_EXTRA_CALLS:
            return {"options": [], "note": t(self.lang, "opt.none.allowance")}
        today = deps.clock().astimezone(IST).date()
        use_live = LIVE_WINDOW_DAYS[0] <= (day - today).days <= LIVE_WINDOW_DAYS[1]
        from foglink.v2.service import alternatives as find_alternatives

        def find(o: str, d: str, on: date, after: datetime) -> list[TrainAlternative]:
            try:
                return find_alternatives(deps.rail, o, d, on, after, None, leg.id, deps.client, use_live, None).trains
            except Exception:
                return []

        def overlay(pairs: list[tuple[str, str]], dates: list[str]) -> Any:
            try:
                got = deps.rail.overlay(pairs, dates, deps.client, fetch=deps.time_left())
            except Exception:
                return {}, {}
            return got[0], got[1]

        e = self.estimates.get(leg.id)
        old_arrival = (e.arrive.likely if e and e.arrive else None) or leg.scheduledArr
        opts, note = options_mod.train_options(
            moved,
            e.history if e else None,
            old_arrival,
            deadline,
            find,
            overlay,
            deps.data,
            self.names,
            self.lang,
            earliest=earliest,
            allow_change=bool(allowChange),
        )
        out = self._present(opts, leg)
        if not opts and note:
            out["note"] = note
        return out

    def _flights(
        self, leg: FlightLegInput, earliest: datetime | None, deadline: datetime | None, old_arrival: str | None
    ) -> list[TripOption]:
        day = date.fromisoformat(leg.date)
        airline = leg.number.split(" ")[0]
        rows = sorted(
            options_mod._flights_on(self.deps.data.schedule, leg.from_, leg.to, day),
            key=lambda x: (x[0].airline != airline, x[1]),
        )
        out = []
        for f, dep, arr in rows:
            if f.flightNo.replace(" ", "") == leg.number.replace(" ", ""):
                continue
            if (earliest and dep < earliest) or (deadline and arr > deadline):
                continue
            out.append(
                TripOption(
                    "later-leg",
                    t(self.lang, "opt.title.flight", number=f.flightNo, time=dep.strftime("%H:%M")),
                    [options_mod._flight_leg(f, day, dep, arr)],
                    t(self.lang, "chat.flight.why", route=f"{leg.from_}-{leg.to}"),
                    " ".join(
                        x
                        for x in (
                            options_mod._arrival_tradeoff(arr.isoformat(), old_arrival, self.lang),
                            t(self.lang, "opt.trade.other_airline") if f.airline != airline else "",
                        )
                        if x
                    ),
                    "schedule",
                    t(self.lang, "opt.note"),
                    forLegId=leg.id,
                )
            )
        return out[: options_mod.MAX_OPTIONS]

    def _present(self, opts: list[TripOption], leg: JourneyLeg) -> dict[str, Any]:
        items = []
        for o in opts:
            variant = [
                {
                    "legId": o.forLegId or leg.id,
                    "with": [
                        {"mode": x.mode, "number": x.number, "date": x.date, "from": x.from_, "to": x.to}
                        for x in o.legs
                    ],
                }
            ]
            self.cards.append(
                ChatCard(o.title, o.legs, o.why, o.tradeoff, o.label, o.note, variant, o.evidence, o.better, o.worse)
            )
            items.append(
                {
                    "title": o.title,
                    "why": o.why,
                    "tradeoff": o.tradeoff,
                    "note": o.note,
                    "legs": [to_json(x) for x in o.legs],
                    "variant": variant,
                }
            )
        return {"options": items} if items else {"options": [], "note": t(self.lang, "opt.none.generic")}

    def t_check_variant(self, replace: list[dict[str, Any]] | None = None, **_: Any) -> dict[str, Any]:
        from foglink.v2.assess import assess

        legs: list[JourneyLeg] = []
        swaps = {str(r.get("legId")): r.get("with") or [] for r in (replace or []) if isinstance(r, dict)}
        for leg in self.journey.legs:
            if leg.id not in swaps:
                legs.append(leg)
                continue
            for i, w in enumerate(swaps[leg.id]):
                new = self._leg(f"{leg.id}v{i + 1}", w)
                if new is None:
                    return {"error": "that option could not be checked"}
                legs.append(new)
        old = [(getattr(x, "number", ""), getattr(x, "date", "")) for x in self.journey.legs]
        if [(getattr(x, "number", ""), getattr(x, "date", "")) for x in legs] == old:
            return {"error": "that is the plan already; pick an option from find_options"}
        variant = replace_journey(self.journey, legs)
        b = assess(variant, self.deps)
        self.proposed = variant
        return {
            "verdict": b.verdict.headline if b.verdict else "",
            "level": b.verdict.level if b.verdict else None,
            "changes": diff(self.a, b, self.lang),
        }

    def _leg(self, leg_id: str, w: dict[str, Any]) -> JourneyLeg | None:
        mode, number = str(w.get("mode") or ""), str(w.get("number") or "").upper().strip()
        frm, to, day = str(w.get("from") or "").upper(), str(w.get("to") or "").upper(), str(w.get("date") or "")
        try:
            date.fromisoformat(day)
        except ValueError:
            return None
        if (
            mode == "train"
            and TRAIN_RE.fullmatch(number)
            and frm in self.deps.data.stations
            and to in self.deps.data.stations
        ):
            return TrainLegInput(leg_id, number, frm, to, day)
        fm = FLIGHT_RE.fullmatch(number)
        if mode == "flight" and fm and frm in self.deps.data.airports and to in self.deps.data.airports:
            return FlightLegInput(leg_id, f"{fm.group(1)} {fm.group(2)}", frm, to, day)
        return None

    def t_get_leg_record(
        self, legId: str | None = None, number: str | None = None, station: str | None = None, **_: Any
    ) -> dict[str, Any]:
        leg = self.by_id.get(legId or "")
        num = str(number or getattr(leg, "number", "") or "")
        code = str(station or getattr(leg, "to", "") or "").upper()
        if not TRAIN_RE.fullmatch(num) or not code:
            return {"error": "need a train number and station"}
        delays, rel, _ = self.deps.rail.overlay(
            [(num, code)], [getattr(leg, "date", "")] if leg else [], self.deps.client
        )
        h = leg_history(
            TrainLegInput("x", num, code, code, getattr(leg, "date", "2026-01-01")),
            delays,
            rel,
            options_mod._SRC,
            lambda c, lg: self.names(c, lg, "train"),
            self.lang,
        )
        if h is None:
            return {"note": t(self.lang, "chat.no_record", number=num)}
        return {
            "arrival": h.arrival.text if h.arrival else None,
            "reliability": h.reliability.text if h.reliability else None,
            "notes": h.notes,
        }

    def t_get_rule(self, situation: str = "", **_: Any) -> dict[str, Any]:
        words = set(re.findall(r"[a-z]+", situation.lower()))
        best, score = None, 0
        for r in self.deps.data.rules:
            hay = set(re.findall(r"[a-z]+", f"{r.id} {r.trigger or ''} {r.situation}".lower()))
            s = len(words & hay)
            if s > score:
                best, score = r, s
        if best is None:
            return {"note": t(self.lang, "chat.no_rule")}
        hi = self.lang == "hi" and best.hi is not None
        return {
            "rule": best.id,
            "situation": best.hi.situation if hi else best.situation,
            "entitlement": best.hi.entitlement if hi else best.entitlement,
            "source": best.source.label,
        }

    def t_get_fog(self, place: str = "", date: str = "", legId: str | None = None, **_: Any) -> dict[str, Any]:
        """The airport's winter fog record at the hour the leg passes that place (past winters), its low-visibility
        landing status from the airport table, and the leg's time there."""
        code = place.strip().upper()
        data = self.deps.data
        leg = self.by_id.get(legId or "")
        if leg is None or code not in (getattr(leg, "from_", ""), getattr(leg, "to", "")):
            leg = next((x for x in self.journey.legs if code in (getattr(x, "from_", ""), getattr(x, "to", ""))), leg)
        icao, label, airport = None, code, None
        if code in data.airports:
            airport = data.airports[code]
            icao, label = airport.icao, self.names(code, self.lang, "flight")
        elif code in data.stations and data.stations[code].fogAirport is not None:
            ref = data.stations[code].fogAirport
            icao, label = ref.icao, self.names(code, self.lang, "train")
            airport = data.airports.get(ref.iata)
        clim = data.climatology.get(icao or "")
        if clim is None:
            return {"note": t(self.lang, "chat.no_fog", place=label)}
        when = None
        if isinstance(leg, TrainLegInput | FlightLegInput):
            e = self.estimates.get(leg.id)
            when = (
                ((e.scheduledDep if e else None) or leg.scheduledDep)
                if code == leg.from_
                else ((e.scheduledArr if e else None) or leg.scheduledArr)
            )
        out: dict[str, Any] = {}
        hour = parse_iso(when).astimezone(IST).hour if when else None
        row = next((h for h in clim.byHour if h.hourIST == hour), None) if hour is not None else None
        if row is not None and hour is not None:
            n = max(0, min(10, round(row.pctBelow550 / 10)))
            out["text"] = t(self.lang, "chat.fog.hour", n=n, place=label, hour=f"{hour:02d}:00", window=clim.window)
        else:
            out["text"] = t(
                self.lang,
                "fact.fog_days",
                n=clim.days.anyBelow550,
                total=clim.days.total,
                city=label,
                window=clim.window,
                first=clim.winters[0] if clim.winters else "",
                last=clim.winters[-1] if clim.winters else "",
            )
        if airport is not None and code in data.airports:
            out["landing"] = t(self.lang, "fact.cat3" if airport.cat3 else "fact.not_cat3", city=label)
        if when and isinstance(leg, TrainLegInput | FlightLegInput):
            key = "chat.fog.leaves" if code == leg.from_ else "chat.fog.arrives"
            out["leg"] = t(self.lang, key, number=leg.number, time=when[11:16])
        return out


def replace_journey(journey: Journey, legs: list[JourneyLeg]) -> Journey:
    return Journey(legs, journey.homeToFirstMinutes, journey.lang)


def diff(a: JourneyAssessment, b: JourneyAssessment, lang: Lang) -> list[str]:
    """What changes against the current plan: arrival, leave time, and each risk gained or removed."""
    out: list[str] = []
    ra, rb = a.receiver, b.receiver
    if ra and rb and ra.arrival and rb.arrival:
        mins = round((parse_iso(rb.arrival.likely) - parse_iso(ra.arrival.likely)).total_seconds() / 60)
        if mins:
            key = "chat.diff.arrive_later" if mins > 0 else "chat.diff.arrive_earlier"
            out.append(t(lang, key, d=duration(lang, abs(mins)), time=rb.arrival.likely[11:16]))
    if a.leaveHome and b.leaveHome and a.leaveHome.range.latest != b.leaveHome.range.latest:
        out.append(t(lang, "chat.diff.leave", time=b.leaveHome.range.latest[11:16]))
    ka = {(r.kind, r.level, r.text) for r in a.risks or [] if r.level != "low"}
    kb = {(r.kind, r.level, r.text) for r in b.risks or [] if r.level != "low"}
    out += [t(lang, "chat.diff.gone", text=x[2]) for x in sorted(ka - kb)]
    out += [t(lang, "chat.diff.new", text=x[2]) for x in sorted(kb - ka)]
    return out or [t(lang, "chat.diff.none")]


def _messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Client transcript to Converse messages: personal details removed from user text, capped, alternating."""
    out: list[dict[str, Any]] = []
    for m in messages[-CHAT_MAX_TURNS:]:
        role = "assistant" if m.get("role") == "assistant" else "user"
        text = str(m.get("text") or "")[:CHAT_MAX_CHARS]
        if role == "user":
            text = NAME_INTRO_RE.sub(r"\1 [removed]", scrub(text)[0])
        if out and out[-1]["role"] == role:
            out[-1]["content"][0]["text"] += "\n" + text
        else:
            out.append({"role": role, "content": [{"text": text}]})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def chat(
    journey: Journey,
    a: JourneyAssessment,
    deps: Any,
    lang: Lang,
    messages: list[dict[str, Any]],
    models: list[ChatModel],
    budget: Budget | None,
    client: str | None,
    offer: Any = None,
    trips: list[Any] | None = None,
) -> ChatReply:
    """One turn. Code reads the question and runs what needs fresh data (read_turn, skeleton); the model then writes
    the reply from a code-written brief of every trip plus this turn's new facts. Its reply is kept only when it is
    grounded in those, keeps every number of the must-say sentences, and quotes no removed detail; a re-check result
    stays verbatim with only an opening line from the model. Otherwise, or without a model: the code reply."""
    tools = Tools(journey, a, deps, lang)
    convo = _messages(messages)
    last_user = next((m["content"][0]["text"] for m in reversed(convo) if m["role"] == "user"), "")
    last_user = unicodedata.normalize("NFC", last_user)
    tools.last_user = last_user
    tools.trips = trips if trips is not None else a.trips
    trip_brief = brief(journey, a, tools.trips, tools.names, lang, deps.data.rules)
    if offer is None and CHECK_WITH_RE.search(last_user):
        offer = last_card_offer(journey, a, deps, lang, convo, tools)  # "check my trip with that" after a lost offer
    turn = read_turn(last_user, journey.legs, offer)
    if MISSED_RE.search(last_user) and turn.intent != "flight-late":
        flights = [x for x in journey.legs if isinstance(x, FlightLegInput)]
        named = set(place_codes(last_user, deps.data))
        into = [x for x in flights if x.to in named and any(h.fromLegId == x.id for h in a.handovers)]
        pool = into or flights
        missed = turn.leg if isinstance(turn.leg, FlightLegInput) else (pool[0] if pool else None)
        if missed is not None:
            turn = Turn("flight-late", missed, turn.args)  # a missed connection: same answer as a late first flight
    if turn.intent == "off-topic":
        stops = {c for x in journey.legs for c in (getattr(x, "from_", ""), getattr(x, "to", "")) if c}
        if stops & set(place_codes(last_user, deps.data)):
            turn = Turn("open", None, {})  # names a place of this trip: about the trip after all
    budget_client = f"chat:{client}" if client else "chat"
    can_spend = budget is None or budget.remaining(budget_client) >= CHAT_RESERVE_TOKENS
    cap: str | None = None
    if models and not can_spend and budget is not None:
        cap = "daily" if budget.remaining(None) < CHAT_RESERVE_TOKENS else "visitor"
    codes = set(deps.data.stations) | set(deps.data.airports)
    code_turn = Turn("check", turn.leg, turn.args) if turn.intent == "open" else turn
    facts, question, state = skeleton(tools, code_turn, offer, lang)
    code_reply = clock_12(join_sentences([*facts, question], lang), lang)  # "3:10 pm", "दोपहर 3:10"
    reply, read_by = code_reply, "rules"
    new_facts = [] if turn.intent in ("open", "check") else facts  # a trip check is already in the brief
    must = new_facts[:-1] if state == "none" else new_facts  # a long train list may be summarised
    english = lang == "en" and not re.search(
        r"[\u0900-\u097F]|\b(?:kya|hai|ho|karu|kaise|kab|gayi|nahi|agar|mein|kitna|wali)\b", last_user, re.I
    )
    # Code settles the common taps (options, re-checks, rules, fog, handover, compare, refusals) at once; the model
    # answers open questions and "why / should I / what would you" questions, from the brief plus this turn's facts.
    ask_model = turn.intent == "open" or (
        bool(ADVICE_RE.search(last_user)) and turn.intent not in ("off-topic", "variant", "switch")
    )
    if last_user and ask_model and models and can_spend:
        corpus = json.dumps(to_json(journey), ensure_ascii=False) + "\n" + trip_brief + "\n" + code_reply
        started = time.monotonic()
        for model in models:
            left = CHAT_MODEL_SECONDS - (time.monotonic() - started)
            if left < 1.0:
                break  # no time for another model: the code reply
            call = _POOL.submit(write_reply, model, trip_brief, new_facts, question, convo)
            try:
                text, used = call.result(timeout=left)
            except Exception as error:
                if (
                    isinstance(error, TimeoutError | concurrent.futures.TimeoutError)
                    or "timeout" in type(error).__name__.lower()
                ):
                    break  # slow: the code reply now, not a second wait on the fallback model
                continue  # unavailable: the fallback model, then the code reply
            if budget is not None and used:
                with contextlib.suppress(BudgetExhausted):
                    budget.spend(used, budget_client)
            if (
                text
                and text.strip() != REFUSAL
                and "[removed]" not in text
                and not LEAK_RE.search(text)  # an internal leg id or the word "brief"
                and grounded(text, corpus, codes)
                and keeps_facts(text, " ".join(must))
                and not (english and state == "cards" and "Seats and fares not checked" not in text)
            ):
                reply, read_by = text, "text-model"
            break
    new_offer: Any = tools.cards[0].variant if state == "cards" and tools.cards else tools.next_offer
    if offer and not tools.cards and (ask_model or turn.intent in CARRY_INTENTS):
        new_offer = offer  # a turn that offers nothing new keeps the earlier offer on the table for a yes
    return ChatReply(
        reply, tools.cards[:3], state_suggestions(state, tools, lang), read_by, tools.proposed, new_offer, cap
    )


def rule_sentence(entitlement: str, source: str, lang: Lang) -> str:
    """ "If it is cancelled: full refund, … (IRCTC, Refund Rules and TDR Filing, file dated 19 Jan 2026)." """
    text = entitlement.strip().rstrip(".।")
    if lang == "en" and text[:1].isupper() and not text[:2].isupper():
        text = text[0].lower() + text[1:]  # after a colon
    label = re.sub(r"^(?:Train|Flight) rules:\s*", "", source.strip())
    label = re.sub(r"\s*\((file dated [^)]*)\)", r", \1", label)  # no brackets inside brackets
    return t(lang, "chat.rule_src", text=text, source=label)


def join_sentences(parts: list[str], lang: Lang) -> str:
    """Code sentences joined with one space, each ending in a full stop (or a question or exclamation mark)."""
    stop = "।" if lang == "hi" else "."
    out = []
    for part in (x.strip() for x in parts if x and x.strip()):
        out.append(part if part[-1] in ".?!।" else part + stop)
    return " ".join(out)


CARRY_INTENTS = ("open", "check", "off-topic", "fog", "handover", "compare", "record")
CHECK_WITH_RE = re.compile(r"check (?:my )?(?:whole )?(?:trip|plan) with|is se check|isse check|इससे जाँच", re.I)


def last_card_offer(
    journey: Journey, a: JourneyAssessment, deps: Any, lang: Lang, convo: list[dict[str, Any]], tools: Tools
) -> Any:
    """The card of the latest earlier turn that produced one, worked out again by code (the page lost its offer)."""
    users = [m["content"][0]["text"] for m in convo if m["role"] == "user"][:-1]
    for text in reversed(users[-4:]):
        turn = read_turn(text, journey.legs, None)
        if turn.intent not in ("options", "flight-late", "cancel"):
            continue
        probe = Tools(journey, a, deps, lang)
        probe.last_user, probe.trips = text, tools.trips
        skeleton(probe, turn, None, lang)
        if probe.cards:
            return probe.cards[0].variant
    return None


ADVICE_RE = re.compile(
    r"\bwhy\b|explain|should i|what would you|worr|worth|recommend|advice|advise|honestly|better to|kyun|kyon"
    r"|chahiye|क्यों|चाहिए|सलाह",
    re.I,
)
LEAK_RE = re.compile(r"\b[lL]\d+\b|\bbrief\b", re.I)
BRIEF_RE = re.compile(r"\b(?:the|this) (?:trip )?brief\b", re.I)
MARKDOWN_RE = re.compile(r"\*\*|__|^#+\s*|^\s*[-*]\s+", re.M)


def write_reply(
    model: ChatModel, trip_brief: str, new_facts: list[str], question: str, convo: list[dict[str, Any]]
) -> tuple[str | None, int]:
    """The model's reply from the brief and this turn's new facts (no tools). Returns (text, tokens used)."""
    system = (
        "You talk with one traveller about their trip. TRIP BRIEF, written by code, is everything you know:\n"
        + trip_brief
        + ("\nNEW FACTS FOR THIS TURN (say these, keeping every number):\n" + "\n".join(new_facts) if new_facts else "")
        + (f"\nYou may end with this question: {question}" if question else "")
        + "\nRules: under 60 words unless listing trains; reply in the traveller's language (English, Hindi, or "
        "Hinglish as they write); use only facts in the brief and the new facts; when the brief does not have the "
        "answer, say plainly that your plan does not say (never mention a brief); never give a verdict or risk "
        "level of your own; never suggest buses, taxis or other ways the brief does not cover; "
        "never say anything is booked; plain text, no markdown. If the question has "
        "nothing to do with this trip, reply only: I can only help with this trip."
    )
    response = model.converse(system, [dict(m) for m in convo], [])
    used = int((response.get("usage") or {}).get("totalTokens") or 0)
    content = ((response.get("output") or {}).get("message") or {}).get("content") or []
    text = "".join(str(c["text"]) for c in content if isinstance(c, dict) and isinstance(c.get("text"), str))
    text = MARKDOWN_RE.sub("", _strip(text)).strip()
    text = BRIEF_RE.sub(lambda m: "Your plan" if m.group(0)[0].isupper() else "your plan", text)  # the person's word
    return (text or None), used


# ---------------------------------------------------------------- code-first turns (v2.36)
# The reply's skeleton comes from code: a pre-pass reads what the person asks (which leg, cancellation, a safer
# option, a later or earlier start, yes to an offer) and runs the tools itself; the reply is the code's sentences
# plus one next question. The model may only rephrase that skeleton; if its words lose a key fact, the code reply
# is used.

# "\b" fails after a Devanagari word ending in a combining mark ("हाँ", "हां"): end such words with a lookahead.
_END = r"(?=[\s,।!.?]|$)"
YES_RE = re.compile(
    r"^\s*(?:yes|yeah|yep|ok|okay|sure|please|haan|han|ha|ji|ji haan|haan ji|जी हाँ|जी हां|हाँ जी|हां जी|हाँ|हां"
    r"|ठीक है|ठीक|कर दो|कर दीजिए|kar do|theek hai|thik hai)"
    + _END
    + r"|check (?:my )?(?:whole )?trip with|is ?se check|इससे (?:मेरी )?यात्रा जाँच|do that|go ahead",
    re.I,
)
NO_RE = re.compile(r"^\s*(?:no|nope|nahi|nahin|mat|नहीं|नही|मत)" + _END, re.I)
NEXT_DAY_RE = re.compile(r"next (?:morning|day)|tomorrow|agle din|agli subah|kal subah|अगले दिन|अगली सुबह|कल सुबह", re.I)
DAY_BEFORE_RE = re.compile(r"day (?:earlier|before)|ek din pehle|ek din pahle|एक दिन पहले|एक दिन पूर्व", re.I)
FROM_RE = re.compile(r"(?:from|after|se|से)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje|बजे)?", re.I)
BY_RE = re.compile(r"(?:before|by|tak|तक)\s*(noon|\d{1,2})(?::(\d{2}))?\s*(am|pm)?", re.I)
NO_CHANGE_RE = re.compile(
    r"no change|without (?:a )?chang(?:e|ing)|direct(?: only)?|don'?t want to change|not chang(?:e|ing)|bina badle"
    r"|बिना बदले",
    re.I,
)
FOG_RE = re.compile(r"fog|foggy|kohra|kohre|dhund|कोहरा|कोहरे|धुंध|visibility|mist", re.I)
GENERIC_CHECK_RE = re.compile(
    r"how (?:is|does|'s)|is my (?:trip|plan)|check my (?:trip|plan)|look(?:s|ing)? ok|worr", re.I
)
ONE_CHANGE_RE = re.compile(r"one change|a change is (?:fine|ok)|change is (?:fine|ok)", re.I)
CANCEL_RE = re.compile(r"cancel|refund|owed|रद्द|radd|रिफ़ंड|रिफंड|पैसा वापस|पैसे वापस|paisa wapas|paise wapas", re.I)
OPTION_RE = re.compile(
    r"safe|better|option|steadier|alternative|other train|another|बेहतर|सुरक्षित|विकल्प|vikalp|behtar"
    r"|surakshit|dusri train|दूसरी ट्रेन|और कोई",
    re.I,
)
RUN_RE = re.compile(r"\brun\b|running|chalegi|चलेगी|on time|how late|samay par|समय पर", re.I)
MISSED_RE = re.compile(r"\bmiss(?:ed|es)?\b|miss ho|chhoot|chhut|chut gayi|छूट", re.I)
LATE_RE = re.compile(r"\blate\b|delay|\bder\b|deri|\blet\b|देर|लेट", re.I)
FLIGHT_NUM_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z0-9]{2})\s?-?(\d{1,4})(?!\d)", re.I)


@dataclass
class Turn:
    intent: str
    leg: JourneyLeg | None
    args: dict[str, Any]


def find_leg(text: str, legs: list[JourneyLeg]) -> JourneyLeg | None:
    """A leg the text names: a train or flight number of the journey, or "first/second flight", "the train"."""
    text = unicodedata.normalize("NFC", text)
    norm = text.upper().replace("-", " ")
    for leg in legs:
        number = getattr(leg, "number", "")
        if number and (number in norm or number.replace(" ", "") in norm.replace(" ", "")):
            return leg
    flights = [x for x in legs if isinstance(x, FlightLegInput)]
    low = text.lower()
    flight_word = r"(?:flight|udaan|udan|उड़ान|उड़ान|फ़्लाइट|फ्लाइट)"
    if flights and re.search(rf"first {flight_word}|pehli {flight_word}|पहली {flight_word}", low):
        return flights[0]
    if len(flights) > 1 and re.search(
        rf"second {flight_word}|next {flight_word}|dusri {flight_word}|doosri {flight_word}|दूसरी {flight_word}", low
    ):
        return flights[1]
    if len(flights) == 1 and re.search(flight_word, low):
        return flights[0]
    if re.search(r"\btrain\b|ट्रेन|gaadi|गाड़ी|गाड़ी", low):
        return next((x for x in legs if isinstance(x, TrainLegInput)), None)
    return None


def read_turn(text: str, legs: list[JourneyLeg], offer: Any) -> Turn:
    text = unicodedata.normalize("NFC", text)  # "ड़" typed precomposed or with a nukta reads the same
    leg = find_leg(text, legs)
    args: dict[str, Any] = {}
    if NEXT_DAY_RE.search(text):
        args["dayShift"] = 1
    elif DAY_BEFORE_RE.search(text):
        args["dayShift"] = -1
    m = FROM_RE.search(text)
    if m and (m.group(3) or re.search(r"\b(am|pm)\b|morning|subah|सुबह", text, re.I)):
        hour = int(m.group(1)) % 12 + (12 if (m.group(3) or "").lower() == "pm" else 0)
        args["earliestDepart"] = f"{hour:02d}:{m.group(2) or '00'}"
    b = BY_RE.search(text)
    if b:
        hour = (
            12
            if b.group(1).lower() == "noon"
            else int(b.group(1)) % 12 + (12 if (b.group(3) or "").lower() == "pm" else 0)
        )
        args["latestArrive"] = f"{hour:02d}:{b.group(2) or '00'}"
    if NO_CHANGE_RE.search(text):
        args["allowChange"] = False
    elif ONE_CHANGE_RE.search(text):
        args["allowChange"] = True
    if offer and YES_RE.search(text) and not NO_RE.search(text) and not args:
        if isinstance(offer, dict) and offer.get("kind") == "question":
            target = next((x for x in legs if x.id == offer.get("legId")), leg)
            return Turn(str(offer.get("action") or "options"), target, dict(offer.get("args") or {}))
        return Turn("variant", leg, {})
    if CANCEL_RE.search(text):
        return Turn("cancel", leg, args)
    if FOG_RE.search(text):
        return Turn("fog", leg, args)
    if HANDOVER_RE.search(text):
        return Turn("handover", leg, args)
    if COMPARE_RE.search(text):
        return Turn("compare", leg, args)
    if OPTION_RE.search(text) or args:
        return Turn("options", leg, args)
    if LATE_RE.search(text) and isinstance(leg, FlightLegInput):
        return Turn("flight-late", leg, args)
    if RUN_RE.search(text) or (LATE_RE.search(text) and leg is not None):
        return Turn("record", leg, args)
    if GENERIC_CHECK_RE.search(text):
        return Turn("check", leg, args)
    if leg is not None or ON_TOPIC_RE.search(text):
        return Turn("open", leg, args)  # the long tail: the model picks tools
    return Turn("off-topic", None, {})


def _card_sentence(o: dict[str, Any], lang: Lang) -> str:
    return t(lang, "chat.best", title=o["title"], why=o["why"], tradeoff=o["tradeoff"])


def skeleton(tools: Tools, turn: Turn, offer: Any, lang: Lang) -> tuple[list[str], str, str]:
    """(fact sentences, the one next question, state for suggestions). Runs the tools; fills tools.cards/proposed."""
    leg = turn.leg or tools._top_leg()
    number = getattr(leg, "number", "")
    if turn.intent == "off-topic":
        return [t(lang, "chat.refusal")], "", "refusal"
    if turn.intent == "variant" and isinstance(offer, list) and offer:
        out = tools.run("check_variant", {"replace": offer})
        if "error" in out:
            return [str(out["error"])], "", "check"
        offered = [w.get("number", "") for r in offer for w in (r.get("with") or []) if isinstance(w, dict)]
        title = " + ".join(x for x in offered if x) or t(lang, "chat.that_option")
        done = [
            t(lang, "chat.checked", title=title, verdict=out.get("verdict") or ""),
            *map(str, out.get("changes") or []),
        ]
        tools.next_offer = {"kind": "question", "action": "switch"}
        return done, t(lang, "chat.q.switch"), "checked"
    facts: list[str] = []
    if turn.intent == "cancel":
        rule = tools.run(
            "get_rule",
            {"situation": "train cancelled refund" if isinstance(leg, TrainLegInput) else "flight cancelled refund"},
        )
        if rule.get("entitlement"):
            facts.append(rule_sentence(rule["entitlement"], rule.get("source", ""), lang))
    if turn.intent in ("cancel", "options", "flight-late"):
        args = dict(turn.args)
        if turn.intent == "flight-late" and leg is not None:
            for r in tools.a.risks or []:  # the page's own words for the change this flight feeds
                ref = r.handover
                if r.kind == "tight-change" and ref is not None and getattr(ref, "fromLegId", None) == leg.id:
                    facts.append(r.text)
                    break
            nxt = next((h.toLegId for h in tools.a.handovers if h.fromLegId == leg.id), None)
            args["handoverTo" if nxt else "legId"] = nxt or leg.id
        else:
            args["legId"] = leg.id if leg else None
        res = tools.run("find_options", args)
        if res.get("options"):
            facts.append(_card_sentence(res["options"][0], lang))
            if len(res["options"]) > 1:
                facts.append(t(lang, "chat.also", title=res["options"][1]["title"]))
            facts.append(t(lang, "opt.note"))
            return facts, t(lang, "chat.q.check"), "cards"
        facts.append(res.get("note") or t(lang, "opt.none.generic"))
        place = tools.names(getattr(leg, "from_", ""), lang, getattr(leg, "kind", None))
        tried = {"dayShift", "earliestDepart", "latestArrive"} & set(turn.args)
        if not tried and turn.args.get("allowChange") is not False:
            tools.next_offer = _ask("options", leg, {"dayShift": 1})
            return facts, t(lang, "chat.q.open", place=place), "none"
        # The person already tried a later or earlier start (or no change): offer only a lever code can evaluate.
        tools.next_offer = _ask("cancel", leg, {})
        return facts, t(lang, "chat.q.owed"), "none"
    if turn.intent == "fog":
        place = _place_in(turn, tools, None)
        touching = leg_for_place(tools.last_user, tools.journey.legs, tools.deps.data) if place else turn.leg
        label = tools.names(place, lang, "flight" if place in tools.deps.data.airports else "train") if place else ""
        said = None
        if touching is not None:
            # The same statement the answer page shows for that leg, never a second figure.
            for r in tools.a.risks or []:
                if r.legId == touching.id and r.kind in ("fog", "flight-fog") and (not label or label in r.text):
                    said = r.text
                    break
            v = tools.a.verdict
            fog_answer = next((x.answer for x in (v.answers if v else []) if x.key == "fog"), None)
            if said is None and fog_answer and (not label or label in fog_answer):
                said = fog_answer
        res = tools.run("get_fog", {"place": place, "legId": getattr(touching, "id", None)}) if place else {}
        facts.append(said or str(res.get("text") or res.get("note") or t(lang, "chat.no_fog", place=label)))
        if res.get("landing"):
            facts.append(str(res["landing"]))
        if touching is not None and res.get("leg"):
            facts.append(str(res["leg"]))
        n = getattr(touching, "number", "")
        tools.next_offer = _ask("options", touching, {}) if n else None
        return [f for f in facts if f], t(lang, "chat.q.safer", number=n) if n else "", "check"
    if turn.intent == "switch":
        return [t(lang, "chat.switch_hint")], "", "checked"
    if turn.intent == "handover":
        return handover_answer(tools, lang), "", "check"
    if turn.intent == "compare":
        return compare_answer(tools.trips, lang), "", "check"
    if turn.intent == "record" and leg is not None:
        trip_v = tools.a.verdict
        answers = [
            x.answer
            for x in (trip_v.answers if trip_v else [])
            if x.key in ("will-it-run", "how-late") and number and number in x.answer
        ]
        facts += [a.rstrip(".") + "." for a in answers] or [t(lang, "chat.no_record", number=number)]
        tools.next_offer = _ask("options", leg, {})
        return facts, t(lang, "chat.q.safer", number=number), "check"
    check = tools.run("get_trip_check", {})
    facts.append(check.get("headline") or "")
    if check.get("risks"):
        facts.append(check["risks"][0])
    tools.next_offer = _ask("options", leg, {}) if number else None
    return [f for f in facts if f], t(lang, "chat.q.safer", number=number) if number else "", "check"


def _place_in(turn: Turn, tools: Tools, leg: JourneyLeg | None) -> str:
    """The station or airport a fog question names (an airport first), else the leg's own departure."""
    from foglink.v2.parse import _Places

    places = _Places(tools.deps.data.stations, tools.deps.data.airports)
    for m in places.mentions(tools.last_user):
        code = m.place.code("flight") or m.place.code("train")
        if code:
            return code
    return str(getattr(leg, "from_", "") or "")


def state_suggestions(state: str, tools: Tools, lang: Lang) -> list[str]:
    if state == "none":
        return [t(lang, "chat.s.next_morning"), t(lang, "chat.s.owed")]
    if state == "cards" and tools.cards:
        return [
            t(lang, "chat.s.check_with", title=tools.cards[0].title),
            t(lang, "chat.s.why"),
            t(lang, "chat.s.direct"),
        ]
    if state == "checked":
        return [t(lang, "chat.s.owed"), t(lang, "chat.s.next_morning"), t(lang, "chat.s.direct")]
    leg = tools._top_leg()
    number = getattr(leg, "number", "")
    return [t(lang, "chat.s.safer", number=number), t(lang, "chat.s.cancel", number=number), t(lang, "chat.s.earlier")]


def keeps_facts(reply: str, facts: str) -> bool:
    """The model's wording keeps every number and time of the code's sentences."""
    have = _numbers(reply)
    return all(tok in have for tok in NUMBER_RE.findall(facts) if not (tok.isdigit() and int(tok) <= 3))


# ---------------------------------------------------------------- v2.39: trip brief, handover, compare, fog by place

HANDOVER_RE = re.compile(
    r"how much time|how long (?:in|at|between)|time (?:do i have|in|at|between)|layover|wait(?:ing)? (?:in|at)"
    r"|kitna (?:time|samay)|kitni der|कितना समय|कितनी देर|कितने घंटे",
    re.I,
)
COMPARE_RE = re.compile(
    r"riskier|riskiest|safer day|which (?:day|trip|part)|first day|last day|compare|worst day"
    r"|kaunsa din|kaun sa din|pehla din|aakhri din|कौन सा दिन|पहला दिन|आख़िरी दिन|आखिरी दिन|ज़्यादा जोखिम|ज्यादा जोखिम",
    re.I,
)
DAY_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\b(?:\s*(?:of\s+)?(jan|feb|dec|nov|mar))?", re.I)


def place_codes(text: str, data: Any) -> list[str]:
    from foglink.v2.parse import _Places

    places = _Places(data.stations, data.airports)
    out: list[str] = []
    for m in places.mentions(text):
        for mode in ("flight", "train"):
            code = m.place.code(mode)
            if code and code not in out:
                out.append(code)
    return out


def leg_for_place(text: str, legs: list[JourneyLeg], data: Any) -> JourneyLeg | None:
    """The leg that touches a place the text names, on the day it names when it names one ("the 17th")."""
    codes = place_codes(text, data)
    if not codes:
        return None
    days = {int(m.group(1)) for m in DAY_RE.finditer(text) if 1 <= int(m.group(1)) <= 31}
    touching = [
        x for x in legs if isinstance(x, TrainLegInput | FlightLegInput) and (x.from_ in codes or x.to in codes)
    ]
    if days:
        dated = [x for x in touching if int(getattr(x, "date", "0000-00-00")[8:10]) in days]
        touching = dated or touching
    return touching[0] if touching else None


def _hhmm_in(text: str, lang: Lang) -> str:
    return clock_12(text, lang)


def _ask(action: str, leg: JourneyLeg | None, args: dict[str, Any]) -> dict[str, Any]:
    """A closing question as an offer: a yes runs this action (find options, the cancellation rule, switch)."""
    return {"kind": "question", "action": action, "legId": getattr(leg, "id", None), "args": args}


def handover_answer(tools: Tools, lang: Lang) -> list[str]:
    """Time in a city between two legs, from the handover the assessment computed."""
    hs = list(tools.a.handovers)
    if not hs:
        return [t(lang, "chat.handover.none")]
    named = place_codes(tools.last_user, tools.deps.data)
    pick = next((h for h in hs if h.bufferMinutes is not None), hs[0])
    for h in hs:
        a_leg, b_leg = tools.by_id.get(h.fromLegId), tools.by_id.get(h.toLegId)
        here = {getattr(a_leg, "to", ""), getattr(b_leg, "from_", "")}
        if here & set(named):
            pick = h
            break
    a_leg, b_leg = tools.by_id.get(pick.fromLegId), tools.by_id.get(pick.toLegId)
    place = tools.names(getattr(a_leg, "to", ""), lang, getattr(a_leg, "kind", None))
    if pick.bufferMinutes is None:
        return [
            t(
                lang,
                "chat.handover.unknown",
                place=place,
                a=getattr(a_leg, "number", ""),
                b=getattr(b_leg, "number", ""),
            )
        ]
    total = pick.bufferMinutes.likely + (pick.transferMinutes or 0)
    verdict = t(lang, f"chat.verdict.{pick.verdict}")
    out = [
        t(
            lang,
            "chat.handover",
            total=duration(lang, total),
            place=place,
            verdict=verdict,
            a=getattr(a_leg, "number", ""),
            b=getattr(b_leg, "number", ""),
        )
    ]
    if pick.transferMinutes:
        dest = tools.names(getattr(b_leg, "from_", ""), lang, getattr(b_leg, "kind", None))
        out.append(t(lang, "chat.handover.transfer", minutes=pick.transferMinutes, place=dest))
    return out


def compare_answer(trips: list[Any] | None, lang: Lang) -> list[str]:
    if not trips:
        return [t(lang, "chat.compare.one")]
    order = {"high": 2, "medium": 1, "low": 0}
    lines = [t(lang, "chat.compare.trip", n=x.index, headline=x.verdict.headline) for x in trips if x.verdict]
    worst = max((x for x in trips if x.verdict), key=lambda x: order[x.verdict.level], default=None)
    if worst is not None:
        lines.append(t(lang, "chat.compare.worst", n=worst.index))
    return lines


def brief(
    journey: Journey, a: JourneyAssessment, trips: list[Any] | None, names: Any, lang: Lang, rules: Any = ()
) -> str:
    """A compact, code-written brief of the trip for the model: legs, the verdict and its answers, handovers with
    spare minutes, risks, options, and every trip's headline. Grounding checks replies against it."""
    lines = []
    label = {  # legs by number and route, never by internal id (the model would repeat it)
        leg.id: f"{leg.number} {names(leg.from_, lang, leg.kind)} to {names(leg.to, lang, leg.kind)}"
        for leg in journey.legs
        if isinstance(leg, TrainLegInput | FlightLegInput)
    }
    for leg in journey.legs:
        if isinstance(leg, TrainLegInput | FlightLegInput):
            lines.append(
                f"{leg.kind.capitalize()} {leg.number}: {names(leg.from_, lang, leg.kind)} ({leg.from_}) to "
                f"{names(leg.to, lang, leg.kind)} ({leg.to}) on {leg.date}"
                + (f", leaves {leg.scheduledDep[11:16]}" if leg.scheduledDep else "")
                + (f", arrives {leg.scheduledArr[11:16]}" if leg.scheduledArr else "")
            )
    if a.verdict:
        lines.append(f"Verdict: {a.verdict.headline}")
        lines += [f"{x.question} {x.answer}" for x in a.verdict.answers]
    for h in a.handovers:
        if h.bufferMinutes is not None:
            total = h.bufferMinutes.likely + (h.transferMinutes or 0)
            lines.append(
                f"Change from {label.get(h.fromLegId, '')} to {label.get(h.toLegId, '')}: {h.verdict}; "
                f"{total} min there "
                f"({duration(lang, total)}); {h.text}"
            )
    lines += [f"Risk: {r.text}" for r in a.risks or [] if r.level != "low"]
    lines += [f"Option: {o.title}. {o.why} {o.tradeoff}" for o in a.options or []]
    lines += [f"Note: {n.text}" for n in a.optionsNotes or []]
    for x in trips or []:
        if x.verdict:
            start = getattr(x, "start", None)
            lines.append(f"Trip {x.index} ({start[:10] if start else ''}, {x.verdict.level}): {x.verdict.headline}")
            lines += [f"  Trip {x.index} {y.question} {y.answer}" for y in getattr(x.verdict, "answers", [])[:4]]
    for r in rules:
        if getattr(r, "trigger", None) in ("train-cancelled", "flight-delayed-over-6h", "flight-cancelled"):
            text = r.hi.entitlement if lang == "hi" and r.hi is not None else r.entitlement
            lines.append(f"Rule ({r.trigger}): {text}")
    return "\n".join(lines)
