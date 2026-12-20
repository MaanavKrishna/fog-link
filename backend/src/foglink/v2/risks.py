"""Recorded-run history per train leg, how late a change can absorb, and a short ranked list of risks.

Counts, not probabilities: "on time on 43 of 72 recorded runs", "cancelled on 3 of its last 14 recorded runs". Fog
items repeat the per-stop fog odds already worked out (model or climatology), the worst stop per leg, never combined
across stops. Every threshold is a named constant listed in the answer's `constants`. Plain code, no text model."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any, Literal

from foglink.engine.contract import Lang, SourceRef
from foglink.engine.timeutil import IST
from foglink.v2.estimate import USUAL_FOG_PCT
from foglink.v2.model import (
    Constant,
    FogProbability,
    Handover,
    HandoverRef,
    HistoryReliability,
    HistoryStop,
    LegHistory,
    Risk,
    RiskCount,
    TrainLegInput,
)
from foglink.v2.text import t

MIN_RUNS = 10  # fewer recorded runs than this: the block is left out ("too few recorded runs")
CANCEL_HIGH_SHARE = 0.15  # cancelled on this share of recorded runs or more: high
CANCEL_MEDIUM_SHARE = 0.10
LATE_HIGH_MEAN_MINUTES = 60  # usually this late or more at the traveller's station: high
LATE_MEDIUM_MEAN_MINUTES = 20
FOG_HIGH = 0.4  # fog odds at the worst stop of a leg: 4 mornings in 10 or more is high
FOG_MEDIUM = 0.2
MAX_RISKS = 5
SPREAD_HISTORY_SHARE = 0.25  # the latest bound gains this share of (worst - mean) recorded lateness at the stop
SPREAD_HISTORY_CAP_MINUTES = 60
SPREAD_HISTORY_SINCE = "20 Dec 2026"  # widened after the first checked answer missed by 31 min

CONSTANTS = [
    Constant("history-min-runs", MIN_RUNS, "minutes", "Fewest recorded runs for a history figure (count, not minutes)"),
    Constant("risk-cancel-high", CANCEL_HIGH_SHARE, "factor", "Cancelled on this share of recorded runs: high"),
    Constant("risk-cancel-medium", CANCEL_MEDIUM_SHARE, "factor", "Cancelled on this share of recorded runs: medium"),
    Constant("risk-late-high", LATE_HIGH_MEAN_MINUTES, "minutes", "Mean lateness at your station: high"),
    Constant("risk-late-medium", LATE_MEDIUM_MEAN_MINUTES, "minutes", "Mean lateness at your station: medium"),
    Constant("risk-fog-high", FOG_HIGH, "factor", "Fog odds at the worst stop of a leg: high"),
    Constant("risk-fog-medium", FOG_MEDIUM, "factor", "Fog odds at the worst stop of a leg: medium"),
    Constant(
        "spread-history-share",
        SPREAD_HISTORY_SHARE,
        "factor",
        "Latest bound gains this share of (worst - mean) recorded lateness at the stop. On 20 Dec 2026 the "
        "latest-arrival bound was widened using each train's recorded runs, after the first checked answer missed by "
        "31 min.",
    ),
    Constant("spread-history-cap", SPREAD_HISTORY_CAP_MINUTES, "minutes", "Most the recorded runs can widen a bound"),
    Constant("risk-flight-fog-usual", USUAL_FOG_PCT / 100, "factor", "Fog odds at a flight's end counted as usual fog"),
]

_LEVEL = {"high": 0, "medium": 1, "low": 2}
_KIND = {"diverted": 0, "cancellation": 1, "tight-change": 2, "long-delay": 3, "fog": 4, "flight-fog": 5}

Namer = Callable[[str, Lang], str]


def _int(row: dict[str, Any], *names: str) -> int | None:
    for name in names:
        v = row.get(name)
        if isinstance(v, int | float) and not isinstance(v, bool):
            return round(v)
    return None


def _stop(row: dict[str, Any] | None, code: str, event: str, place: str, lang: Lang) -> HistoryStop | str | None:
    """A history block for one station, the "too few recorded runs" note, or None when there is no row."""
    if not row:
        return None
    runs = _int(row, "samples", "sampleCount")
    on_time = _int(row, "ontimeCount", "onTimeCount")
    mean = _int(row, "arrivalDelayMinutes" if event == "arrival" else "departureDelayMinutes", "meanDelayMinutes")
    worst = _int(row, "maxDelayMinutes")
    if runs is None or on_time is None or mean is None or worst is None:
        return None
    if runs < MIN_RUNS:
        return t(lang, "hist.too_few", place=place, runs=runs)
    key = f"hist.{event}" if mean > 0 else f"hist.{event}.early"
    text = t(lang, key, n=on_time, runs=runs, place=place, mean=abs(mean), worst=max(worst, 0))
    return HistoryStop(code, event, on_time, runs, mean, max(worst, 0), text)  # type: ignore[arg-type]


def leg_history(
    leg: TrainLegInput,
    delays: dict[tuple[str, str], dict[str, Any]],
    reliability: dict[str, dict[str, Any]],
    source: SourceRef,
    place: Namer,
    lang: Lang,
) -> LegHistory | None:
    notes: list[str] = []
    blocks: list[HistoryStop | None] = []
    for code, event in ((leg.from_, "departure"), (leg.to, "arrival")):
        got = _stop(delays.get((leg.number, code)), code, event, place(code, lang), lang)
        if isinstance(got, str):
            notes.append(got)
            got = None
        blocks.append(got)
    rel = None
    r = reliability.get(leg.number)
    if r:
        runs = _int(r, "samples", "sampleCount")
        cancel = r.get("cancelRate")
        divert = r.get("divertRate")
        if runs is not None and isinstance(cancel, int | float):
            if runs < MIN_RUNS:
                notes.append(t(lang, "hist.rel_too_few", runs=runs))
            else:
                cancelled = round(float(cancel) * runs)
                diverted = round(float(divert) * runs) if isinstance(divert, int | float) else 0
                text = t(lang, "hist.cancelled" if cancelled else "hist.not_cancelled", n=cancelled, runs=runs)
                if diverted:
                    text += " " + t(lang, "hist.diverted", n=diverted)
                rel = HistoryReliability(cancelled, diverted, runs, text)
    if blocks == [None, None] and rel is None and not notes:
        return None
    return LegHistory("history", source, blocks[0], blocks[1], rel, notes)


def history_widen(stop: HistoryStop | None) -> int:
    """Minutes to add to the latest bound at a stop where this train's recorded lateness has a long tail."""
    if stop is None or stop.runs < MIN_RUNS:
        return 0
    gap = stop.worstLateMinutes - max(stop.meanLateMinutes, 0)
    return max(0, min(SPREAD_HISTORY_CAP_MINUTES, round(SPREAD_HISTORY_SHARE * gap)))


