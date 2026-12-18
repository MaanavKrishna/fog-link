"""Forward test of the shipped fog model on December 2026 mornings it has never seen.

Rules, fixed and committed before any December 2026 morning was scored:
- Airports: every airport the shipped model knows (fog_model.json "airports"). The product uses the model only at
  "modelAirports"; elsewhere it uses the 11-winter climatology. Both are scored everywhere, and each airport says
  which method the product uses.
- Mornings: target dates 1 to 18 Dec 2026, IST hours 00 to 11. Forecast issued 18:00 IST the evening before, from
  the 168 h of reports before issue (raw/iem_recent/, never used in training or selection).
- The forecast is computed exactly as the backend will: the dependency-free reference implementation
  (fog_model_reference.py) reading out/fog_model.json. If it refuses (no report in the 2 h before issue; the
  committed text also said "or too little history", but the reference has no such check: correction of wording
  only, 19 Dec), the morning is recorded as "no forecast" with the reason and is not scored.
- Label per hour: 1 if any report in [h:00, h+1:00) IST shows prevailing visibility below 550 m, 0 if reports
  exist and none does, unscored if the hour has no report with a visibility. Same rule as training.
- Baselines: climatology = fog_model.json "climatology" p550 for the airport and hour (11 winters);
  persistence = fog in the same hour on the issue day (1/0, 0 if that hour had no report), as in training.
- Scores per airport: Brier score of model, climatology, persistence; Brier skill of the model against each;
  a 10-bin reliability table; number of fog mornings (mornings with at least one fog hour).
- Skill is reported only where the airport had at least 5 fog mornings and at least 5 clear mornings among
  the scored mornings. Otherwise the file says exactly that, with the counts, instead of a number. A 95%
  interval for skill comes from resampling whole mornings (2,000 resamples, fixed seed).
- Per-morning record for the track record page: what the 18:00 forecast said (hourly probabilities, the peak),
  what happened (fog hours, lowest visibility), and an outcome word using a display threshold of 0.5 on the
  peak hourly probability: "fog forecast, fog seen", "fog not forecast, fog seen (miss)",
  "fog forecast, not seen (false alarm)", "clear forecast, clear". The threshold is a display convention only;
  the scores above do not use it.
"""

from __future__ import annotations

import csv
import json
import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fog_model_reference as ref  # noqa: E402
from common import OUT, RAW, write_json  # noqa: E402
from fetch_iem_recent import path_for  # noqa: E402
from sources import ref as source_ref  # noqa: E402

FIRST, LAST = date(2026, 12, 1), date(2026, 12, 18)
SEASON_START = date(2026, 11, 1)
ISSUE_HOUR = 18
MIN_FOG_MORNINGS = 5
MIN_CLEAR_MORNINGS = 5
DISPLAY_THRESHOLD = 0.5
SEED = 20261219


def load_reports(icao: str) -> list[dict]:
    p = path_for(icao)
    if not p.exists():
        return []
    out = {}
    with open(p, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            v = datetime.strptime(r["valid"], "%Y-%m-%d %H:%M")
            rep = ref.parse_report(r["metar"], v)
            rep["raw"] = r["metar"]
            out[v] = rep  # one report per timestamp, the last one wins (as in training)
    return [out[k] for k in sorted(out)]


def hour_label(reports: list[dict], day: date, h: int) -> tuple[int | None, float | None]:
    lo = datetime(day.year, day.month, day.day) + timedelta(hours=h)
    hi = lo + timedelta(hours=1)
    vis = [r["vis"] for r in reports if lo <= r["valid"] < hi and r.get("vis") is not None]
    if not vis:
        return None, None
    return int(min(vis) < 550), float(min(vis))


def brier(p, y):
    return sum((a - b) ** 2 for a, b in zip(p, y)) / len(y)


def reliability(p, y, bins=10):
    out = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, v in enumerate(p) if (lo <= v < hi) or (b == bins - 1 and v == 1.0)]
        out.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(idx),
                    "meanPredicted": round(sum(p[i] for i in idx) / len(idx), 4) if idx else None,
                    "observedFrequency": round(sum(y[i] for i in idx) / len(idx), 4) if idx else None})
    return out


