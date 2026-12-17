"""Read a pasted booking message into contract legs with plain regular expressions.

Covers IRCTC train SMS and e-ticket text, and confirmations from IndiGo (6E), Air India (AI), Air India Express
(IX), SpiceJet (SG) and Akasa Air (QP). A field the message does not state is left as "" and listed in `missing`;
nothing is guessed. A text model, when one is given, may only fill those gaps, and every value it returns is checked
against the message before it is used.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from typing import Any, Literal

from foglink.adapters.llm import TextModel
from foglink.engine.contract import Lang, Leg, Mode
from foglink.engine.text import t
from foglink.engine.timeutil import IST, parse_iso, to_ist_iso

Confidence = Literal["high", "low"]

AIRLINES: dict[str, str] = {
    "6E": "IndiGo",
    "AI": "Air India",
    "IX": "Air India Express",
    "SG": "SpiceJet",
    "QP": "Akasa Air",
}
TRAIN_CLASSES = ("1A", "2A", "3A", "3E", "SL", "CC", "EC", "2S")
# Words in booking messages that look like station codes but are not.
NOT_PLACES = frozenset({"PNR", "TRN", "DOJ", "DP", "DEP", "ARR", "STD", "STA", "IST", "AM", "PM", "HRS"})
CODE_PATTERN: dict[Mode, str] = {"flight": r"[A-Z]{3}", "train": r"[A-Z]{2,5}"}
LABEL_WINDOW = 40  # characters after a "Dep"/"Arr" label searched for its time and date
DATE_LABEL_WINDOW = 25
ARRIVAL_DAYS_MAX = 2  # how many days after departure a text model may put an arrival

_MON = r"(?i:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-zA-Z]*\.?"
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
# A clock time: not part of a longer number or of a dotted date like 19.12.26.
_TIME = r"(?<!\d)(?<!\d[:.])(?:[01]?\d|2[0-3])[:.][0-5]\d(?!\d|[:.]\d)(?:\s*[AaPp]\.?[Mm]\b\.?)?"
_ARROW = r"(?:-|\u2013|\u2192|>|\b(?i:to)\b)"  # hyphen, en dash, arrow, "to"

FLIGHT_RE = re.compile(r"\b(6E|AI|IX|SG|QP)[\s-]?(\d{2,4})(?!\d|[:.\-/]\d)")
TRAIN_RE = re.compile(
    r"\b(?i:TRN|Train(?:\s*(?:No\.?|Number|#))?(?:\s*/\s*Name)?)\s*[:#.\-]?\s*(\d{5})\b"
    r"(?:\s*/\s*([A-Z][A-Z0-9 .]*?)(?=\s{2,}|[,;\n]|\Z))?"
)
NUM_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?!\d)")
DAY_MONTH_RE = re.compile(
    rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?[\s\-/]*({_MON})(?:[\s\-/,]+(\d{{4}}|\d{{2}})(?!\d|[:.]\d))?"
)
MONTH_DAY_RE = re.compile(rf"\b({_MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?!\d|[:.]\d)(?:,?\s+(\d{{4}})(?!\d))?")
TIME_RE = re.compile(_TIME)
RANGE_RE = re.compile(rf"({_TIME})\s*(?:hrs?\s*)?{_ARROW}\s*(?:[A-Z]{{3,5}}\s+)?({_TIME})")
DEP_LABEL_RE = re.compile(r"\b(?i:dep\w*|dp|std)\b")
ARR_LABEL_RE = re.compile(r"\b(?i:arr\w*|sta)\b")
JOURNEY_DATE_RE = re.compile(r"(?i:\bdoj\b|date of journey|journey date|travel date|flight date|departure date)")
BOOKING_DATE_RE = re.compile(r"(?i:book\w*|issued|transaction)")
FARE_CLASS_RE = re.compile(r"\b(?i:premium economy|economy|business)\b")
TRAIN_CLASS_RE = re.compile(rf"\b({'|'.join(TRAIN_CLASSES)})\b")
YEARS_AHEAD = 2  # a booking year further out than this is treated as unreadable

# A note to show the traveller: a key in engine/text.py and its values, rendered in the request's language.
Note = tuple[str, tuple[tuple[str, str], ...]]


def _note(key: str, **values: str) -> Note:
    return key, tuple(values.items())


def _render(note: Note, lang: Lang) -> str:
    return t(lang, note[0], **dict(note[1]))


ISO_IST_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::00)?\+05:30")


@dataclass(frozen=True)
class MissingFields:
    legId: str
    fields: list[str]


@dataclass(frozen=True)
class TicketParse:
    legs: list[Leg]
    confidence: Confidence
    notes: list[str]
    missing: list[MissingFields]


@dataclass(frozen=True)
class _Anchor:
    mode: Mode
    number: str
    start: int
    end: int
    name: str | None


@dataclass(frozen=True)
class _DateHit:
    start: int
    end: int
    raw: str
    value: date | None


@dataclass(frozen=True)
class _Draft:
    """A leg as read from the message, before it is ordered and given an id."""

    mode: Mode
    number: str
    name: str | None
    from_: str | None
    to: str | None
    dep: datetime | None
    arr: datetime | None
    classOrFare: str | None
    warnings: tuple[Note, ...] = ()
    info: tuple[Note, ...] = ()


# ---------------------------------------------------------------- public API


def parse_ticket(text: str, today: date, lang: Lang = "en") -> TicketParse:
    """Legs found in a booking message, in time order, with ids leg-1, leg-2, and so on."""
    drafts = _drafts(text, today)
    if not drafts:
        return TicketParse([], "low", [t(lang, "ticket.no_legs")], [])
    return _assemble(drafts, [], lang)


def parse_ticket_with_model(text: str, today: date, model: TextModel | None, lang: Lang = "en") -> TicketParse:
    """`parse_ticket`, then, when something is missing and a text model is given, let it fill only the gaps.

    Every value the model returns is validated and must appear in the message; the result stays low confidence.
    """
    drafts = _drafts(text, today)
    if not drafts:
        return TicketParse([], "low", [t(lang, "ticket.no_legs")], [])
    base = _assemble(drafts, [], lang)
    if base.confidence == "high" or model is None:
        return base
    proposals = _ask_model(model, text, today, drafts)
    if proposals is None:
        return _assemble(drafts, [_note("ticket.model_unusable")], lang)
    filled_drafts, filled = _merge(drafts, proposals, text, today)
    if not filled:
        return _assemble(drafts, [_note("ticket.model_rejected")], lang)
    result = _assemble(filled_drafts, [_note("ticket.model_filled", fields=", ".join(filled))], lang)
    return replace(result, confidence="low")  # values from a text model always need a second look


# ---------------------------------------------------------------- splitting the message into legs


def _drafts(text: str, today: date) -> list[_Draft]:
    return [_read_leg(anchor, segment, today) for anchor, segment in _segments(text)]


def _anchors(text: str) -> list[_Anchor]:
    found = [
        _Anchor("flight", f"{m.group(1)} {m.group(2)}", m.start(), m.end(), AIRLINES[m.group(1)])
        for m in FLIGHT_RE.finditer(text)
    ]
    found += [
        _Anchor("train", m.group(1), m.start(), m.end(), m.group(2).strip() if m.group(2) else None)
        for m in TRAIN_RE.finditer(text)
    ]
    found.sort(key=lambda a: a.start)
    unique: list[_Anchor] = []
    seen: set[tuple[str, str]] = set()
    for anchor in found:  # a number repeated later in the message is the same leg
        if (anchor.mode, anchor.number) not in seen:
            seen.add((anchor.mode, anchor.number))
            unique.append(anchor)
    return unique


def _segments(text: str) -> list[tuple[_Anchor, str]]:
    """Each leg's slice of the message: from the line its number is on to the next leg's line, or from the
    number itself when two legs share a line. Text above the first number (a PNR, a date) belongs to the first leg.
    """
    anchors = _anchors(text)
    bounds = [0]
    for prev, anchor in pairwise(anchors):
        line_start = text.rfind("\n", 0, anchor.start) + 1
        bounds.append(line_start if line_start >= prev.end else anchor.start)
    bounds.append(len(text))
    return [(anchor, text[bounds[i] : bounds[i + 1]]) for i, anchor in enumerate(anchors)]


# ---------------------------------------------------------------- reading one leg


def _read_leg(anchor: _Anchor, segment: str, today: date) -> _Draft:
    hits = _dates(segment, today)
    warnings = [_note("ticket.bad_date", raw=h.raw) for h in hits if h.value is None]
    dep_time, dep_hit = _labelled(segment, DEP_LABEL_RE, hits)
    arr_time, arr_hit = _labelled(segment, ARR_LABEL_RE, hits)
    if dep_time is None and arr_time is None:
        dep_time, arr_time = _time_range(segment)
    if dep_time is None and arr_time is None and TIME_RE.search(segment):
        warnings.append(_note("ticket.unlabelled_times"))
    dep_date, date_warning = _departure_date(segment, hits, dep_hit, arr_hit)
    if date_warning:
        warnings.append(date_warning)
    dep = datetime.combine(dep_date, dep_time, IST) if dep_date and dep_time else None
    arr, date_inferred = _arrival(dep, arr_time, arr_hit)
    info: list[Note] = []
    if arr is not None and date_inferred:
        # A domestic flight lands within hours, so the next such clock time is its arrival.
        # A train can run for more than a day, so for a train this stays a warning to check.
        note = _note("ticket.arrival_inferred", time=f"{arr:%H:%M}")
        (info if anchor.mode == "flight" else warnings).append(note)
    if arr is not None and dep is not None and arr <= dep:
        warnings.append(_note("ticket.arrival_before"))
        dep = arr = None
    from_, to = _route(segment, anchor.mode)
    return _Draft(
        mode=anchor.mode,
        number=anchor.number,
        name=anchor.name,
        from_=from_,
        to=to,
        dep=dep,
        arr=arr,
        classOrFare=_class_or_fare(segment, anchor.mode),
        warnings=tuple(warnings),
        info=tuple(info),
    )


def _dates(segment: str, today: date) -> list[_DateHit]:
    hits: list[_DateHit] = []
    for m in NUM_DATE_RE.finditer(segment):
        hits.append(_hit(m, int(m.group(1)), int(m.group(2)), m.group(3), today))
    for m in DAY_MONTH_RE.finditer(segment):
        hits.append(_hit(m, int(m.group(1)), _month(m.group(2)), m.group(3), today))
    for m in MONTH_DAY_RE.finditer(segment):
        hits.append(_hit(m, int(m.group(2)), _month(m.group(1)), m.group(3), today))
    hits.sort(key=lambda h: h.start)
    kept: list[_DateHit] = []
    for hit in hits:  # the same text can match two date shapes; keep the first
        if not kept or hit.start >= kept[-1].end:
            kept.append(hit)
    return kept


def _month(token: str) -> int:
    return _MONTHS.index(token[:3].lower()) + 1


def _hit(m: re.Match[str], day: int, month: int, year_text: str | None, today: date) -> _DateHit:
    return _DateHit(m.start(), m.end(), m.group(0).strip(), _make_date(day, month, year_text, today))


def _make_date(day: int, month: int, year_text: str | None, today: date) -> date | None:
    """A calendar date; without a year, the next time that day comes round on or after `today`."""
    if year_text is not None:
        year = int(year_text) + (2000 if len(year_text) == 2 else 0)
        if not today.year - 1 <= year <= today.year + YEARS_AHEAD:
            return None  # a typo or a crafted year: treated as unreadable, never carried into date arithmetic
        return _safe_date(year, month, day)
    for year in range(today.year, today.year + 5):  # five years always reach the next 29 February
        candidate = _safe_date(year, month, day)
        if candidate is not None and candidate >= today:
            return candidate
    return None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_time(raw: str) -> time | None:
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})(?:\s*([AaPp])\.?[Mm]\.?)?", raw.strip())
    if m is None:
        return None
    hour, minute, half = int(m.group(1)), int(m.group(2)), m.group(3)
    if half is not None:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half in "Pp" else 0)
    return time(hour, minute)


def _window_end(segment: str, start: int) -> int:
    """Where a label's value ends: the line end, the next label, or LABEL_WINDOW characters on."""
    line_end = segment.find("\n", start)
    ends = [len(segment) if line_end == -1 else line_end, start + LABEL_WINDOW]
    for label in (DEP_LABEL_RE, ARR_LABEL_RE):
        nxt = label.search(segment, start)
        if nxt is not None:
            ends.append(nxt.start())
    return min(ends)


