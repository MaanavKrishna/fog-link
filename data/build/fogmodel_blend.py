"""How much weight a live report deserves against climatology, by lead time. Training winters only.

Method (written down before computing):
- Data: archived airport reports, winters 2015-16 to 2024-25 (1 Nov to 28 Feb), at the 22 airports the fog model
  covers. The held-out winter 2025-26 and December 2026 are not used.
- Hourly label (same as the model): fog in hour [H, H+1) IST = 1 if any report in it shows visibility below 550 m,
  0 if reports exist and none does; hours without a report are dropped.
- Live persistence at an observation time T (every full hour): 1 if the latest report in [T-1 h, T) shows
  visibility below 550 m, else 0; skipped when that hour has no report.
- Base: hour-of-day climatology for the airport (share of fog hours at that IST hour), from the same training
  winters.
- Lead k = hours from T to the start of the target hour, k = 0..17. Only target hours 00 to 11 IST are used, the
  hours the product forecasts.
- Blend: p = (1 - w) * base + w * persistence. The weight w that minimises the Brier score over all
  (airport, T, k) pairs in a lead bucket has a closed form: w = sum((y - base) * (pers - base)) / sum((pers - base)^2),
  clipped to [0, 1]. Buckets: 0-3 h (k = 0, 1, 2), 3-9 h (k = 3..8), 9-18 h (k = 9..17).
- Reported per bucket and per lead hour: w, pairs, fog rate, and the Brier score of base, persistence and blend.
  Also per airport group (the airports where the model is in use, and all covered airports).
- Caveat: the base here is climatology. Where the product's base is the fog model (which already uses the
  latest report at 18:00 issue), the right weight on a newer live report is lower than this table says; that
  weight was not derived. Use this table as an upper bound there.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, write_json  # noqa: E402
from fogmodel_data import load_station  # noqa: E402
from fogmodel_train import TRAIN_WINTERS  # noqa: E402

BUCKETS = {"0-3 h": range(0, 3), "3-9 h": range(3, 9), "9-18 h": range(9, 18)}


def pairs_for(icao: str) -> pd.DataFrame:
    df = load_station(icao)
    df = df[df["winter"].isin(TRAIN_WINTERS) & df["vis"].notna()]
    hour = df["valid"].dt.floor("h")
    g = df.assign(hour=hour).groupby("hour")
    label = (g["vis"].min() < 550).astype(int)  # fog in [H, H+1)
    last = (g["vis"].last() < 550).astype(int)  # latest report in [H, H+1) -> persistence at T = H + 1
    pers = last.copy()
    pers.index = pers.index + pd.Timedelta(hours=1)
    rows = []
    for k in range(18):
        tgt = pers.index + pd.Timedelta(hours=k)
        y = label.reindex(tgt).to_numpy()
        ok = ~np.isnan(y)
        t = tgt[ok]
        keep = (t.hour <= 11) & ((t.month >= 11) | (t.month <= 2))
        rows.append(pd.DataFrame({"airport": icao, "k": k, "target_hour": t.hour[keep],
                                  "pers": pers.to_numpy()[ok][keep], "y": y[ok][keep].astype(int)}))
    return pd.concat(rows, ignore_index=True)


def fit(d: pd.DataFrame) -> dict:
    dd = d["pers"] - d["base"]
    den = float((dd ** 2).sum())
    w = float(((d["y"] - d["base"]) * dd).sum() / den) if den > 0 else 0.0
    w = min(1.0, max(0.0, w))
    blend = (1 - w) * d["base"] + w * d["pers"]
    b = lambda p: round(float(((p - d["y"]) ** 2).mean()), 5)  # noqa: E731
    return {"weightPersistence": round(w, 3), "pairs": int(len(d)), "fogRate": round(float(d["y"].mean()), 4),
            "brierClimatology": b(d["base"]), "brierPersistence": b(d["pers"]), "brierBlend": b(blend)}


def main() -> None:
    m = json.loads((OUT / "fog_model.json").read_text())
    allp = pd.concat([pairs_for(a) for a in m["airports"]], ignore_index=True)
    # climatology from the same training winters: share of fog hours by airport and IST hour (k = 0 rows cover
    # every labelled target hour exactly once)
    base = allp[allp["k"] == 0].groupby(["airport", "target_hour"])["y"].mean().rename("base")
    allp = allp.join(base, on=["airport", "target_hour"])
    groups = {"modelAirports": m["modelAirports"], "allCoveredAirports": m["airports"]}
    out = {"what": "Weight on the live report (persistence) against hour-of-day climatology when blending a fog "
                   "probability, by lead time. Derived from training winters 2015-16 to 2024-25 only.",
           "method": __doc__.split("Method (written down before computing):\n")[1].strip(),
           "trainingWinters": [f"{y}-{str(y + 1)[2:]}" for y in TRAIN_WINTERS],
           "formula": "p = (1 - w) * base + w * live, live = 1 if the latest report (within the last hour) is below "
                      "550 m else 0",
           "groups": {}}
    for gname, aps in groups.items():
        d = allp[allp["airport"].isin(aps)]
        out["groups"][gname] = {"airports": aps,
                                "byBucket": {b: fit(d[d["k"].isin(list(ks))]) for b, ks in BUCKETS.items()},
                                "byLeadHour": [{"leadHours": k, **fit(d[d["k"] == k])} for k in range(18)]}
    print(write_json("fog_blend_weights.json", out))
    for g, v in out["groups"].items():
        print(g)
        for b, r in v["byBucket"].items():
            print("  ", b, r)
        print("   by hour:", [r["weightPersistence"] for r in v["byLeadHour"]])


if __name__ == "__main__":
    main()
