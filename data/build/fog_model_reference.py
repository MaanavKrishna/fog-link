"""Reference implementation of the Fog Link fog model. Pure Python, no third-party packages.

Two parts, both copied verbatim into the backend's dependency-free scoring package if wanted:
1. features(reports, issue, target_date, target_hour, airport_list): the feature vector, from airport reports.
2. predict(model, x): probability from out/fog_model.json for one feature vector.

Report dicts: {"valid": datetime (IST, naive), "vis": float|None (m), "t": float|None, "td": float|None,
"wspd": float|None (kt), "p": float|None (hPa), "br": 0/1, "hz": 0/1, "rain": 0/1}. Only reports with
valid < issue are read (the leakage guard); the caller may pass more, they are ignored. The model needs the
7 days (168 h) before issue: hours_since_fog is capped at 168 h and fog_frac_7d covers [issue - 168 h, issue).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

NAN = float("nan")

import re  # noqa: E402

WIND = re.compile(r"\b(\d{3}|VRB)(\d{2,3})(?:G\d{2,3})?(KT|MPS)\b")
VIS = re.compile(r"\b(?:\d{3}|VRB)\d{2,3}(?:G\d{2,3})?(?:KT|MPS)(?: \d{3}V\d{3})? (\d{4}|CAVOK)\b")
TEMP = re.compile(r"\s(M?\d{2})/(M?\d{2})\s")
QNH = re.compile(r"\sQ(\d{4})\b")
ALT = re.compile(r"\sA(\d{4})\b")
FG = re.compile(r"(?<![A-Z])(?:MI|BC|PR|FZ|VC)?FG\b")
BR = re.compile(r"(?<![A-Z])BR\b")
HZ = re.compile(r"(?<![A-Z])HZ\b")
RAIN = re.compile(r"(?<![A-Z])[-+]?(?:SH|TS)?(?:RA|DZ)\b")


def parse_report(metar: str, valid: datetime) -> dict:
    """Raw report text to a report dict. Rules: text after RMK, NOSIG, TEMPO or BECMG is ignored (forecast
    or remarks). Visibility = the 4-digit group right after the wind group (and an optional dddVddd group);
    CAVOK = 9999; no such group = None. Wind kt (MPS x 1.94384), VRB direction = None, gusts ignored.
    Temperature/dew point from "TT/DD" with M = minus. Pressure from Qnnnn hPa, else Annnn inHg x 33.8639
    rounded to 0.1. Weather flags: FG (with MI/BC/PR/FZ/VC), BR, HZ, RA/DZ (with -, +, SH, TS)."""
    body = metar.split(" RMK")[0].split(" NOSIG")[0].split(" TEMPO")[0].split(" BECMG")[0]
    out = {"valid": valid, "vis": None, "t": None, "td": None, "wspd": None, "wdir": None, "p": None,
           "fg": 0, "br": 0, "hz": 0, "rain": 0}
    m = VIS.search(body)
    if m:
        out["vis"] = 9999.0 if m.group(1) == "CAVOK" else float(m.group(1))
    m = WIND.search(body)
    if m:
        out["wspd"] = float(m.group(2)) * (1.94384 if m.group(3) == "MPS" else 1.0)
        out["wdir"] = None if m.group(1) == "VRB" else float(m.group(1))
    m = TEMP.search(" " + body + " ")
    if m:
        conv = (lambda s: -float(s[1:]) if s.startswith("M") else float(s))
        out["t"], out["td"] = conv(m.group(1)), conv(m.group(2))
    m = QNH.search(body)
    if m:
        out["p"] = float(m.group(1))
    else:
        m = ALT.search(body)
        if m:
            out["p"] = round(float(m.group(1)) / 100 * 33.8639, 1)
    out["fg"] = int(bool(FG.search(body)))
    out["br"] = int(bool(BR.search(body)))
    out["hz"] = int(bool(HZ.search(body)))
    out["rain"] = int(bool(RAIN.search(body)))
    return out


def _isnum(v) -> bool:
    return v is not None and v == v


def _vlog(v) -> float:
    return math.log10(max(v, 25.0)) if _isnum(v) else NAN


def _nanmin(xs):
    xs = [x for x in xs if _isnum(x)]
    return min(xs) if xs else NAN


def _nanmax(xs):
    xs = [x for x in xs if _isnum(x)]
    return max(xs) if xs else NAN


def _nanmean(xs):
    xs = [x for x in xs if _isnum(x)]
    return sum(xs) / len(xs) if xs else NAN


def _sub(a, b):
    return a - b if _isnum(a) and _isnum(b) else NAN


def features(reports: list[dict], issue: datetime, target_date, target_hour: int, airports: list[str],
             airport: str, season_start) -> list[float]:
    """Feature vector in the exact order of fog_model.json "features". season_start is 1 Nov of the winter."""
    rs = sorted((r for r in reports if r["valid"] < issue), key=lambda r: r["valid"])
    # one report per timestamp, the last one wins (as in training)
    dedup = {}
    for r in rs:
        dedup[r["valid"]] = r
    rs = [dedup[k] for k in sorted(dedup)]
    if not rs or (issue - rs[-1]["valid"]) > timedelta(hours=2):
        raise ValueError("no report in the two hours before issue time")
    last = rs[-1]

    def spread(r):
        return _sub(r.get("t"), r.get("td"))

    def back(minutes):
        """Latest report at or before issue - minutes, if within 60 min of that moment."""
        moment = issue - timedelta(minutes=minutes)
        cand = [r for r in rs if r["valid"] <= moment]
        if not cand or moment - cand[-1]["valid"] > timedelta(minutes=60):
            return None
        return cand[-1]

    def window(hours):
        lo = issue - timedelta(hours=hours)
        return [r for r in rs if r["valid"] >= lo]

    r3, r24 = back(180), back(24 * 60)
    w6, w24, w7d = window(6), window(24), window(24 * 7)
    prev_day = datetime(target_date.year, target_date.month, target_date.day) - timedelta(days=1)
    pm = [r for r in rs if prev_day <= r["valid"] < prev_day + timedelta(hours=12)]
    fog_times = [r["valid"] for r in rs if _isnum(r.get("vis")) and r["vis"] < 550]
    ws = last.get("wspd")
    lead = 24 - issue.hour + target_hour
    ph_lo = prev_day + timedelta(hours=target_hour)
    pv = [r["vis"] for r in rs if ph_lo <= r["valid"] < ph_lo + timedelta(hours=1) and _isnum(r.get("vis"))]
    prev_vis = [r.get("vis") for r in pm]
    f = {
        "target_hour": float(target_hour),
        "lead_hours": float(lead),
        "day_of_season": float((target_date - season_start).days),
        "vis_now_log": _vlog(last.get("vis")),
        "t_now": last.get("t") if _isnum(last.get("t")) else NAN,
        "spread_now": spread(last),
        "wspd_now": ws if _isnum(ws) else NAN,
        "calm_now": float(ws < 3) if _isnum(ws) else NAN,
        "p_now": last.get("p") if _isnum(last.get("p")) else NAN,
        "br_now": float(last.get("br", 0)),
        "hz_now": float(last.get("hz", 0)),
        "p_trend_3h": _sub(last.get("p"), r3.get("p")) if r3 else NAN,
        "p_trend_24h": _sub(last.get("p"), r24.get("p")) if r24 else NAN,
        "t_trend_3h": _sub(last.get("t"), r3.get("t")) if r3 else NAN,
        "spread_trend_3h": _sub(spread(last), spread(r3)) if r3 else NAN,
        "spread_min_6h": _nanmin([spread(r) for r in w6]),
        "wspd_mean_6h": _nanmean([r.get("wspd") for r in w6]),
        "br_frac_6h": sum(r.get("br", 0) for r in w6) / len(w6),
        "hz_frac_6h": sum(r.get("hz", 0) for r in w6) / len(w6),
        "rain_24h": float(max(r.get("rain", 0) for r in w24)),
        "t_max_24h": _nanmax([r.get("t") for r in w24]),
        "td_mean_24h": _nanmean([r.get("td") for r in w24]),
        "prev_fog_hours": float(len({int((r["valid"] - prev_day).total_seconds() // 3600) for r in pm
                                     if _isnum(r.get("vis")) and r["vis"] < 550})) if pm else NAN,
        "prev_min_vis_log": _vlog(_nanmin(prev_vis)) if any(_isnum(v) for v in prev_vis) else NAN,
        "prev_same_hour_fog": float(any(v < 550 for v in pv)) if pv else NAN,
        "prev_same_hour_fog200": float(any(v < 200 for v in pv)) if pv else NAN,
        "hours_since_fog": min((issue - fog_times[-1]).total_seconds() / 3600, 168.0) if fog_times else 168.0,
        "fog_frac_7d": (sum(1 for r in w7d if _isnum(r.get("vis")) and r["vis"] < 550) / len(w7d)) if w7d else NAN,
    }
    return f, [1.0 if a == airport else 0.0 for a in airports]


def vector(model: dict, feats: dict, onehot: list[float]) -> list[float]:
    return [feats[name] for name in model["baseFeatures"]] + onehot


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _isotonic(points: dict, p: float) -> float:
    xs, ys = points["x"], points["y"]
    if p <= xs[0]:
        return ys[0]
    if p >= xs[-1]:
        return ys[-1]
    lo, hi = 0, len(xs) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if xs[mid] <= p:
            lo = mid
        else:
            hi = mid
    if xs[hi] == xs[lo]:
        return ys[hi]
    return ys[lo] + (ys[hi] - ys[lo]) * (p - xs[lo]) / (xs[hi] - xs[lo])


def _tree_value(nodes: list, x: list[float]) -> float:
    i = 0
    while True:
        n = nodes[i]
        if n["leaf"]:
            return n["value"]
        v = x[n["feature"]]
        if v != v:
            i = n["left"] if n["missingLeft"] else n["right"]
        else:
            i = n["left"] if v <= n["threshold"] else n["right"]


def predict_raw(m: dict, x: list[float]) -> float:
    """Uncalibrated probability for one model block ("lr" or "gbt" kind)."""
    if m["kind"] == "gbt":
        z = m["baseline"] + sum(_tree_value(t, x) for t in m["trees"])
        return _sigmoid(z)
    # logistic regression: impute medians, add missing indicators, standardise
    xi = [m["medians"][i] if x[i] != x[i] else x[i] for i in range(len(x))]
    xi += [1.0 if x[i] != x[i] else 0.0 for i in m["missingIndicatorColumns"]]
    z = m["intercept"] + sum(c * (v - mu) / sd for c, v, mu, sd in zip(m["coef"], xi, m["mean"], m["scale"]))
    return _sigmoid(z)


def predict(m: dict, x: list[float]) -> float:
    return _isotonic(m["calibration"], predict_raw(m, x))
