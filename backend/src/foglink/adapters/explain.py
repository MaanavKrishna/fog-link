"""A short plain-language summary of a trip assessment, in English or Hindi.

The summary is filled in from the assessment alone: no new facts, numbers or advice. A text model, when one is
given, may only rephrase that text, and its answer is thrown away unless it keeps exactly the same numbers.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from foglink.adapters.llm import TextModel
from foglink.engine.contract import Connection, FogBand, Lang, Leg, Right, TripAssessment, Verdict
from foglink.engine.timeutil import ist_hhmm, parse_iso

TOP_ACTIONS = 3
MAX_GROWTH = 2  # a rephrased text may be at most this many times longer than the template
NUMBER_RE = re.compile(r"\d+")  # str patterns match every Unicode digit, Devanagari included


@dataclass(frozen=True)
class Explanation:
    text: str
    generatedBy: Literal["model", "template"]


@dataclass(frozen=True)
class _Words:
    """Every phrase of the template, for one language. Codes, numbers and times stay as digits."""

    language: str
    headline: str
    connections: str
    connection: str
    spare: str
    short: str
    spare_unknown: str
    fog: str
    fog_line: str
    time_unknown: str
    actions: str
    action: str
    by: str
    rights: str
    right: str
    confirm_train: str
    confirm_flight: str
    verdicts: Mapping[Verdict, str]
    bands: Mapping[FogBand | None, str]


ENGLISH = _Words(
    language="English",
    headline="{text}",
    connections="Connections:",
    connection="- {before} to {after}: {verdict}, {spare}.",
    spare="{minutes} min to spare",
    short="{minutes} min short",
    spare_unknown="spare time not known",
    fog="Fog at departure:",
    fog_line="- {number} from {place} at {time}: {band}.",
    time_unknown="a time not known",
    actions="Do next:",
    action="{index}. {title}{by}.",
    by=" (by {time})",
    rights="Rights to check:",
    right="- {situation}: not settled, {confirm}.",
    confirm_train="confirm on IRCTC",
    confirm_flight="confirm with the airline",
    verdicts={"safe": "safe", "tight": "tight", "risky": "risky", "unknown": "not known yet"},
    bands={"clear": "clear", "mist": "mist", "fog": "fog", "dense": "dense fog", None: "no forecast"},
)

HINDI = _Words(
    language="Hindi, in Devanagari script",
    headline="कुल मिलाकर: {verdict}।",
    connections="कनेक्शन:",
    connection="- {before} से {after}: {verdict}, {spare}।",
    spare="{minutes} मिनट बचे हैं",
    short="{minutes} मिनट कम हैं",
    spare_unknown="बचा हुआ समय पता नहीं",
    fog="रवाना होते समय कोहरा:",
    fog_line="- {number} ({place}, {time}): {band}।",
    time_unknown="समय पता नहीं",
    actions="अब क्या करें:",
    action="{index}. {title}{by}।",
    by=" ({time} तक)",
    rights="इन अधिकारों की जांच करें:",
    right="- {situation}: यह नियम पक्का नहीं है, {confirm}।",
    confirm_train="IRCTC पर पुष्टि करें",
    confirm_flight="एयरलाइन से पुष्टि करें",
    verdicts={"safe": "सुरक्षित", "tight": "समय कम है", "risky": "जोखिम भरा", "unknown": "अभी पता नहीं"},
    bands={"clear": "साफ़", "mist": "हल्की धुंध", "fog": "कोहरा", "dense": "घना कोहरा", None: "पूर्वानुमान नहीं मिला"},
)

WORDS: dict[Lang, _Words] = {"en": ENGLISH, "hi": HINDI}

_SYSTEM = (
    "You rewrite a short travel note so it is easier to read. Write in {language}. "
    "Keep every train number, flight number, station code, airport code and time exactly as written. "
    "Do not add facts, numbers, advice or opinions, and do not leave any out. Reply with the rewritten note only."
)


def explain(assessment: TripAssessment, lang: Lang, model: TextModel | None) -> Explanation:
    """The template summary, or a text model's rephrasing of it when that passes `is_faithful`."""
    template = render_template(assessment, lang)
    if model is None:
        return Explanation(template, "template")
    try:
        candidate = model.complete(_SYSTEM.format(language=WORDS[lang].language), template).strip()
    except Exception:  # any client or network failure falls back to the template
        return Explanation(template, "template")
    if is_faithful(candidate, template):
        return Explanation(candidate, "model")
    return Explanation(template, "template")