def absorb(
    h: Handover,
    arriving_label: str,
    arriving: LegHistory | None,
    scheduled_slack: int | None,
    lang: Lang,
    flight: bool = False,
) -> None:
    """How late the arriving leg can be against its timetable before the change is missed, and that set against
    its recorded runs. `scheduled_slack`: next departure (earliest) minus scheduled arrival, minus ground minutes."""
    if scheduled_slack is None:
        return
    minutes = scheduled_slack - h.neededMinutes
    h.absorbMinutes = minutes
    if minutes <= 0:
        return
    stop = arriving.arrival if arriving is not None else None
    if stop is None:
        h.absorbText = t(lang, "absorb.plain", leg=arriving_label, minutes=minutes)
        if flight:
            h.absorbText += " " + t(lang, "absorb.flight_tail")
    elif minutes >= stop.worstLateMinutes:
        h.absorbText = t(
            lang, "absorb.never", leg=arriving_label, minutes=minutes, runs=stop.runs, worst=stop.worstLateMinutes
        )
    else:
        h.absorbText = t(
            lang,
            "absorb.history",
            leg=arriving_label,
            minutes=minutes,
            n=stop.onTimeRuns,
            runs=stop.runs,
            worst=stop.worstLateMinutes,
        )


def _fog_text(fp: FogProbability, place: str, lang: Lang) -> tuple[str, int]:
    n = max(0, min(10, round(fp.probability * 10)))
    hour = datetime.fromisoformat(fp.hour).astimezone(IST).hour if fp.hour else 0
    key = "risk.fog.climatology" if fp.method == "climatology" else "risk.fog"
    if n == 1:
        key += ".one"  # "1 morning in 10"
    return t(lang, key, n=n, place=place, hour=_hour_text(hour, lang)), n


def _hour_text(hour: int, lang: Lang) -> str:
    h12 = hour % 12 or 12
    if lang == "hi":
        return f"सुबह {h12} बजे" if hour < 12 else f"{h12} बजे"
    return f"{h12} am" if hour < 12 else f"{h12} pm"


Level = Literal["low", "medium", "high"]


def _level(value: float, high: float, medium: float) -> Level:
    return "high" if value >= high else "medium" if value >= medium else "low"


def rank(risks: Iterable[Risk]) -> list[Risk]:
    out = sorted(risks, key=lambda r: (_LEVEL[r.level], _KIND[r.kind]))[:MAX_RISKS]
    for r in out:
        r.fold = True if r.level == "low" else None
    return out


def summary(ranked: list[Risk], histories: list[tuple[str, LegHistory | None]], lang: Lang) -> str | None:
    """One line when every item is low: "12013: on time on 80 of 82 recorded runs; nothing unusual." per train."""
    if not ranked or any(r.level != "low" for r in ranked):
        return None
    lines = [
        t(lang, "risk.summary.train", number=number, n=h.arrival.onTimeRuns, runs=h.arrival.runs)
        for number, h in histories
        if h is not None and h.arrival is not None
    ]
    return " ".join(lines) if lines else t(lang, "risk.summary.none")