def _labelled(segment: str, label: re.Pattern[str], hits: Sequence[_DateHit]) -> tuple[time | None, _DateHit | None]:
    """The first time written after a label (Dep, DP, Departure, Arr, Arrival...), and the date written right
    next to that time, if any ("Arrival* 06:55 20-Dec-2026", "Departure: 19 Dec 2026 06:10")."""
    for m in label.finditer(segment):
        end = _window_end(segment, m.end())
        found = TIME_RE.search(segment, m.end(), end)
        when = _parse_time(found.group(0)) if found else None
        if found is not None and when is not None:
            beside = (h for h in hits if m.end() <= h.start < end and _adjacent(segment, h, found))
            return when, next(beside, None)
    return None, None


def _adjacent(segment: str, hit: _DateHit, clock: re.Match[str]) -> bool:
    gap = segment[clock.end() : hit.start] if hit.start >= clock.end() else segment[hit.end : clock.start()]
    return gap.strip(" ,|") == ""


def _time_range(segment: str) -> tuple[time | None, time | None]:
    """An unlabelled "06:10 - 09:00" or "DEL 06:10 → BLR 09:00": departure then arrival."""
    m = RANGE_RE.search(segment)
    if m is None:
        return None, None
    return _parse_time(m.group(1)), _parse_time(m.group(2))


