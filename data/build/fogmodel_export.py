"""Export the shipped fog model to out/fog_model.json, only for configurations whose ship gate passed.

For each shipped (issue hour, label): the CV-chosen model (trees or logistic), its isotonic calibration, and
the held-out metrics. Test vectors go end to end: raw report texts + issue time + airport -> feature vector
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

VERSION = "fog-model-1.0"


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


def main() -> None:
    results = json.loads((RAW / "fogmodel" / "results.json").read_text())
    passed = [k for k, r in results.items() if r["models"][r["chosenKind"]]["gate"]["passed"]]
    if not passed:
        print("no configuration passed the ship gate; nothing exported (see FOG_MODEL_RESULT.md)")
        return
    import __main__

    import fogmodel_train

    __main__.Design = fogmodel_train.Design  # fitted.pkl was written by fogmodel_train run as __main__
    keep = pickle.loads((RAW / "fogmodel" / "fitted.pkl").read_bytes())
    models, metrics, vectors = {}, {}, []
    airports = None
    for key, res in results.items():
        kind = res["chosenKind"]
        g = res["models"][kind]["gate"]
        if not g["passed"]:
            continue
        k = keep[key]
        m, iso, _cfg = k["fitted"][kind]
        design, airports, test = k["design"], k["airports"], k["test"]
        block = export_gbt(m, iso) if kind == "gbt" else export_lr(m, iso, design)
        models[key] = block
        metrics[key] = {"kind": kind, "gate": g, "test": res["models"][kind]["test"], "cvPerWinter": res["cvPerWinter"],
                        "cv": res["cv"], "baselinesOverall": res["baselinesOverall"]}
        # end-to-end vectors: a fog morning and a clear one per airport where possible, from the test winter
        rng = np.random.default_rng(7)
        ih = int(key.split(":")[0])
        picks = []
        for a in airports:
            t = test[test["airport"] == a]
            for lab in (1, 0):
                s = t[t[key.split(":")[1]] == lab]
                if len(s):
                    picks.append(s.iloc[int(rng.integers(len(s)))])
        for row in picks[:12]:
            d = date.fromisoformat(row["date"])
            issue = datetime(d.year, d.month, d.day) - timedelta(days=1) + timedelta(hours=ih)
            raws = raw_reports(row["airport"], issue)
            reps = [ref.parse_report(txt, datetime.strptime(v, "%Y-%m-%d %H:%M")) for v, txt in raws]
            f, oh = ref.features(reps, issue, d, int(row["target_hour"]), airports, row["airport"],
                                 date(int(row["winter"]), 11, 1))
            x = ref.vector({"baseFeatures": FEATURES}, f, oh)
            raw_p = ref.predict_raw(block, x)
            cal_p = ref.predict(block, x)
            # cross-check against the trained model in scikit-learn
            X = np.array([[np.nan if v != v else v for v in x]])
            sk_raw = m.predict_proba(design.lr(X) if kind == "lr" else X)[0, 1]
            assert abs(sk_raw - raw_p) < 1e-6, (key, sk_raw, raw_p)
            assert abs(float(iso.predict([sk_raw])[0]) - cal_p) < 1e-6
            vectors.append({"model": key, "airport": row["airport"], "issue": issue.isoformat() + "+05:30",
                            "targetDate": row["date"], "targetHour": int(row["target_hour"]),
                            "seasonStart": f"{int(row['winter'])}-11-01",
                            "reports": [{"valid": v + "+05:30", "raw": txt} for v, txt in raws],
                            "x": [_f(v) for v in x], "expectedRaw": round(raw_p, 9), "expected": round(cal_p, 9),
                            "observed": int(row[key.split(":")[1]])})
    if not models:
        print("gate failed for every configuration: nothing shipped")
        return
    out = {
        "version": VERSION,
        "predicts": ("Probability that at least one airport report in the given IST hour (00-11) of the next morning "
                     "has prevailing visibility below 550 m (label y550) or 200 m (label y200)."),
        "notFor": ["flight or train delays", "runway visual range", "anything beyond the next morning (00-11 IST)"],
        "baseFeatures": FEATURES,
        "features": FEATURES + [f"airport={a}" for a in airports],
        "airports": airports,
        "issueHours": sorted({int(k.split(":")[0]) for k in models}),
        "models": models,
        "trainingWinters": [f"{y}-{str(y + 1)[2:]}" for y in TRAIN_WINTERS],
        "testWinter": f"{TEST_WINTER}-{str(TEST_WINTER + 1)[2:]}",
        "historyRequiredHours": 168,
        "gate": {"rule": GATE, "passed": True, "perModel": {k: v["gate"] for k, v in metrics.items()},
                 "allConfigurations": {k: {"chosenKind": r["chosenKind"],
                                           "passed": r["models"][r["chosenKind"]]["gate"]["passed"],
                                           "shipped": k in models}
                                       for k, r in results.items()}},
        "heldOutMetrics": metrics,
        "testVectors": vectors,
        "source": source_ref("iem"),
        "reference": "data/build/fog_model_reference.py (parse_report, features, vector, predict_raw, predict)",
    }
    print(write_json("fog_model.json", out), "models:", list(models), "vectors:", len(vectors))


if __name__ == "__main__":
    main()