def history_risks(leg_id: str, label: str, hist: LegHistory | None, lang: Lang) -> list[Risk]:
    out: list[Risk] = []
    if hist is None:
        return out
    rel = hist.reliability
    if rel is not None:
        level = _level(rel.cancelledRuns / rel.runsChecked, CANCEL_HIGH_SHARE, CANCEL_MEDIUM_SHARE)
        text = t(lang, "risk.cancel", leg=label, n=rel.cancelledRuns, runs=rel.runsChecked)
        out.append(
            Risk(
                "cancellation",
                level,
                text,
                "history",
                legId=leg_id,
                count=RiskCount(rel.cancelledRuns, rel.runsChecked),
            )
        )
    stop = hist.arrival
    if stop is not None:
        level = _level(stop.meanLateMinutes, LATE_HIGH_MEAN_MINUTES, LATE_MEDIUM_MEAN_MINUTES)
        late = stop.runs - stop.onTimeRuns
        text = t(
            lang,
            "risk.late" if stop.meanLateMinutes > 0 else "risk.late.early",
            leg=label,
            n=late,
            runs=stop.runs,
            mean=max(stop.meanLateMinutes, 0),
            worst=stop.worstLateMinutes,
        )
        out.append(Risk("long-delay", level, text, "history", legId=leg_id, count=RiskCount(late, stop.runs)))
    return out


def handover_risk(h: Handover, a_label: str, b_label: str, worst: int | None, lang: Lang) -> Risk | None:
    ref = HandoverRef(h.fromLegId, h.toLegId)
    level: Level
    if h.verdict == "miss":
        level, key = "high", "risk.change.miss"
    elif h.verdict == "tight":
        level, key = "medium", "risk.change.tight"
    elif h.verdict == "safe" and h.absorbMinutes is not None and worst is not None and h.absorbMinutes < worst:
        level, key = "low", "risk.change.worst"
    else:
        return None
    text = t(lang, key, a=a_label, b=b_label, minutes=max(h.absorbMinutes or 0, 0), worst=worst or 0)
    return Risk("tight-change", level, text, "estimate", handover=ref)


def fog_risk(leg_id: str, flight: bool, fp: FogProbability | None, place: str, lang: Lang) -> Risk | None:
    if fp is None:
        return None
    level = _level(fp.probability, FOG_HIGH, FOG_MEDIUM)
    if level == "low":
        return None  # "about 0 mornings in 10" is no risk worth listing
    text, n = _fog_text(fp, place, lang)
    return Risk("flight-fog" if flight else "fog", level, text, fp.label, legId=leg_id, count=RiskCount(n, 10))


FLIGHT_FOG_USUAL_SHARE = USUAL_FOG_PCT / 100  # fog odds at an end at or above "usual fog": medium for a flight


def flight_band(
    leg_id: str,
    label: str,
    ends: list[tuple[str, bool, str | None, FogProbability | None]],
    lang: Lang,
    covered: bool = True,
) -> Risk:
    """One fog band per flight, plain code, label estimate. `ends`: (city, on the CAT III list, "observed" or
    "forecast" when fog below 550 m is reported or forecast there at the scheduled hour, fog odds there).
    High: fog reported or forecast at an end that is not on the CAT III list. Medium: fog reported or forecast at a
    CAT III end, or the fog odds at either end at or above usual fog. Otherwise low. Odds are never multiplied."""
    caveat = t(lang, "flight.caveat")
    for city, cat3, kind, _ in ends:
        if kind is not None and not cat3:
            text = t(lang, "flight.fog.high", leg=label, kind=t(lang, f"fogkind.{kind}"), city=city)
            return Risk("flight-fog", "high", f"{text} {caveat}", "estimate", legId=leg_id)
    for city, cat3, kind, _ in ends:
        if kind is not None and cat3:
            text = t(lang, "flight.fog.cat3", leg=label, kind=t(lang, f"fogkind.{kind}"), city=city)
            return Risk("flight-fog", "medium", f"{text} {caveat}", "estimate", legId=leg_id)
    odds = [(fp, city) for city, _, _, fp in ends if fp is not None and fp.supersededBy is None]
    if odds:
        fp, city = max(odds, key=lambda x: x[0].probability)
        if fp.probability >= FLIGHT_FOG_USUAL_SHARE:
            odds_text, n = _fog_text(fp, city, lang)
            text = t(lang, "flight.fog.odds", leg=label, odds=odds_text)
            return Risk("flight-fog", "medium", f"{text} {caveat}", "estimate", legId=leg_id, count=RiskCount(n, 10))
    # "No fog reported or forecast" only when a report or forecast covers the time; weeks ahead none exists yet.
    text = t(lang, "flight.fog.low" if covered else "flight.fog.unusual", leg=label)
    return Risk("flight-fog", "low", f"{text} {caveat}", "estimate", legId=leg_id)


def diverted_risk(leg_id: str, label: str, lang: Lang) -> Risk:
    return Risk("diverted", "high", t(lang, "risk.diverted", leg=label), "live", legId=leg_id)