def _departure_date(
    segment: str, hits: Sequence[_DateHit], dep_hit: _DateHit | None, arr_hit: _DateHit | None
) -> tuple[date | None, Note | None]:
    """The departure date: next to the departure time, after a journey-date label, or the only date given."""
    if dep_hit is not None:
        return dep_hit.value, None
    for label in JOURNEY_DATE_RE.finditer(segment):
        near = [h for h in hits if label.end() <= h.start <= label.end() + DATE_LABEL_WINDOW]
        if near:
            return near[0].value, None
    candidates = {
        h.value for h in hits if h is not arr_hit and h.value is not None and not _is_booking_date(segment, h)
    }
    if len(candidates) > 1:
        return None, _note("ticket.many_dates")
    return (candidates.pop() if candidates else None), None


def _is_booking_date(segment: str, hit: _DateHit) -> bool:
    line_start = segment.rfind("\n", 0, hit.start) + 1
    return BOOKING_DATE_RE.search(segment, max(line_start, hit.start - DATE_LABEL_WINDOW), hit.start) is not None


def _arrival(dep: datetime | None, arr_time: time | None, arr_hit: _DateHit | None) -> tuple[datetime | None, bool]:
    """The arrival, and whether its date was inferred: without its own date, the first such clock time after
    departure."""
    if arr_time is None:
        return None, False
    if arr_hit is not None and arr_hit.value is not None:
        return datetime.combine(arr_hit.value, arr_time, IST), False
    if dep is None:
        return None, False
    arr = datetime.combine(dep.date(), arr_time, IST)
    return (arr if arr > dep else arr + timedelta(days=1)), True


