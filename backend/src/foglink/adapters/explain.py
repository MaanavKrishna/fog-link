"""A short plain-language summary of a trip assessment, in English or Hindi.

The summary is filled in from the assessment alone: no new facts, numbers or advice. A text model, when one is
given, may only rephrase that text, and its answer is thrown away unless every line that states a number survives
word for word (see `is_faithful`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from foglink.adapters.llm import TextModel
from foglink.engine.contract import FogBand, Lang, Right, TripAssessment
from foglink.engine.timeutil import ist_hhmm, parse_iso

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
    do_now: str
    by: str
    leg: str
    end: str
    rights: str
    right: str
    unsettled_train: str
    unsettled_flight: str
    bands: Mapping[FogBand | None, str]


ENGLISH = _Words(
    language="English",
    do_now="Do this: {title}{by}.",
    by=" by {time}",
    leg="{number}: {dep}; {arr}.",
    end="{place} {time} {band}",
    rights="Your rights:",
    right="- {action}",
    unsettled_train="Part of this is not settled in the official rules: confirm on IRCTC.",
    unsettled_flight="Part of this is not settled in the official rules: confirm with the airline.",
    bands={"clear": "clear", "mist": "mist", "fog": "fog", "dense": "dense fog", None: "no forecast"},
)

HINDI = _Words(
    language="Hindi, in Devanagari script",
    do_now="यह करें: {title}{by}।",
    by=" ({time} तक)",
    leg="{number}: {dep}; {arr}।",
    end="{place} {time} {band}",
    rights="आपके अधिकार:",
    right="- {action}",
    unsettled_train="इसका कुछ हिस्सा सरकारी नियमों में पक्का नहीं है: IRCTC पर पुष्टि करें।",
    unsettled_flight="इसका कुछ हिस्सा सरकारी नियमों में पक्का नहीं है: एयरलाइन से पुष्टि करें।",
    bands={"clear": "साफ़", "mist": "हल्की धुंध", "fog": "कोहरा", "dense": "घना कोहरा", None: "पूर्वानुमान नहीं"},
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


# Rights "one step away": the ones a late train, a slow flight or a missed connection would bring into play.
NEAR_TRIGGERS = frozenset(
    {"train-late-over-3h", "train-missed-connection", "missed-onward-flight", "flight-delayed-2h"}
)
MAX_RIGHTS = 2


def render_template(assessment: TripAssessment, lang: Lang) -> str:
    """Verdict and the one thing to do; fog at each end of each leg, one line per leg; at most two rights that
    apply now or are one step away; one line if any of them is unsettled. About 90 words for a two-leg trip."""
    words = WORDS[lang]
    lines = [assessment.headline.text]
    if assessment.actions:
        top = assessment.actions[0]
        by = words.by.format(time=_hhmm(top.deadline)) if top.deadline else ""
        lines.append(words.do_now.format(title=top.title.rstrip(". "), by=by))
    exposures = {e.legId: e.exposure for e in assessment.exposures}
    for leg in assessment.legs:
        exposure = exposures.get(leg.id)
        dep_band = exposure.forecastBandAtDep if exposure else None
        arr_band = exposure.forecastBandAtArr if exposure else None
        dep = words.end.format(place=leg.from_, time=_hhmm(leg.scheduledDep), band=words.bands[dep_band])
        arr = words.end.format(place=leg.to, time=_hhmm(leg.scheduledArr), band=words.bands[arr_band])
        lines.append(words.leg.format(number=leg.number, dep=dep, arr=arr))
    rights = relevant_rights(assessment)
    if rights:
        lines.append(words.rights)
        end = "." if lang == "en" else "।"
        lines += [words.right.format(action=r.rule.action.rstrip(". ।") + end) for r in rights]
        modes = {r.rule.mode for r in rights if r.rule.status == "unsettled"}
        if "train" in modes:
            lines.append(words.unsettled_train)
        if "flight" in modes:
            lines.append(words.unsettled_flight)
    return "\n".join(lines)


def relevant_rights(assessment: TripAssessment) -> list[Right]:
    """Rights that apply now first; then, when the trip is Tight or Risky or fog is forecast, those one step away.
    Never the traveller's own cancellation rules. At most MAX_RIGHTS, each rule once."""
    now = [r for r in assessment.rights if r.applies == "now"]
    pressured = any(c.verdict in ("tight", "risky") for c in assessment.connections) or any(
        band in ("fog", "dense")
        for e in assessment.exposures
        for band in (e.exposure.forecastBandAtDep, e.exposure.forecastBandAtArr)
    )
    near = [r for r in assessment.rights if r.applies != "now" and r.rule.trigger in NEAR_TRIGGERS] if pressured else []
    chosen: list[Right] = []
    for right in [*now, *near]:
        if right.rule.id not in {c.rule.id for c in chosen}:
            chosen.append(right)
    return chosen[:MAX_RIGHTS]


def _hhmm(iso: str) -> str:
    return ist_hhmm(parse_iso(iso)) if iso else "--:--"
