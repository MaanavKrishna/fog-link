"""Fog model dataset: parse cached archive reports and build one row per (airport, issue, target hour).

Problem
- Target: for airport A, morning date D and IST hour h in 0..11, label550 = any report in [h:00, h+1:00)
  with prevailing visibility below 550 m; label200 likewise below 200 m. Hours with no report are dropped.
- Issue time: the evening before, ISSUE_HOUR (18, 12 or 21) IST on D-1.
- Leakage guard: features use only reports with valid time strictly before the issue time. The latest
  usable report for an 18:00 issue is therefore the 17:30 one. Nothing from D is read when building features.

Raw text parsing (no IEM derived columns are used): visibility, temperature, dew point, wind, pressure and
present-weather groups are read from the report text itself.
"""

from __future__ import annotations

import csv
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RAW  # noqa: E402
from fetch_iem_long import WINTERS, path_for  # noqa: E402

WIND = re.compile(r"\b(\d{3}|VRB)(\d{2,3})(?:G\d{2,3})?(KT|MPS)\b")
VIS = re.compile(r"\b(?:\d{3}|VRB)\d{2,3}(?:G\d{2,3})?(?:KT|MPS)(?: \d{3}V\d{3})? (\d{4}|CAVOK)\b")
TEMP = re.compile(r"\s(M?\d{2})/(M?\d{2})\s")
QNH = re.compile(r"\sQ(\d{4})\b")
ALT = re.compile(r"\sA(\d{4})\b")
FG = re.compile(r"(?<![A-Z])(?:MI|BC|PR|FZ|VC)?FG\b")
BR = re.compile(r"(?<![A-Z])BR\b")
HZ = re.compile(r"(?<![A-Z])HZ\b")
RAIN = re.compile(r"(?<![A-Z])[-+]?(?:SH|TS)?(?:RA|DZ)\b")


def _t(s: str) -> float:
    return -float(s[1:]) if s.startswith("M") else float(s)


def parse_report(metar: str) -> dict:
    body = metar.split(" RMK")[0].split(" NOSIG")[0].split(" TEMPO")[0].split(" BECMG")[0]
    out = {"vis": np.nan, "t": np.nan, "td": np.nan, "wspd": np.nan, "wdir": np.nan, "p": np.nan,
           "fg": 0, "br": 0, "hz": 0, "rain": 0}
    m = VIS.search(body)
    if m:
        out["vis"] = 9999.0 if m.group(1) == "CAVOK" else float(m.group(1))
    m = WIND.search(body)
    if m:
        spd = float(m.group(2)) * (1.94384 if m.group(3) == "MPS" else 1.0)
        out["wspd"] = spd
        out["wdir"] = np.nan if m.group(1) == "VRB" else float(m.group(1))
    m = TEMP.search(" " + body + " ")
    if m:
        out["t"], out["td"] = _t(m.group(1)), _t(m.group(2))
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