def _route(segment: str, mode: Mode) -> tuple[str | None, str | None]:
    code = CODE_PATTERN[mode]
    patterns = (
        rf"(?i:\bfrom\b)\s*:?\s*(?:[A-Za-z][A-Za-z .]*?\s*\(\s*)?({code})\b\s*\)?[\s\S]{{0,60}}?"
        rf"(?i:\bto\b)\s*:?\s*(?:[A-Za-z][A-Za-z .]*?\s*\(\s*)?({code})\b",
        rf"\(\s*({code})\s*\)\s*{_ARROW}\s*(?:[A-Za-z][A-Za-z .]*?\s*)?\(\s*({code})\s*\)",
        rf"\b({code})\s*{_ARROW}\s*({code})\b",
        rf"\b({code})\s+{_TIME}\s*(?:hrs?\s*)?{_ARROW}\s*({code})\b",
    )
    for pattern in patterns:
        for m in re.finditer(pattern, segment):
            origin, destination = m.group(1), m.group(2)
            if origin != destination and not {origin, destination} & NOT_PLACES:
                return origin, destination
    return None, None


def _class_or_fare(segment: str, mode: Mode) -> str | None:
    if mode == "train":
        train_class = TRAIN_CLASS_RE.search(segment)
        return train_class.group(0) if train_class else None
    fare = FARE_CLASS_RE.search(segment)
    return fare.group(0).title() if fare else None


# ---------------------------------------------------------------- building the result


def _missing_fields(draft: _Draft) -> list[str]:
    values = {"from": draft.from_, "to": draft.to, "scheduledDep": draft.dep, "scheduledArr": draft.arr}
    return [name for name, value in values.items() if value is None]


