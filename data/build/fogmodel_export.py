"""Export the fog model (18:00 issue, below 550 m) to out/fog_model.json with a per-airport method flag.

The CV-chosen model (trees or logistic), its isotonic calibration, the held-out metrics, an 11-winter
hour-of-day climatology for every airport (the fallback), and which method each airport uses and why. Test vectors go end to end: raw report texts + issue time + airport -> feature vector
-> raw probability -> calibrated probability, computed with the dependency-free reference implementation,
and checked against scikit-learn to 1e-6 before writing.
"""

from __future__ import annotations

import csv
import json
import pickle
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fog_model_reference as ref  # noqa: E402
from common import RAW, write_json  # noqa: E402
from fetch_iem_long import path_for  # noqa: E402
from fogmodel_data import FEATURES  # noqa: E402
from fogmodel_train import GATE, TEST_WINTER, TRAIN_WINTERS  # noqa: E402
from sources import ref as source_ref  # noqa: E402

VERSION = "fog-model-1.1"


def _f(v) -> float | None:
    v = float(v)
    return None if v != v else v


def export_gbt(m, iso) -> dict:
    trees = []
    for it in m._predictors:
        nodes = it[0].nodes
        trees.append([{"leaf": bool(n["is_leaf"]), "value": float(n["value"]), "feature": int(n["feature_idx"]),
                       "threshold": float(n["num_threshold"]), "missingLeft": bool(n["missing_go_to_left"]),
                       "left": int(n["left"]), "right": int(n["right"])} for n in nodes])
    return {"kind": "gbt", "baseline": float(np.ravel(m._baseline_prediction)[0]), "trees": trees,
            "link": "sigmoid(baseline + sum of leaf values); split: x <= threshold goes left; NaN follows missingLeft",
            "calibration": {"method": "isotonic", "x": [float(v) for v in iso.X_thresholds_],
                            "y": [float(v) for v in iso.y_thresholds_]}}


def export_lr(m, iso, design) -> dict:
    return {"kind": "lr", "medians": [float(v) for v in design.med], "missingIndicatorColumns": design.miss_cols,
            "mean": [float(v) for v in design.mu], "scale": [float(v) for v in design.sd],
            "coef": [float(v) for v in m.coef_[0]], "intercept": float(m.intercept_[0]),
            "link": "impute medians, append missing indicators, (x - mean) / scale, sigmoid(intercept + coef . z)",
            "calibration": {"method": "isotonic", "x": [float(v) for v in iso.X_thresholds_],
                            "y": [float(v) for v in iso.y_thresholds_]}}


