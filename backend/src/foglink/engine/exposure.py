"""Fog exposure score for one leg (0 to 100, higher is worse).

This is an exposure score, not a probability: it says how much of the leg's departure and arrival hours fall in
fog by history and by tomorrow's forecast. The formula, applied to each end of the leg:

1. History: percent of past reports below 550 m at that airport in that IST hour (fog_climatology.json).
2. Forecast, when the leg is inside the airport forecast: the band at that hour mapped to
   clear 0, mist 30, fog 70, dense 100.
3. End score: the average of 1 and 2 when both exist, otherwise whichever exists.
4. Flights only: an airport certified for CAT III landings multiplies its end score by 0.8, because it can keep
   landing below 300 m runway visual range. Trains are not affected by runway equipment.
5. Leg score: the worse of the two ends, rounded.

The weights in steps 2 to 4 are design choices for ranking, not measured effects. Every step writes a line to
`reasons` with the numbers used.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from foglink.engine.contract import FogBand, FogClimatology, FogExposure, FogHour, Lang, Mode
from foglink.engine.text import band_name, t
from foglink.engine.timeutil import ist_hhmm, ist_hour

FORECAST_BAND_SCORE: dict[FogBand, int] = {"clear": 0, "mist": 30, "fog": 70, "dense": 100}
HISTORY_SHARE_WITH_FORECAST = 0.5
CAT3_FACTOR = 0.8


@dataclass(frozen=True)
class EndFog:
    """What is known about fog at one end of a leg."""

    label: str  # "DEL" or "NDLS (via DEL airport)"
    climatology: FogClimatology | None
    forecastBand: FogBand | None  # None when the time is outside the forecast
    forecastVisibilityM: int | None
    cat3: bool  # only used for flights
    proxyNote: str | None = None  # set when a station borrows its nearest airport's data
    forecastKind: str = "forecast"  # "live" (latest report), "forecast", or a TEMPO/PROB group name


def _hour_record(clim: FogClimatology, hour: int) -> FogHour | None:
    """The record for this IST hour, or the nearest hour within one hour if the file skips it."""
    by_hour = {h.hourIST: h for h in clim.byHour if h.pctBelow550 is not None}
    for candidate in (hour, (hour - 1) % 24, (hour + 1) % 24):
        if candidate in by_hour:
            return by_hour[candidate]
    return None


def _fmt(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def _kind(lang: Lang, kind: str) -> str:
    if kind in ("live", "forecast"):
        return t(lang, f"exp.kind.{kind}")
    return t(lang, "exp.kind.variation", kind=kind)


def _end_score(
    role: str, when: datetime, end: EndFog, mode: Mode, reasons: list[str], lang: Lang
) -> tuple[float | None, float | None]:
    """Returns (end score, history percent used)."""
    if end.proxyNote:
        reasons.append(end.proxyNote)
    where = {"role": role, "place": end.label, "time": ist_hhmm(when)}
    hist: float | None = None
    if end.climatology is None:
        reasons.append(t(lang, "exp.no_place", **where))
    else:
        rec = _hour_record(end.climatology, ist_hour(when))
        if rec is None or rec.pctBelow550 is None:
            reasons.append(t(lang, "exp.no_hour", **where))
        else:
            hist = rec.pctBelow550
            c = end.climatology
            reasons.append(
                t(
                    lang,
                    "exp.history",
                    **where,
                    pct=_fmt(hist),
                    hour=f"{rec.hourIST:02d}",
                    window=c.window,
                    winters=", ".join(c.winters),
                    reports=rec.reports,
                )
            )

    fc: int | None = None
    if end.forecastBand is not None:
        fc = FORECAST_BAND_SCORE[end.forecastBand]
        vis = f"{end.forecastVisibilityM} m, " if end.forecastVisibilityM is not None else ""
        reasons.append(
            t(
                lang,
                "exp.forecast",
                kind=_kind(lang, end.forecastKind),
                place=end.label,
                vis=vis,
                band=band_name(lang, end.forecastBand),
                score=fc,
            )
        )

    score: float | None
    if hist is not None and fc is not None:
        avg = HISTORY_SHARE_WITH_FORECAST * hist + (1 - HISTORY_SHARE_WITH_FORECAST) * fc
        reasons.append(t(lang, "exp.average", place=end.label, hist=_fmt(hist), fc=fc, avg=_fmt(avg)))
        score = avg
    elif hist is not None:
        score = hist
    elif fc is not None:
        score = float(fc)
    else:
        score = None

    if score is not None and mode == "flight" and end.cat3:
        reduced = score * CAT3_FACTOR
        reasons.append(
            t(lang, "exp.cat3", place=end.label, score=_fmt(score), factor=CAT3_FACTOR, reduced=_fmt(reduced))
        )
        score = reduced
    return score, hist


def leg_exposure(
    mode: Mode, dep_time: datetime, arr_time: datetime, dep: EndFog, arr: EndFog, lang: Lang = "en"
) -> FogExposure:
    reasons: list[str] = []
    dep_score, dep_hist = _end_score(t(lang, "exp.departs"), dep_time, dep, mode, reasons, lang)
    arr_score, arr_hist = _end_score(t(lang, "exp.arrives"), arr_time, arr, mode, reasons, lang)
    known = [s for s in (dep_score, arr_score) if s is not None]
    if known:
        score = round(max(known))
        reasons.append(t(lang, "exp.worse_end", score=score))
    else:
        score = 0
        reasons.append(t(lang, "exp.unknown"))
    return FogExposure(
        score=score,
        depHourPctBelow550=dep_hist,
        arrHourPctBelow550=arr_hist,
        forecastBandAtDep=dep.forecastBand,
        forecastBandAtArr=arr.forecastBand,
        reasons=reasons,
    )