def _assemble(drafts: Sequence[_Draft], extra_notes: Sequence[Note], lang: Lang) -> TicketParse:
    order_known = all(d.dep is not None for d in drafts)
    ordered = sorted(drafts, key=lambda d: d.dep.timestamp() if d.dep else 0.0) if order_known else list(drafts)
    notes: list[str] = []
    if not order_known and len(drafts) > 1:
        notes.append(t(lang, "ticket.order_unknown"))
    legs: list[Leg] = []
    missing: list[MissingFields] = []
    for index, draft in enumerate(ordered, start=1):
        leg_id = f"leg-{index}"
        legs.append(_to_leg(draft, leg_id))
        notes += [
            t(lang, "ticket.leg_note", number=draft.number, note=_render(note, lang))
            for note in (*draft.warnings, *draft.info)
        ]
        gaps = _missing_fields(draft)
        if gaps:
            missing.append(MissingFields(leg_id, gaps))
    unsure = bool(missing) or not order_known or any(d.warnings for d in drafts)
    notes += [_render(note, lang) for note in extra_notes]
    return TicketParse(legs, "low" if unsure else "high", notes, missing)


def _to_leg(draft: _Draft, leg_id: str) -> Leg:
    return Leg(
        id=leg_id,
        mode=draft.mode,
        number=draft.number,
        from_=draft.from_ or "",
        to=draft.to or "",
        scheduledDep=to_ist_iso(draft.dep) if draft.dep else "",
        scheduledArr=to_ist_iso(draft.arr) if draft.arr else "",
        name=draft.name,
        classOrFare=draft.classOrFare,
    )


# ---------------------------------------------------------------- text model gap filling

_MODEL_SYSTEM = (
    "You read Indian train and flight booking messages and reply with JSON only. "
    "Copy values exactly as the message states them. Never guess: use null for anything the message does not say."
)


# Only lines that carry journey facts go to the model; everything else (greetings, passenger lists, addresses) stays.
_JOURNEY_LINE = re.compile(
    r"\d{1,2}[:.]\d{2}"  # a time
    r"|\d{1,2}[-/ ](?:\d{1,2}|[A-Za-z]{3,9})[-/ ,]+\d{2,4}"  # a date
    r"|\b\d{5}\b"  # a train number
    r"|\b[A-Z0-9]{2}[ -]?\d{2,4}\b"  # a flight number
    r"|\b[A-Z]{2,5}\s*(?:-|to|→|->)\s*[A-Z]{2,5}\b"  # a route
)
_PRIVATE = (
    (
        re.compile(
            r"(?i)\b(pnr|booking\s+ref(?:erence)?|ref(?:erence)?|confirmation(?:\s+code)?)\b(\W{0,8})[A-Z0-9]{5,10}\b"
        ),
        r"\1\2[ref]",
    ),
    (re.compile(r"\b\d{10}\b"), "[number]"),  # PNRs and mobile numbers
    (re.compile(r"\+\d{1,3}[ -]?\d[\d -]{8,12}\d\b"), "[number]"),  # phones with a country code
    (re.compile(r"\b0?\d{5}[ -]\d{5}\b|\b\d{4}[ -]\d{3}[ -]\d{3}\b"), "[number]"),  # spaced mobile numbers
    (
        re.compile(
            r"(?i)\b(dear|mr|mrs|ms|miss|traveller|passenger|guest|name)\b\.?\s*:?\s*[A-Za-z][\w.']*(?:\s+[A-Z][\w.']*){0,3}"
        ),
        r"\1 [name]",
    ),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
    (re.compile(r"(?im)^\s*(?:passenger\b|(?:mr|mrs|ms|miss)\.?\s|name\s*:).*$"), "[passenger line removed]"),
)


def redact(text: str) -> str:
    """What a text model may see of a pasted message: only lines with journey facts (times, dates, train or flight
    numbers, routes), with booking references, phone numbers, emails and names replaced by placeholders."""
    kept = "\n".join(line for line in text.splitlines() if _JOURNEY_LINE.search(line))
    for pattern, replacement in _PRIVATE:
        kept = pattern.sub(replacement, kept)
    return kept


def _ask_model(model: TextModel, text: str, today: date, drafts: Sequence[_Draft]) -> list[dict[str, Any]] | None:
    wanted = [{"number": d.number, "mode": d.mode, "missing": _missing_fields(d)} for d in drafts]
    prompt = (
        f"Today is {today.isoformat()}. Booking message:\n<<<\n{redact(text)}\n>>>\n\n"
        f"Legs already read, with the fields still missing: {json.dumps(wanted)}\n\n"
        'Reply as {"legs": [{"number": "...", "from": "CODE", "to": "CODE", '
        '"scheduledDep": "YYYY-MM-DDTHH:MM+05:30", "scheduledArr": "YYYY-MM-DDTHH:MM+05:30"}]}. '
        "Use the station or airport codes written in the message."
    )
    try:
        answer = model.complete(_MODEL_SYSTEM, prompt)
    except Exception:  # any client or network failure just means no help from the model
        return None
    return _json_legs(answer)