def load_station(icao: str) -> pd.DataFrame:
    rows = []
    for y1 in WINTERS:
        p = path_for(icao, y1)
        if not p.exists():
            continue
        with open(p, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                d = parse_report(r["metar"])
                d["valid"] = datetime.strptime(r["valid"], "%Y-%m-%d %H:%M")
                d["winter"] = y1
                rows.append(d)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return df.sort_values("valid").drop_duplicates("valid", keep="last").reset_index(drop=True)


ISSUE_HOURS = (18, 12, 21)
FEATURES = [
    # target and calendar
    "target_hour", "lead_hours", "day_of_season",
    # latest report before issue
    "vis_now_log", "t_now", "spread_now", "wspd_now", "calm_now", "p_now", "br_now", "hz_now",
    # trends over the preceding hours (latest minus earlier)
    "p_trend_3h", "p_trend_24h", "t_trend_3h", "spread_trend_3h",
    # last 24 h summaries
    "spread_min_6h", "wspd_mean_6h", "br_frac_6h", "hz_frac_6h", "rain_24h", "t_max_24h", "td_mean_24h",
    # previous morning (D-1, 00:00-11:59) and fog history
    "prev_fog_hours", "prev_min_vis_log", "prev_same_hour_fog", "prev_same_hour_fog200",
    "hours_since_fog", "fog_frac_7d",
]


def _vlog(v: float) -> float:
    return float(np.log10(max(v, 25.0))) if v == v else np.nan


def build_rows(icao: str, df: pd.DataFrame, issue_hour: int) -> list[dict]:
    t_ns = df["valid"].values.astype("datetime64[m]").astype(np.int64)  # minutes
    vis = df["vis"].to_numpy(float)
    tt = df["t"].to_numpy(float)
    td = df["td"].to_numpy(float)
    ws = df["wspd"].to_numpy(float)
    pp = df["p"].to_numpy(float)
    br = df["br"].to_numpy(float)
    hz = df["hz"].to_numpy(float)
    rain = df["rain"].to_numpy(float)
    spread = tt - td
    fogmask = vis < 550

    def minute(dt: datetime) -> int:
        return int(np.datetime64(dt, "m").astype(np.int64))

    def idx_before(m: int) -> int:  # number of reports strictly before minute m
        return int(np.searchsorted(t_ns, m, side="left"))

    fog_minutes = t_ns[fogmask]
    rows = []
    for y1 in WINTERS:
        start, end = date(y1, 11, 1), date(y1 + 1, 2, 28)
        if (date(y1 + 1, 3, 1) - timedelta(days=1)).day == 29:
            end = date(y1 + 1, 2, 29)
        d = start + timedelta(days=1)  # the first target day needs an issue on 1 Nov
        while d <= end:
            issue = datetime(d.year, d.month, d.day) - timedelta(days=1) + timedelta(hours=issue_hour)
            im = minute(issue)
            k = idx_before(im)  # reports [0, k) are usable
            if k == 0 or im - t_ns[k - 1] > 120:  # no report in the 2 h before issue: skip this issue
                d += timedelta(days=1)
                continue
            last = k - 1

            def at_or_before(mins_back: int) -> int | None:
                j = idx_before(im - mins_back + 1) - 1
                if j < 0 or (im - mins_back) - t_ns[j] > 60:
                    return None
                return j

            j3, j24 = at_or_before(180), at_or_before(24 * 60)
            w6 = slice(idx_before(im - 6 * 60), k)
            w24 = slice(idx_before(im - 24 * 60), k)
            w7d = slice(idx_before(im - 7 * 24 * 60), k)
            prev_day = datetime(d.year, d.month, d.day) - timedelta(days=1)
            pm = slice(idx_before(minute(prev_day)), idx_before(minute(prev_day + timedelta(hours=12))))
            prev_vis = vis[pm]
            prev_t = t_ns[pm]
            past_fog = fog_minutes[fog_minutes < im]
            base = {
                "airport": icao, "winter": y1, "date": d.isoformat(), "issue_hour": issue_hour,
                "day_of_season": (d - start).days,
                "vis_now_log": _vlog(vis[last]), "t_now": tt[last], "spread_now": spread[last],
                "wspd_now": ws[last], "calm_now": float(ws[last] < 3) if ws[last] == ws[last] else np.nan,
                "p_now": pp[last], "br_now": br[last], "hz_now": hz[last],
                "p_trend_3h": pp[last] - pp[j3] if j3 is not None else np.nan,
                "p_trend_24h": pp[last] - pp[j24] if j24 is not None else np.nan,
                "t_trend_3h": tt[last] - tt[j3] if j3 is not None else np.nan,
                "spread_trend_3h": spread[last] - spread[j3] if j3 is not None else np.nan,
                "spread_min_6h": np.nanmin(spread[w6]) if np.isfinite(spread[w6]).any() else np.nan,
                "wspd_mean_6h": np.nanmean(ws[w6]) if np.isfinite(ws[w6]).any() else np.nan,
                "br_frac_6h": float(np.mean(br[w6])), "hz_frac_6h": float(np.mean(hz[w6])),
                "rain_24h": float(np.max(rain[w24])),
                "t_max_24h": np.nanmax(tt[w24]) if np.isfinite(tt[w24]).any() else np.nan,
                "td_mean_24h": np.nanmean(td[w24]) if np.isfinite(td[w24]).any() else np.nan,
                "prev_fog_hours": float(len({int((m - minute(prev_day)) // 60) for m, v in zip(prev_t, prev_vis)
                                             if v < 550})) if len(prev_vis) else np.nan,
                "prev_min_vis_log": _vlog(np.nanmin(prev_vis)) if np.isfinite(prev_vis).any() else np.nan,
                "hours_since_fog": min((im - past_fog[-1]) / 60.0, 168.0) if len(past_fog) else 168.0,
                "fog_frac_7d": float(np.mean(fogmask[w7d])) if k - w7d.start > 0 else np.nan,
            }
            day0 = minute(datetime(d.year, d.month, d.day))
            for h in range(12):
                a, b = idx_before(day0 + 60 * h), idx_before(day0 + 60 * (h + 1))
                hv = vis[a:b]
                hv = hv[np.isfinite(hv)]
                if len(hv) == 0:
                    continue  # no report in this hour: no label
                ph = idx_before(day0 - 24 * 60 + 60 * h), idx_before(day0 - 24 * 60 + 60 * (h + 1))
                pv = vis[ph[0]:ph[1]]
                pv = pv[np.isfinite(pv)]
                rows.append({**base, "target_hour": h, "lead_hours": 24 - issue_hour + h,
                             "prev_same_hour_fog": float((pv < 550).any()) if len(pv) else np.nan,
                             "prev_same_hour_fog200": float((pv < 200).any()) if len(pv) else np.nan,
                             "y550": int((hv < 550).any()), "y200": int((hv < 200).any())})
            d += timedelta(days=1)
    return rows


def build(stations: list[str], issue_hours=ISSUE_HOURS) -> pd.DataFrame:
    out = []
    for icao in stations:
        df = load_station(icao)
        if df.empty:
            continue
        for ih in issue_hours:
            out += build_rows(icao, df, ih)
        print(f"{icao}: {len(df)} reports, rows so far {len(out)}", flush=True)
    return pd.DataFrame(out)


if __name__ == "__main__":
    sts = sys.argv[1:]
    data = build(sts)
    dest = RAW / "fogmodel" / "dataset.pkl"
    dest.parent.mkdir(exist_ok=True)
    data.to_pickle(dest)
    print(dest, data.shape)