def raw_reports(icao: str, issue: datetime) -> list[tuple[str, str]]:
    """(valid IST, raw text) for the 168 h before issue, from the cached archive."""
    out = []
    lo = issue - timedelta(hours=168)
    for y1 in (issue.year - 1, issue.year):
        p = path_for(icao, y1)
        if not p.exists():
            continue
        with open(p, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                v = datetime.strptime(r["valid"], "%Y-%m-%d %H:%M")
                if lo <= v < issue:
                    out.append((r["valid"], r["metar"]))
    return out


SHIP = "18:y550"  # the configuration exported; chosen by the coordinator after the held-out result (see below)
AIRPORT_RULE = ("Per-airport check from the ship gate fixed before scoring, applied to every covered airport: "
                "on the held-out winter, Brier skill against hour-of-day climatology at least 0.05 with the 95% "
                "7-day block-bootstrap lower bound above 0, and Brier skill against seasonal climatology x "
                "persistence at least 0.")
SELECTION_NOTE = ("The ship gate was fixed before the held-out winter 2025-26 was scored, the winter was scored once, "
                  "and the configuration as a whole failed it (Jaipur). Shipping the model only at airports that pass "
                  "the per-airport check is a selection made after seeing held-out results, so the held-out numbers "
                  "for those airports are optimistic. The December 2026 forward test (out/track_record_fog.json) "
                  "is the cleaner check: its rules were committed before it was scored. Applying the per-airport check to "
                  "airports outside the six named main airports (which is how Gaya qualified) was also decided after "
                  "the held-out result. The model was not re-tuned or refitted on the held-out winter.")


def airport_status(res_model: dict, covered: list[str], all_icaos: list[str]) -> dict:
    """model in use, or climatology fallback and why, for every airport with an archive."""
    by = res_model["test"]["byAirport"]
    out = {}
    for a in all_icaos:
        if a not in covered:
            out[a] = {"method": "climatology", "reason": "not enough reports in the 2015-16 to 2025-26 archive "
                      "to train or test the model (coverage rule)"}
            continue
        b = by[a]
        ok = (b["bss_vs_climatology"] is not None and b["bss_vs_climatology"] >= 0.05
              and b["bss_vs_climatology_ci95"][0] > 0
              and b["bss_vs_seasonal_climatology_x_persistence"] >= 0)
        metrics = {"testRows": b["n"], "testFogRows": b["positives"], "baseRate": b["baseRate"],
                   "brier": b["brier"], "brierClimatology": b["brier_climatology"],
                   "bssVsClimatology": b["bss_vs_climatology"], "bssVsClimatologyCi95": b["bss_vs_climatology_ci95"],
                   "bssVsSeasonalClimatologyXPersistence": b["bss_vs_seasonal_climatology_x_persistence"]}
        if ok:
            out[a] = {"method": "model", "reason": "passed the per-airport check on the held-out winter 2025-26 "
                      "(selected after seeing that result: optimistic)", "heldOut": metrics}
        elif b["positives"] < 20:
            out[a] = {"method": "climatology", "reason": f"too little fog in the held-out winter to judge the model "
                      f"({b['positives']} fog hours)", "heldOut": metrics}
        else:
            out[a] = {"method": "climatology", "reason": "did not pass the per-airport check on the held-out "
                      "winter 2025-26", "heldOut": metrics}
    return out


def climatology_table() -> dict:
    """Hour-of-day fog frequency per airport over all 11 winters (1 Nov to 28 Feb), from labelled hours."""
    import pandas as pd

    d = pd.read_pickle(RAW / "fogmodel" / "dataset.pkl")
    d = d[d["issue_hour"] == 18]
    out = {}
    for a, g in d.groupby("airport"):
        rows = []
        for h in range(12):
            s = g[g["target_hour"] == h]
            rows.append({"hour": h, "n": int(len(s)), "p550": round(float(s["y550"].mean()), 5) if len(s) else None,
                         "p200": round(float(s["y200"].mean()), 5) if len(s) else None})
        out[a] = {"winters": sorted(f"{w}-{str(w + 1)[2:]}" for w in g["winter"].unique()), "byHour": rows}
    return out


def main() -> None:
    results = json.loads((RAW / "fogmodel" / "results.json").read_text())
    import __main__

    import fogmodel_train

    __main__.Design = fogmodel_train.Design  # fitted.pkl was written by fogmodel_train run as __main__
    keep = pickle.loads((RAW / "fogmodel" / "fitted.pkl").read_bytes())
    res = results[SHIP]
    kind = res["chosenKind"]
    k = keep[SHIP]
    m, iso, _cfg = k["fitted"][kind]
    design, airports, test = k["design"], k["airports"], k["test"]
    block = export_gbt(m, iso) if kind == "gbt" else export_lr(m, iso, design)
    clim = climatology_table()
    status = airport_status(res["models"][kind], airports, sorted(clim))
    model_airports = [a for a, s in status.items() if s["method"] == "model"]

    # end-to-end vectors from the held-out winter: a fog hour and a clear hour per model airport, then others
    rng = np.random.default_rng(7)
    ih, lab = int(SHIP.split(":")[0]), SHIP.split(":")[1]
    picks = []
    for a in model_airports + [a for a in airports if a not in model_airports][:3]:
        t = test[test["airport"] == a]
        for want in (1, 0):
            s = t[t[lab] == want]
            if len(s):
                picks.append(s.iloc[int(rng.integers(len(s)))])
    vectors = []
    for row in picks:
        d = date.fromisoformat(row["date"])
        issue = datetime(d.year, d.month, d.day) - timedelta(days=1) + timedelta(hours=ih)
        raws = raw_reports(row["airport"], issue)
        reps = [ref.parse_report(txt, datetime.strptime(v, "%Y-%m-%d %H:%M")) for v, txt in raws]
        f, oh = ref.features(reps, issue, d, int(row["target_hour"]), airports, row["airport"],
                             date(int(row["winter"]), 11, 1))
        x = ref.vector({"baseFeatures": FEATURES}, f, oh)
        raw_p = ref.predict_raw(block, x)
        cal_p = ref.predict(block, x)
        X = np.array([[np.nan if v != v else v for v in x]])
        sk_raw = m.predict_proba(design.lr(X) if kind == "lr" else X)[0, 1]
        assert abs(sk_raw - raw_p) < 1e-6, (sk_raw, raw_p)
        assert abs(float(iso.predict([sk_raw])[0]) - cal_p) < 1e-6
        vectors.append({"model": SHIP, "airport": row["airport"], "issue": issue.isoformat() + "+05:30",
                        "targetDate": row["date"], "targetHour": int(row["target_hour"]),
                        "seasonStart": f"{int(row['winter'])}-11-01",
                        "reports": [{"valid": v + "+05:30", "raw": txt} for v, txt in raws],
                        "x": [_f(v) for v in x], "expectedRaw": round(raw_p, 9), "expected": round(cal_p, 9),
                        "observed": int(row[lab])})
    out = {
        "version": VERSION,
        "predicts": ("Probability that at least one airport report in the given IST hour (00-11) of the next morning "
                     "has prevailing visibility below 550 m, forecast issued at 18:00 IST the evening before."),
        "notFor": ["flight or train delays", "runway visual range", "visibility below 200 m",
                   "anything beyond the next morning (00-11 IST)", "airports whose method is climatology"],
        "baseFeatures": FEATURES,
        "features": FEATURES + [f"airport={a}" for a in airports],
        "airports": airports,
        "issueHours": [ih],
        "models": {SHIP: block},
        "airportStatus": status,
        "modelAirports": model_airports,
        "climatology": {"what": "share of labelled hours with a report below 550 m (p550) or 200 m (p200), by IST "
                                "hour, mornings of 2 Nov to 28 Feb of every listed winter whose 18:00 issue the "
                                "evening before had a report within 2 h (the model's labelled rows); n = labelled "
                                "hours",
                        "byAirport": clim},
        "trainingWinters": [f"{y}-{str(y + 1)[2:]}" for y in TRAIN_WINTERS],
        "testWinter": f"{TEST_WINTER}-{str(TEST_WINTER + 1)[2:]}",
        "historyRequiredHours": 168,
        "gate": {"rule": GATE, "configurationPassed": res["models"][kind]["gate"]["passed"],
                 "configurationChecks": res["models"][kind]["gate"]["checks"], "airportRule": AIRPORT_RULE,
                 "selectionNote": SELECTION_NOTE,
                 "allConfigurations": {kk: {"chosenKind": r["chosenKind"],
                                            "passed": r["models"][r["chosenKind"]]["gate"]["passed"],
                                            "shipped": kk == SHIP} for kk, r in results.items()}},
        "heldOutMetrics": {SHIP: {"kind": kind, "test": res["models"][kind]["test"], "cvPerWinter": res["cvPerWinter"],
                                  "cv": res["cv"], "baselinesOverall": res["baselinesOverall"]}},
        "testVectors": vectors,
        "source": source_ref("iem"),
        "reference": "data/build/fog_model_reference.py (parse_report, features, vector, predict_raw, predict)",
    }
    print(write_json("fog_model.json", out), "model airports:", model_airports, "vectors:", len(vectors))


if __name__ == "__main__":
    main()