# Words that carry a verdict or a state. A rephrasing may not use one the template does not use, so a text model
# cannot turn "Tight" into "Safe" or call a flight cancelled.
VERDICT_WORDS = (
    "safe",
    "tight",
    "risky",
    "cancel",
    "divert",
    "on time",
    "on-time",
    "guarantee",
    "सुरक्षित",
    "समय कम",
    "जोखिम",
    "रद्द",
    "समय पर",
    "पक्का",
)


def fact_lines(template: str) -> list[str]:
    """Template lines that state a fact with a number (verdict, spare or short minutes, times, fog at a time)."""
    return [line.strip() for line in template.splitlines() if NUMBER_RE.search(line)]


def is_faithful(candidate: str, template: str) -> bool:
    """A rephrasing is used only if it keeps every fact line word for word, the template's numbers in order, adds
    no verdict word, is non-empty and at most MAX_GROWTH times longer. So the model can reword headings and rule
    text but cannot turn "30 min to spare" into "30 min short", or "is at risk" into "is fine"."""
    if not candidate.strip() or len(candidate) > MAX_GROWTH * len(template):
        return False
    if any(line not in candidate for line in fact_lines(template)):
        return False
    lower_c, lower_t = candidate.lower(), template.lower()
    if any(word in lower_c and word not in lower_t for word in VERDICT_WORDS):
        return False
    return _numbers(candidate) == _numbers(template)


def _numbers(text: str) -> list[int]:
    """Every number in order of appearance, so swapping two numbers is caught as well as adding or dropping one."""
    return [int(digits) for digits in NUMBER_RE.findall(text)]  # int() reads Devanagari digits too


def render_template(assessment: TripAssessment, lang: Lang) -> str:
    words = WORDS[lang]
    legs = {leg.id: leg for leg in assessment.legs}
    headline = assessment.headline
    lines = [words.headline.format(text=headline.text, verdict=words.verdicts[headline.verdict])]
    if assessment.connections:
        lines.append(words.connections)
        lines += [_connection_line(c, legs, words) for c in assessment.connections]
    if assessment.legs:
        bands = {e.legId: e.exposure.forecastBandAtDep for e in assessment.exposures}
        lines.append(words.fog)
        lines += [_fog_line(leg, bands.get(leg.id), words) for leg in assessment.legs]
    if assessment.actions:
        lines.append(words.actions)
        for index, action in enumerate(assessment.actions[:TOP_ACTIONS], start=1):
            by = words.by.format(time=_hhmm(action.deadline)) if action.deadline else ""
            lines.append(words.action.format(index=index, title=action.title.rstrip(". "), by=by))
    unsettled = [r for r in assessment.rights if r.rule.status == "unsettled"]
    if unsettled:
        lines.append(words.rights)
        lines += [_right_line(r, words) for r in unsettled]
    return "\n".join(lines)


def _connection_line(connection: Connection, legs: Mapping[str, Leg], words: _Words) -> str:
    if connection.bufferMinutes is None:
        spare = words.spare_unknown
    else:
        minutes = connection.bufferMinutes - connection.neededMinutes
        spare = (words.spare if minutes >= 0 else words.short).format(minutes=abs(minutes))
    return words.connection.format(
        before=_number(connection.fromLegId, legs),
        after=_number(connection.toLegId, legs),
        verdict=words.verdicts[connection.verdict],
        spare=spare,
    )


def _number(leg_id: str, legs: Mapping[str, Leg]) -> str:
    leg = legs.get(leg_id)
    return leg.number if leg is not None else leg_id


def _fog_line(leg: Leg, band: FogBand | None, words: _Words) -> str:
    when = _hhmm(leg.scheduledDep) if leg.scheduledDep else words.time_unknown
    return words.fog_line.format(number=leg.number, place=leg.from_, time=when, band=words.bands[band])


def _right_line(right: Right, words: _Words) -> str:
    confirm = words.confirm_train if right.rule.mode == "train" else words.confirm_flight
    return words.right.format(situation=right.rule.situation.rstrip(". "), confirm=confirm)


def _hhmm(iso: str) -> str:
    return ist_hhmm(parse_iso(iso))
