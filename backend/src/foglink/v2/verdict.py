"""The verdict on a whole trip and the answers to a traveller's questions, from the ranked risks, the recorded runs,
the handovers, the arrival and the leave time. Built from numbers and codes (never from another sentence), so it reads
the same in English and Hindi. Plain code, no text model."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Literal

from foglink.engine.contract import Lang
from foglink.engine.timeutil import IST, parse_iso
from foglink.v2.model import (
    Handover,
    JourneyLeg,
    Label,
    LeaveHome,
    LegEstimate,
    LegHistory,
    Risk,
    TimeRange,
    TrainLegInput,
    Verdict,
    VerdictAnswer,
)
from foglink.v2.text import duration, t

Name = Callable[[str, Lang, str | None], str]
Level = Literal["low", "medium", "high"]
_LEVEL_ORDER = {"low": 0, "medium": 1, "high": 2}
_COUNT_WORDS = {
    "en": {2: "Two", 3: "Three", 4: "Four", 5: "Five"},
    "hi": {2: "दो", 3: "तीन", 4: "चार", 5: "पाँच"},
}
_DAYS = {
    "en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
    "hi": ("सोम", "मंगल", "बुध", "गुरु", "शुक्र", "शनि", "रवि"),
}
_MONTHS = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "hi": ("जन॰", "फ़र॰", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अग॰", "सित॰", "अक्टू॰", "नव॰", "दिस॰"),
}


def _day(at: datetime, lang: Lang) -> str:
    local = at.astimezone(IST)
    return f"{_DAYS[lang][local.weekday()]} {local.day} {_MONTHS[lang][local.month - 1]}"


def _number(legs: dict[str, JourneyLeg], leg_id: str | None) -> str:
    leg = legs.get(leg_id or "")
    return getattr(leg, "number", "") or ""


def _risk_phrase(r: Risk, legs: dict[str, JourneyLeg], handovers: list[Handover], place: Name, lang: Lang) -> str:
    """A short clause for one risk, from its numbers (not its own text)."""
    number = _number(legs, r.legId)
    if r.kind == "cancellation" and r.count is not None:
        return t(lang, "verdict.r.cancel", number=number, n=r.count.n, of=r.count.of)
    if r.kind == "long-delay" and r.count is not None:
        return t(lang, "verdict.r.late", number=number, n=r.count.n, of=r.count.of)
    if r.kind == "diverted":
        return t(lang, "verdict.r.diverted", number=number)
    if r.kind == "tight-change" and r.handover is not None:
        a = legs.get(r.handover.fromLegId)
        where = place(getattr(a, "to", ""), lang, getattr(a, "kind", None)) if a is not None else ""
        h = next((x for x in handovers if x.toLegId == r.handover.toLegId), None)
        key = "verdict.r.miss" if h is not None and h.verdict == "miss" else "verdict.r.tight"
        return t(lang, key, place=where)
    if r.kind in ("fog", "flight-fog"):
        if r.count is not None and r.count.n:
            return t(lang, "verdict.r.fog", number=number, n=r.count.n)
        return t(lang, "verdict.r.fog_now", number=number)
    return number


def headline(
    risks: list[Risk], legs: dict[str, JourneyLeg], handovers: list[Handover], place: Name, lang: Lang
) -> tuple[Level, str]:
    """(level, headline). Level is the highest risk level; the headline counts the serious (high) risks."""
    high = [r for r in risks if r.level == "high"]
    medium = [r for r in risks if r.level == "medium"]
    if high:
        first = _risk_phrase(high[0], legs, handovers, place, lang)
        if len(high) == 1:
            return "high", t(lang, "verdict.high.one", what=first)
        words = _COUNT_WORDS[lang].get(len(high), str(len(high)))
        return "high", t(lang, "verdict.high.many", count=words, what=first)
    if medium:
        key = "verdict.medium.one" if len(medium) == 1 else "verdict.medium.many"
        return "medium", t(lang, key, n=len(medium), what=_risk_phrase(medium[0], legs, handovers, place, lang))
    if risks:
        return "low", t(lang, "verdict.low")
    return "low", t(lang, "verdict.none")


def _late_answer(number: str, est: LegEstimate | None, hist: LegHistory | None, place: str, lang: Lang) -> str | None:
    if est is not None:
        live = next((i for i in est.inputs if i.kind == "live-delay" and i.label == "live" and i.minutes), None)
        if live is not None and live.minutes:
            return t(lang, "ans.late.live", number=number, minutes=live.minutes)
    stop = hist.arrival if hist is not None else None
    if stop is None:
        return None
    if stop.meanLateMinutes > 0:
        return t(
            lang, "ans.late.history", number=number, mean=stop.meanLateMinutes, place=place, worst=stop.worstLateMinutes
        )
    return t(lang, "ans.late.early", number=number, place=place, worst=stop.worstLateMinutes)


def answers(
    legs: list[JourneyLeg],
    estimates: dict[str, LegEstimate],
    histories: dict[str, LegHistory | None],
    risks: list[Risk],
    handovers: list[Handover],
    final: tuple[TimeRange, str, str] | None,
    leave: LeaveHome | None,
    fog_statement: str | None,
    place: Name,
    lang: Lang,
    later_check_from: datetime | None = None,
) -> list[VerdictAnswer]:
    out: list[VerdictAnswer] = []
    by_id = {leg.id: leg for leg in legs}
    trains = [leg for leg in legs if isinstance(leg, TrainLegInput)]

    def level_of(kind: str, leg_id: str | None = None) -> Level | None:
        found = [r for r in risks if r.kind == kind and (leg_id is None or r.legId == leg_id)]
        return max((r.level for r in found), key=lambda x: _LEVEL_ORDER[x]) if found else None

    # Will it run?
    run_parts: list[str] = []
    run_label: Label = "history"
    for leg in trains:
        e = estimates.get(leg.id)
        if e is not None and e.state in ("cancelled", "diverted"):
            run_parts.append(t(lang, f"ans.run.{e.state}", number=leg.number))
            run_label = "live"
            continue
        leg_hist = histories.get(leg.id)
        rel = leg_hist.reliability if leg_hist is not None else None
        if rel is not None:
            key = "ans.run.cancelled_runs" if rel.cancelledRuns else "ans.run.none"
            run_parts.append(t(lang, key, number=leg.number, n=rel.cancelledRuns, of=rel.runsChecked))
    if run_parts:
        lv = level_of("cancellation") or level_of("diverted")
        out.append(VerdictAnswer("will-it-run", t(lang, "q.run"), "; ".join(run_parts), run_label, lv))

    # How late?
    late_parts: list[str] = []
    late_label: Label = "history"
    for leg in trains:
        e = estimates.get(leg.id)
        part = _late_answer(leg.number, e, histories.get(leg.id), place(leg.to, lang, "train"), lang)
        if part is not None:
            late_parts.append(part)
            if "live" in part or (
                e and any(i.label == "live" and i.kind == "live-delay" and i.minutes for i in e.inputs)
            ):
                late_label = "live"
    if late_parts:
        out.append(
            VerdictAnswer("how-late", t(lang, "q.late"), "; ".join(late_parts), late_label, level_of("long-delay"))
        )

    # Will my changes hold?
    change_parts: list[str] = []
    worst: Level | None = None
    for h in handovers:
        a = by_id.get(h.fromLegId)
        if a is None or not hasattr(a, "to"):
            continue
        where = place(str(getattr(a, "to", "")), lang, getattr(a, "kind", None))
        rng = h.bufferMinutes
        if h.verdict == "unknown" or rng is None:
            change_parts.append(t(lang, "ans.change.unknown", place=where))
            continue
        spare = rng.likely - h.neededMinutes
        if h.verdict == "miss":
            change_parts.append(t(lang, "ans.change.miss", place=where, likely=rng.likely, needed=h.neededMinutes))
            worst = "high"
        elif h.verdict == "tight":
            change_parts.append(t(lang, "ans.change.tight", place=where, spare=max(spare, 0)))
            worst = worst or "medium"
        else:
            change_parts.append(t(lang, "ans.change.safe", place=where, spare=duration(lang, spare)))
            worst = worst or "low"
    if change_parts:
        out.append(VerdictAnswer("changes", t(lang, "q.changes"), " ".join(change_parts), "estimate", worst))

    # When do I arrive?
    if final is not None:
        rng_a, code, mode = final
        latest = parse_iso(rng_a.latest)
        text = t(
            lang,
            "ans.arrive",
            place=place(code, lang, mode),
            earliest=rng_a.earliest[11:16],
            latest=rng_a.latest[11:16],
            day=_day(latest, lang),
        )
        out.append(VerdictAnswer("arrive", t(lang, "q.arrive"), text, rng_a.label))

    # When do I leave?
    if leave is not None:
        out.append(
            VerdictAnswer(
                "leave", t(lang, "q.leave"), t(lang, "ans.leave", latest=leave.range.latest[11:16]), "estimate"
            )
        )
    elif later_check_from is not None:
        out.append(
            VerdictAnswer(
                "leave", t(lang, "q.leave"), t(lang, "ans.leave.later", day=_day(later_check_from, lang)), "estimate"
            )
        )

    # Fog?
    if fog_statement:
        out.append(
            VerdictAnswer("fog", t(lang, "q.fog"), fog_statement, "estimate", level_of("fog") or level_of("flight-fog"))
        )
    return out


def verdict(
    risks: list[Risk],
    legs: list[JourneyLeg],
    handovers: list[Handover],
    answer_list: list[VerdictAnswer],
    place: Name,
    lang: Lang,
    override: str | None = None,
) -> Verdict:
    by_id = {leg.id: leg for leg in legs}
    level, line = headline(risks, by_id, handovers, place, lang)
    if override:
        line = override  # cannot-assess keeps its own text
    return Verdict(level, line, answer_list)