MAX_MODEL_ANSWER_CHARS = 4000


def _json_legs(answer: str) -> list[dict[str, Any]] | None:
    """The legs in a model's answer, treated as untrusted data: size-capped, then validated field by field later."""
    if len(answer) > MAX_MODEL_ANSWER_CHARS:
        return None
    start, end = answer.find("{"), answer.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        payload = json.loads(answer[start : end + 1])
    except json.JSONDecodeError:
        return None
    legs = payload.get("legs") if isinstance(payload, dict) else None
    if not isinstance(legs, list):
        return None
    return [leg for leg in legs if isinstance(leg, dict)]


def _merge(
    drafts: Sequence[_Draft], proposals: Sequence[dict[str, Any]], text: str, today: date
) -> tuple[list[_Draft], list[str]]:
    """Fill each draft's missing fields from the model's matching leg; returns the drafts and what was filled."""
    by_number = {_normalise_number(str(p.get("number", ""))): p for p in proposals}
    evidence = _Evidence.of(text, today)
    merged: list[_Draft] = []
    filled: list[str] = []
    for draft in drafts:
        proposal = by_number.get(_normalise_number(draft.number))
        updated, names = _fill(draft, proposal, evidence) if proposal else (draft, [])
        merged.append(updated)
        filled += [f"{draft.number} {name}" for name in names]
    return merged, filled


def _normalise_number(number: str) -> str:
    return re.sub(r"[\s-]", "", number).upper()


@dataclass(frozen=True)
class _Evidence:
    """What the message itself contains, so a model value can be checked against it."""

    codes: frozenset[str]
    times: frozenset[time]
    dates: frozenset[date]

    @staticmethod
    def of(text: str, today: date) -> _Evidence:
        times = {_parse_time(m.group(0)) for m in TIME_RE.finditer(text)}
        return _Evidence(
            codes=frozenset(re.findall(r"\b[A-Z]{2,5}\b", text)) - NOT_PLACES,
            times=frozenset(t for t in times if t is not None),
            dates=frozenset(h.value for h in _dates(text, today) if h.value is not None),
        )


def _fill(draft: _Draft, proposal: dict[str, Any], evidence: _Evidence) -> tuple[_Draft, list[str]]:
    gaps = _missing_fields(draft)
    changes: dict[str, Any] = {}
    for field_name, attr in (("from", "from_"), ("to", "to")):
        value = proposal.get(field_name)
        if field_name in gaps and _valid_code(value, draft.mode, evidence):
            changes[attr] = value
    dep = draft.dep
    if "scheduledDep" in gaps:
        dep = _valid_time(proposal.get("scheduledDep"), evidence, evidence.dates)
        if dep is not None and (draft.arr is None or dep < draft.arr):
            changes["dep"] = dep
    if "scheduledArr" in gaps and dep is not None:
        arrival_days = frozenset(dep.date() + timedelta(days=n) for n in range(ARRIVAL_DAYS_MAX + 1))
        arr = _valid_time(proposal.get("scheduledArr"), evidence, evidence.dates | arrival_days)
        if arr is not None and arr > dep:
            changes["arr"] = arr
    names = {"from_": "from", "to": "to", "dep": "scheduledDep", "arr": "scheduledArr"}
    return replace(draft, **changes), [names[key] for key in changes]


def _valid_code(value: object, mode: Mode, evidence: _Evidence) -> bool:
    return isinstance(value, str) and re.fullmatch(CODE_PATTERN[mode], value) is not None and value in evidence.codes


def _valid_time(value: object, evidence: _Evidence, allowed_dates: frozenset[date]) -> datetime | None:
    """An ISO time in IST whose clock time is written in the message and whose date is allowed."""
    if not isinstance(value, str) or ISO_IST_RE.fullmatch(value) is None:
        return None
    try:
        when = parse_iso(value)
    except ValueError:
        return None
    if when.time() not in evidence.times or when.date() not in allowed_dates:
        return None
    return when