def skill_ci(rows_by_morning: list[list[tuple[float, float, float, int]]], which: int, n=2000):
    """95% interval of 1 - Brier(model)/Brier(baseline) resampling whole mornings."""
    rng = random.Random(SEED)
    vals = []
    for _ in range(n):
        pick = [rows_by_morning[rng.randrange(len(rows_by_morning))] for _ in rows_by_morning]
        flat = [r for m in pick for r in m]
        y = [r[3] for r in flat]
        bm, bb = brier([r[0] for r in flat], y), brier([r[which] for r in flat], y)
        if bb > 0:
            vals.append(1 - bm / bb)
    vals.sort()
    if len(vals) < n * 0.9:
        return None
    return [round(vals[int(0.025 * len(vals))], 4), round(vals[int(0.975 * len(vals)) - 1], 4)]


def outcome(peak: float, fog_seen: bool) -> str:
    fc = peak >= DISPLAY_THRESHOLD
    if fc and fog_seen:
        return "fog forecast, fog seen"
    if fog_seen:
        return "fog not forecast, fog seen (miss)"
    if fc:
        return "fog forecast, not seen (false alarm)"
    return "clear forecast, clear"


def main() -> None:
    m = json.loads((OUT / "fog_model.json").read_text())
    block = m["models"]["18:y550"]
    clim = m["climatology"]["byAirport"]
    airports_out, pooled = {}, {"model": [], "climatology": [], "persistence": [], "y": []}
    for a in m["airports"]:
        reps = load_reports(a)
        method = m["airportStatus"][a]["method"]
        mornings, scored = [], []
        d = FIRST
        while d <= LAST:
            issue = datetime(d.year, d.month, d.day) - timedelta(days=1) + timedelta(hours=ISSUE_HOUR)
            hist = [r for r in reps if issue - timedelta(hours=168) <= r["valid"] < issue]
            rec = {"date": d.isoformat(), "issuedAt": issue.isoformat() + "+05:30", "productMethod": method}
            hours, rows = [], []
            refusal = None
            for h in range(12):
                y, minvis = hour_label(reps, d, h)
                c = clim[a]["byHour"][h]["p550"]
                try:
                    f, oh = ref.features(hist, issue, d, h, m["airports"], a, SEASON_START)
                    p = ref.predict(block, ref.vector(m, f, oh))
                    pers = f.get("prev_same_hour_fog")
                    pers = 0.0 if pers is None or pers != pers else float(pers)
                except ValueError as e:
                    refusal, p, pers = str(e), None, None
                prod = p if method == "model" else c
                hours.append({"hour": h, "model": None if p is None else round(p, 4),
                              "climatology": None if c is None else round(c, 4),
                              "product": None if prod is None else round(prod, 4),
                              "observedFog": y, "lowestVisibilityM": minvis})
                if p is not None and y is not None and c is not None:
                    rows.append((p, c, pers, y))
            fog_hours = [x["hour"] for x in hours if x["observedFog"] == 1]
            labelled = [x for x in hours if x["observedFog"] is not None]
            vis = [x["lowestVisibilityM"] for x in hours if x["lowestVisibilityM"] is not None]
            rec["hours"] = hours
            rec["observed"] = {"labelledHours": len(labelled), "fogHours": fog_hours,
                               "fogMorning": bool(fog_hours) if labelled else None,
                               "lowestVisibilityM": min(vis) if vis else None}
            if refusal:
                rec["forecast"] = {"status": "no forecast", "reason": refusal}
                rec["outcome"] = "no forecast"
            elif not labelled:
                rec["forecast"] = {"status": "made"}
                rec["outcome"] = "not scored: no reports that morning"
            else:
                prod = [x["product"] for x in hours if x["product"] is not None]
                peak = max(prod) if prod else None
                peak_hour = next(x["hour"] for x in hours if x["product"] == peak) if prod else None
                rec["forecast"] = {"status": "made", "peakProbability": peak, "peakHour": peak_hour,
                                   "peakModel": max(x["model"] for x in hours),
                                   "peakClimatology": max(x["climatology"] for x in hours)}
                rec["outcome"] = outcome(peak, bool(fog_hours))
            mornings.append(rec)
            if rows:
                scored.append(rows)
            d += timedelta(days=1)

        flat = [r for mm in scored for r in mm]
        fog_m = sum(1 for mm in scored if any(r[3] for r in mm))
        clear_m = len(scored) - fog_m
        summary = {"productMethod": method, "productMethodReason": m["airportStatus"][a]["reason"],
                   "morningsScored": len(scored), "fogMornings": fog_m, "clearMornings": clear_m,
                   "hoursScored": len(flat), "fogHours": sum(r[3] for r in flat),
                   "mornings with no forecast": sum(1 for r in mornings if r["outcome"] == "no forecast"),
                   "outcomes": {k: sum(1 for r in mornings if r["outcome"] == k) for k in
                                ("fog forecast, fog seen", "fog not forecast, fog seen (miss)",
                                 "fog forecast, not seen (false alarm)", "clear forecast, clear",
                                 "no forecast", "not scored: no reports that morning")}}
        if flat:
            y = [r[3] for r in flat]
            bm, bc, bp = brier([r[0] for r in flat], y), brier([r[1] for r in flat], y), brier([r[2] for r in flat], y)
            summary["brier"] = {"model": round(bm, 5), "climatology": round(bc, 5), "persistence": round(bp, 5)}
            if fog_m >= MIN_FOG_MORNINGS and clear_m >= MIN_CLEAR_MORNINGS:
                summary["skill"] = {
                    "vsClimatology": round(1 - bm / bc, 4) if bc > 0 else None,
                    "vsClimatologyCi95": skill_ci(scored, 1),
                    "vsPersistence": round(1 - bm / bp, 4) if bp > 0 else None,
                    "vsPersistenceCi95": skill_ci(scored, 2)}
            else:
                summary["skill"] = (f"too few fog mornings to say anything: {fog_m} fog and {clear_m} clear "
                                    f"mornings scored (needs at least {MIN_FOG_MORNINGS} of each)")
            summary["reliability"] = reliability([r[0] for r in flat], y)
            for k, i in (("model", 0), ("climatology", 1), ("persistence", 2)):
                pooled[k] += [r[i] for r in flat]
            pooled["y"] += y
        else:
            summary["skill"] = "no scored mornings (no reports or no forecast)"
        airports_out[a] = {"summary": summary, "mornings": mornings}

    y = pooled["y"]
    bm, bc, bp = brier(pooled["model"], y), brier(pooled["climatology"], y), brier(pooled["persistence"], y)
    model_set = set(m["modelAirports"])
    out = {
        "version": "track-record-fog-1",
        "what": ("Fog forecasts issued at 18:00 IST for each next morning, 1 to 18 Dec 2026, compared with the airport "
                 "reports that followed. Data the model never saw. Fog = a report below 550 m in that hour."),
        "freshness": "history",
        "rules": __doc__.split("Rules, fixed and committed before any December 2026 morning was scored:\n")[1].split(
            '"""')[0].strip(),
        "model": m["version"],
        "period": {"from": FIRST.isoformat(), "to": LAST.isoformat(), "issueHour": ISSUE_HOUR},
        "overall": {"airports": len(airports_out), "hoursScored": len(y), "fogHours": sum(y),
                    "brier": {"model": round(bm, 5), "climatology": round(bc, 5), "persistence": round(bp, 5)},
                    "skillVsClimatology": round(1 - bm / bc, 4), "skillVsPersistence": round(1 - bm / bp, 4),
                    "reliability": reliability(pooled["model"], y),
                    "note": "pooled over all airports the model knows, including those where the product uses "
                            "climatology; per-airport numbers are in byAirport"},
        "modelAirports": sorted(model_set),
        "byAirport": airports_out,
        "source": source_ref("iem"),
    }
    print(write_json("track_record_fog.json", out))
    for a, v in airports_out.items():
        s = v["summary"]
        print(a, s["productMethod"], "mornings", s["morningsScored"], "fog", s["fogMornings"],
              "brier", s.get("brier"), "skill", s["skill"] if isinstance(s["skill"], str) else
              {k: s["skill"][k] for k in ("vsClimatology", "vsClimatologyCi95", "vsPersistence")})
    print("overall", out["overall"]["brier"], out["overall"]["skillVsClimatology"], out["overall"]["skillVsPersistence"])


if __name__ == "__main__":
    main()
