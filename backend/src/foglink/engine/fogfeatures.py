"""Features for the fog probability model, built from raw airport reports. Standard library only.

This is a line-by-line port of the data pipeline's feature code (data/build/fogmodel_data.py), so the live service
computes exactly what the model was trained on. Times are IST wall-clock minutes, as in the training data.

- Issue time: the evening before the target morning, at the model's issue hour (IST).
- Only reports strictly before the issue time are read.
- No report in the 2 hours before the issue time: no features, and so no probability.
- A value that cannot be computed is missing (None); the model file says how each scorer routes a missing value.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from foglink.engine.timeutil import IST

NAN = float("nan")

_WIND = re.compile(r"\b(\d{3}|VRB)(\d{2,3})(?:G\d{2,3})?(KT|MPS)\b")
_VIS = re.compile(r"\b(?:\d{3}|VRB)\d{2,3}(?:G\d{2,3})?(?:KT|MPS)(?: \d{3}V\d{3})? (\d{4}|CAVOK)\b")
_TEMP = re.compile(r"\s(M?\d{2})/(M?\d{2})\s")
_QNH = re.compile(r"\sQ(\d{4})\b")
_ALT = re.compile(r"\sA(\d{4})\b")
_FG = re.compile(r"(?<![A-Z])(?:MI|BC|PR|FZ|VC)?FG\b")
_BR = re.compile(r"(?<![A-Z])BR\b")
_HZ = re.compile(r"(?<![A-Z])HZ\b")
_RAIN = re.compile(r"(?<![A-Z])[-+]?(?:SH|TS)?(?:RA|DZ)\b")

FOG_M = 550
DENSE_M = 200
RECENT_REPORT_MINUTES = 120
# The live history must reach this far back before the issue time, or the 7-day and hours-since-fog features would
# be computed from a shorter window than the model saw. A little under 168 so that a 168-hour refill taken shortly
# after the issue time still counts.
MIN_HISTORY_HOURS = 160
HOURS_SINCE_FOG_CAP = 168.0  # matches the training code; the live history refills 168 hours


@dataclass(frozen=True)
class Parsed:
    vis: float
    t: float
    td: float
    wspd: float
    wdir: float
    p: float
    fg: int
    br: int
    hz: int
    rain: int


def _c(s: str) -> float:
    return -float(s[1:]) if s.startswith("M") else float(s)


def parse_report(metar: str) -> Parsed:
    body = metar.split(" RMK")[0].split(" NOSIG")[0].split(" TEMPO")[0].split(" BECMG")[0]
    vis = t = td = wspd = wdir = p = NAN
    if m := _VIS.search(body):
        vis = 9999.0 if m.group(1) == "CAVOK" else float(m.group(1))
    if m := _WIND.search(body):
        wspd = float(m.group(2)) * (1.94384 if m.group(3) == "MPS" else 1.0)
        wdir = NAN if m.group(1) == "VRB" else float(m.group(1))
    if m := _TEMP.search(" " + body + " "):
        t, td = _c(m.group(1)), _c(m.group(2))
    if m := _QNH.search(body):
        p = float(m.group(1))
    elif m := _ALT.search(body):
        p = round(float(m.group(1)) / 100 * 33.8639, 1)
    return Parsed(
        vis, t, td, wspd, wdir, p,
        int(bool(_FG.search(body))), int(bool(_BR.search(body))), int(bool(_HZ.search(body))),
        int(bool(_RAIN.search(body))),
    )  # fmt: skip


def _finite(xs: Sequence[float]) -> list[float]:
    return [x for x in xs if not math.isnan(x)]


def _nanmin(xs: Sequence[float]) -> float:
    f = _finite(xs)
    return min(f) if f else NAN


def _nanmax(xs: Sequence[float]) -> float:
    f = _finite(xs)
    return max(f) if f else NAN


def _nanmean(xs: Sequence[float]) -> float:
    f = _finite(xs)
    return math.fsum(f) / len(f) if f else NAN


def _mean(xs: Sequence[float]) -> float:
    return math.fsum(xs) / len(xs) if xs else NAN


def _vlog(v: float) -> float:
    return NAN if math.isnan(v) else math.log10(max(v, 25.0))


def _lt(v: float, limit: float) -> bool:
    return not math.isnan(v) and v < limit


def _minute(dt: datetime) -> int:
    """Minutes since the epoch of an IST wall-clock time (naive), the training data's time axis."""
    return int((dt - datetime(1970, 1, 1)).total_seconds() // 60)


def season_start(day: date) -> date | None:
    """1 November of the winter the day belongs to, for days from 2 November to the end of February."""
    if day.month in (11, 12):
        return date(day.year, 11, 1)
    if day.month in (1, 2):
        return date(day.year - 1, 11, 1)
    return None


@dataclass(frozen=True)
class Reports:
    """One airport's reports: IST wall-clock minute and parsed values, sorted, one per time (the last one kept)."""

    minutes: list[int]
    rows: list[Parsed]

    @classmethod
    def from_raw(cls, items: Sequence[tuple[int, str]]) -> Reports:
        """From (unix seconds, raw text) pairs, as kept in the report history."""
        by_minute: dict[int, Parsed] = {}
        for unix, raw in sorted(items, key=lambda x: x[0]):
            local = datetime.fromtimestamp(unix, IST).replace(tzinfo=None)
            by_minute[_minute(local)] = parse_report(raw)
        keys = sorted(by_minute)
        return cls(keys, [by_minute[k] for k in keys])

    def before(self, m: int) -> int:
        """How many reports are strictly before minute m."""
        return bisect_left(self.minutes, m)


class NoFeatures(Exception):
    """Features cannot be built. `reason` is a short key the API turns into a sentence."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def build_features(
    reports: Reports, target_day: date, issue_hour: int, min_history_hours: int = MIN_HISTORY_HOURS
) -> dict[int, dict[str, float]]:
    """Features per target IST hour (0 to 11) of the morning `target_day`, issued at `issue_hour` IST the evening
    before. Raises NoFeatures when the day is outside the fog season the model covers ("outside_season"), there
    is no report in the 2 hours before the issue time ("no_recent_report"), or the history does not reach
    min_history_hours back from the issue time ("short_history")."""
    start = season_start(target_day)
    if start is None or target_day == start:
        raise NoFeatures("outside_season")
    midnight = datetime(target_day.year, target_day.month, target_day.day)
    issue = midnight - timedelta(days=1) + timedelta(hours=issue_hour)
    im = _minute(issue)
    k = reports.before(im)
    if not reports.minutes or reports.minutes[0] > im - min_history_hours * 60:
        raise NoFeatures("short_history")
    if k == 0 or im - reports.minutes[k - 1] > RECENT_REPORT_MINUTES:
        raise NoFeatures("no_recent_report")
    tm, rows = reports.minutes, reports.rows
    vis = [r.vis for r in rows]
    tt = [r.t for r in rows]
    td = [r.td for r in rows]
    ws = [r.wspd for r in rows]
    pp = [r.p for r in rows]
    spread = [a - b for a, b in zip(tt, td, strict=True)]
    last = k - 1

    def at_or_before(back: int) -> int | None:
        j = reports.before(im - back + 1) - 1
        if j < 0 or (im - back) - tm[j] > 60:
            return None
        return j

    j3, j24 = at_or_before(180), at_or_before(24 * 60)
    w6 = range(reports.before(im - 6 * 60), k)
    w24 = range(reports.before(im - 24 * 60), k)
    w7d = range(reports.before(im - 7 * 24 * 60), k)
    prev_day = datetime(target_day.year, target_day.month, target_day.day) - timedelta(days=1)
    pm = range(reports.before(_minute(prev_day)), reports.before(_minute(prev_day + timedelta(hours=12))))
    prev_vis = [vis[i] for i in pm]
    past_fog = [tm[i] for i in range(k) if _lt(vis[i], FOG_M)]

    def diff(series: list[float], j: int | None) -> float:
        return series[last] - series[j] if j is not None else NAN

    pd0 = _minute(prev_day)
    base = {
        "day_of_season": float((target_day - start).days),
        "vis_now_log": _vlog(vis[last]),
        "t_now": tt[last],
        "spread_now": spread[last],
        "wspd_now": ws[last],
        "calm_now": NAN if math.isnan(ws[last]) else float(ws[last] < 3),
        "p_now": pp[last],
        "br_now": float(rows[last].br),
        "hz_now": float(rows[last].hz),
        "p_trend_3h": diff(pp, j3),
        "p_trend_24h": diff(pp, j24),
        "t_trend_3h": diff(tt, j3),
        "spread_trend_3h": diff(spread, j3),
        "spread_min_6h": _nanmin([spread[i] for i in w6]),
        "wspd_mean_6h": _nanmean([ws[i] for i in w6]),
        "br_frac_6h": _mean([float(rows[i].br) for i in w6]),
        "hz_frac_6h": _mean([float(rows[i].hz) for i in w6]),
        "rain_24h": max((float(rows[i].rain) for i in w24), default=NAN),
        "t_max_24h": _nanmax([tt[i] for i in w24]),
        "td_mean_24h": _nanmean([td[i] for i in w24]),
        "prev_fog_hours": float(len({(tm[i] - pd0) // 60 for i in pm if _lt(vis[i], FOG_M)})) if len(pm) else NAN,
        "prev_min_vis_log": _vlog(_nanmin(prev_vis)),
        "hours_since_fog": min((im - past_fog[-1]) / 60.0, HOURS_SINCE_FOG_CAP) if past_fog else HOURS_SINCE_FOG_CAP,
        "fog_frac_7d": _mean([float(_lt(vis[i], FOG_M)) for i in w7d]) if len(w7d) else NAN,
    }
    out: dict[int, dict[str, float]] = {}
    for h in range(12):
        a, b = reports.before(pd0 + 60 * h), reports.before(pd0 + 60 * (h + 1))
        pv = _finite(vis[a:b])
        out[h] = {
            **base,
            "target_hour": float(h),
            "lead_hours": float(24 - issue_hour + h),
            "prev_same_hour_fog": float(any(v < FOG_M for v in pv)) if pv else NAN,
            "prev_same_hour_fog200": float(any(v < DENSE_M for v in pv)) if pv else NAN,
        }
    return out


def vector(
    features: dict[str, float], names: Sequence[str], airports: Sequence[str], airport: str
) -> list[float | None]:
    """The model's input: the named features in the model file's order (NaN becomes None, missing), then one 0/1
    column per airport the model covers."""
    return [None if math.isnan(features[n]) else features[n] for n in names] + [
        1.0 if a == airport else 0.0 for a in airports
    ]
