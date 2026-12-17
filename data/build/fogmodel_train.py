"""Train, select and back-test the fog probability model.

Protocol (fixed before the held-out winter is scored; see GATE below):
- Training winters 2015-16 .. 2024-25. Held-out test winter 2025-26, scored once at the end.
- Model selection: grouped cross-validation over training winters (5 folds of 2 winters each); the metric is
  Brier score. Calibration (isotonic) is fitted on the out-of-fold predictions of the training winters only.
- Baselines, all estimated from training winters only and scored on identical test rows:
  climatology P(y | airport, target hour); persistence (the same hour the previous morning, as 0/1);
  climatology x persistence P(y | airport, target hour, previous-morning same-hour fog).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RAW  # noqa: E402
from fogmodel_data import FEATURES  # noqa: E402

TRAIN_WINTERS = list(range(2015, 2025))
TEST_WINTER = 2025
FOLDS = [[2015, 2016], [2017, 2018], [2019, 2020], [2021, 2022], [2023, 2024]]
MAIN = ["VIDP", "VILK", "VIAR", "VIJP", "VEBN", "VEPT"]
SEED = 20261218

# Ship gate, written before the test winter was scored.
GATE = {
    "overall_bss_vs_climatology_min": 0.10,
    "main_airport_bss_vs_climatology_min": 0.05,
    "main_airport_bss_ci_low_min": 0.0,  # 95% bootstrap over test dates
    "reliability_max_abs_gap": 0.10,  # in any of the ten bins holding at least 50 test rows
    # added after an independent review, before any test scoring: a persistence lookup table would pass the
    # climatology-only gate, so the model must also beat seasonal climatology x persistence
    "overall_bss_vs_seasonal_cxp_min": 0.05,  # and its 7-day block-bootstrap 95% lower bound above 0
    # each main airport must also not lose to seasonal climatology x persistence (point estimate >= 0)
}

LR_GRID = [0.01, 0.1, 1.0]
GBT_GRID = [
    {"learning_rate": 0.05, "max_iter": 200, "max_leaf_nodes": 15, "min_samples_leaf": 100},
    {"learning_rate": 0.05, "max_iter": 400, "max_leaf_nodes": 15, "min_samples_leaf": 200},
    {"learning_rate": 0.1, "max_iter": 150, "max_leaf_nodes": 31, "min_samples_leaf": 200},
]


# ---------------- data ----------------
def coverage_ok(df: pd.DataFrame) -> list[str]:
    """Airports with labels for at least 60% of possible (date, hour) slots in 8+ training winters and the test."""
    possible = 119 * 12
    keep = []
    for icao, g in df[df["issue_hour"] == 18].groupby("airport"):  # count one issue time, not all three
        per = g.groupby("winter").size() / possible
        good_train = int((per.reindex(TRAIN_WINTERS).fillna(0) >= 0.6).sum())
        if good_train >= 8 and per.get(TEST_WINTER, 0) >= 0.6:
            keep.append(icao)
    return sorted(keep)


class Design:
    """Numeric design matrix: FEATURES plus airport one-hot. LR also gets median imputation, missing
    indicators and standardisation; the tree model reads NaN natively."""

    def __init__(self, airports: list[str]):
        self.airports = airports

    def raw(self, df: pd.DataFrame) -> np.ndarray:
        X = df[FEATURES].to_numpy(float)
        oh = np.stack([(df["airport"] == a).to_numpy(float) for a in self.airports], axis=1)
        return np.hstack([X, oh])

    @property
    def names(self) -> list[str]:
        return FEATURES + [f"airport={a}" for a in self.airports]

    def fit_lr_prep(self, X: np.ndarray):
        self.med = np.nanmedian(X, axis=0)
        self.med = np.where(np.isfinite(self.med), self.med, 0.0)
        self.miss_cols = [i for i in range(X.shape[1]) if np.isnan(X[:, i]).any()]
        Z = self._impute(X)
        self.mu, self.sd = Z.mean(axis=0), Z.std(axis=0)
        self.sd = np.where(self.sd > 0, self.sd, 1.0)

    def _impute(self, X: np.ndarray) -> np.ndarray:
        miss = np.isnan(X[:, self.miss_cols]).astype(float)
        Xi = np.where(np.isnan(X), self.med, X)
        return np.hstack([Xi, miss])

    def lr(self, X: np.ndarray) -> np.ndarray:
        return (self._impute(X) - self.mu) / self.sd


def fit_lr(Xtr, ytr, C, design):
    design.fit_lr_prep(Xtr)
    m = LogisticRegression(C=C, max_iter=2000)
    m.fit(design.lr(Xtr), ytr)
    return m


def fit_gbt(Xtr, ytr, params):
    m = HistGradientBoostingClassifier(early_stopping=False, random_state=SEED, **params)
    m.fit(Xtr, ytr)
    return m


def logloss(p, y):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(p, y):
    return float(np.mean((np.asarray(p) - np.asarray(y)) ** 2))


# ---------------- baselines ----------------
def _cell_mean(train, keys, y, min_n=30):
    g = train.groupby(keys)[y].agg(["mean", "count"])
    return g["mean"].where(g["count"] >= min_n)


def baselines(train: pd.DataFrame, test: pd.DataFrame, y: str) -> dict[str, np.ndarray]:
    """All fitted on training rows only. Seasonal = 15-day bins of day_of_season. Cells with fewer than 30
    training rows fall back to the coarser baseline."""
    prev = "prev_same_hour_fog" if y == "y550" else "prev_same_hour_fog200"
    tr = train.assign(sbin=train["day_of_season"] // 15)
    te = test.assign(sbin=test["day_of_season"] // 15)
    clim = tr.groupby(["airport", "target_hour"])[y].mean()
    seas = _cell_mean(tr, ["airport", "target_hour", "sbin"], y)
    cp = _cell_mean(tr.dropna(subset=[prev]), ["airport", "target_hour", prev], y)
    scp = _cell_mean(tr.dropna(subset=[prev]), ["airport", "target_hour", "sbin", prev], y)
    overall = tr[y].mean()
    c, sc, cxp, scxp = [], [], [], []
    for a, h, sb, v in zip(te["airport"], te["target_hour"], te["sbin"], te[prev]):
        c0 = clim.get((a, h), overall)
        s0 = seas.get((a, h, sb), np.nan)
        s0 = c0 if s0 != s0 else s0
        c.append(c0)
        sc.append(s0)
        if v == v:
            x = cp.get((a, h, v), np.nan)
            cxp.append(c0 if x != x else x)
            x = scp.get((a, h, sb, v), np.nan)
            scxp.append(s0 if x != x else x)
        else:
            cxp.append(c0)
            scxp.append(s0)
    return {"climatology": np.array(c, float), "seasonal_climatology": np.array(sc, float),
            "persistence": np.nan_to_num(te[prev].to_numpy(float), nan=0.0),
            "climatology_x_persistence": np.array(cxp, float),
            "seasonal_climatology_x_persistence": np.array(scxp, float)}


# ---------------- metrics ----------------
def reliability(p, y, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    out = []
    for b in range(bins):
        m = idx == b
        out.append({"bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}", "n": int(m.sum()),
                    "meanPredicted": round(float(p[m].mean()), 4) if m.any() else None,
                    "observedFrequency": round(float(y[m].mean()), 4) if m.any() else None})
    return out


def boot_bss(p, ref, y, dates, n=1000, seed=SEED, block=7):
    """95% interval for Brier skill of p against ref. Moving-block bootstrap over test dates: blocks of 7
    consecutive dates (fog days come in runs), all airports and hours of a date kept together."""
    rng = np.random.default_rng(seed)
    ud, inv = np.unique(dates, return_inverse=True)  # ISO dates sort chronologically
    se_p = np.bincount(inv, (p - y) ** 2, len(ud))
    se_r = np.bincount(inv, (ref - y) ** 2, len(ud))
    nd = len(ud)
    nb = int(np.ceil(nd / block))
    vals = []
    for _ in range(n):
        starts = rng.integers(0, nd, nb)
        s = ((starts[:, None] + np.arange(block)[None, :]) % nd).ravel()[:nd]
        vals.append(1 - se_p[s].sum() / se_r[s].sum())
    return [round(float(np.percentile(vals, 2.5)), 4), round(float(np.percentile(vals, 97.5)), 4)]


def metric_block(p, base, y, dates):
    blk = {"n": int(len(y)), "positives": int(y.sum()), "baseRate": round(float(y.mean()), 4),
           "brier": round(brier(p, y), 5), "logLoss": round(logloss(p, y), 5),
           "auprc": round(float(average_precision_score(y, p)), 4) if y.sum() else None}
    for name, b in base.items():
        bb = brier(b, y)
        blk[f"brier_{name}"] = round(bb, 5)
        if name != "persistence":  # 0/1 forecasts have unbounded log loss
            blk[f"logLoss_{name}"] = round(logloss(b, y), 5)
        blk[f"bss_vs_{name}"] = round(1 - brier(p, y) / bb, 4) if bb > 0 else None
        if y.sum():
            blk[f"auprc_{name}"] = round(float(average_precision_score(y, b)), 4)
    blk["bss_vs_climatology_ci95"] = boot_bss(p, base["climatology"], y, dates)
    blk["bss_vs_seasonal_climatology_x_persistence_ci95"] = boot_bss(
        p, base["seasonal_climatology_x_persistence"], y, dates)
    return blk


# ---------------- protocol ----------------
def oof(train, design, kind, cfg, y):
    preds = np.full(len(train), np.nan)
    for fold in FOLDS:
        va = train["winter"].isin(fold).to_numpy()
        Xtr, Xva = design.raw(train[~va]), design.raw(train[va])
        if kind == "lr":
            m = fit_lr(Xtr, train.loc[~va, y].to_numpy(), cfg, design)
            preds[va] = m.predict_proba(design.lr(Xva))[:, 1]
        else:
            m = fit_gbt(Xtr, train.loc[~va, y].to_numpy(), cfg)
            preds[va] = m.predict_proba(Xva)[:, 1]
    return preds


def run(issue_hour: int, y: str, df: pd.DataFrame, airports: list[str]) -> dict:
    d = df[(df["issue_hour"] == issue_hour) & df["airport"].isin(airports)].reset_index(drop=True)
    train = d[d["winter"].isin(TRAIN_WINTERS)].reset_index(drop=True)
    test = d[d["winter"] == TEST_WINTER].reset_index(drop=True)
    design = Design(airports)
    ytr = train[y].to_numpy()

    # selection by grouped CV on training winters only
    cv = {}
    for C in LR_GRID:
        cv[("lr", C)] = brier(oof(train, design, "lr", C, y), ytr)
    for i, g in enumerate(GBT_GRID):
        cv[("gbt", i)] = brier(oof(train, design, "gbt", g, y), ytr)
    best_lr = min(LR_GRID, key=lambda C: cv[("lr", C)])
    best_gbt = min(range(len(GBT_GRID)), key=lambda i: cv[("gbt", i)])

    results = {"issueHour": issue_hour, "label": y, "trainRows": len(train), "testRows": len(test),
               "cv": {f"{k[0]}:{k[1]}": round(v, 5) for k, v in cv.items()}, "models": {}}
    fitted = {}
    for kind, cfg in (("lr", best_lr), ("gbt", GBT_GRID[best_gbt])):
        o = oof(train, design, kind, cfg, y)
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0).fit(o, ytr)
        cv_cal = brier(iso.predict(o), ytr)  # optimistic (fitted on these), reported for reference only
        Xtr, Xte = design.raw(train), design.raw(test)
        if kind == "lr":
            m = fit_lr(Xtr, ytr, cfg, design)
            raw = m.predict_proba(design.lr(Xte))[:, 1]
        else:
            m = fit_gbt(Xtr, ytr, cfg)
            raw = m.predict_proba(Xte)[:, 1]
        fitted[kind] = (m, iso, cfg, raw, iso.predict(raw))
        results["models"][kind] = {"config": cfg, "cvBrierUncalibrated": round(brier(o, ytr), 5),
                                   "cvBrierCalibratedInSample": round(cv_cal, 5)}

    chosen = min(("lr", "gbt"), key=lambda k: results["models"][k]["cvBrierUncalibrated"])
    results["chosenKind"] = chosen
    results["models"]["lr" if chosen == "gbt" else "gbt"]["test"] = "not scored: not chosen by cross-validation"

    # per-winter spread on training winters: chosen model (out of fold) vs baselines fitted on the other folds
    o = oof(train, design, chosen, results["models"][chosen]["config"], y)
    spread = {}
    for fold in FOLDS:
        va = train["winter"].isin(fold).to_numpy()
        bb = baselines(train[~va], train[va], y)
        for w in fold:
            mk = (train.loc[va, "winter"] == w).to_numpy()
            yy, pp = ytr[va][mk], o[va][mk]
            spread[f"{w}-{str(w + 1)[2:]}"] = {
                "baseRate": round(float(yy.mean()), 4),
                "bss_vs_climatology": round(1 - brier(pp, yy) / brier(bb["climatology"][mk], yy), 4),
                "bss_vs_seasonal_climatology_x_persistence": round(
                    1 - brier(pp, yy) / brier(bb["seasonal_climatology_x_persistence"][mk], yy), 4)}
    results["cvPerWinter"] = spread

    # ---- the single look at the held-out winter, for the CV-chosen kind only ----
    yte = test[y].to_numpy()
    base = baselines(train, test, y)
    dates = test["date"].to_numpy()
    for kind, (_m, _iso, _cfg, raw, cal) in fitted.items():
        if kind != chosen:
            continue
        r = results["models"][kind]
        r["test"] = {"overall": metric_block(cal, base, yte, dates),
                     "overallUncalibrated": metric_block(raw, base, yte, dates),
                     "reliability": reliability(cal, yte),
                     "byAirport": {}}
        for a in airports:
            mk = (test["airport"] == a).to_numpy()
            if mk.sum():
                r["test"]["byAirport"][a] = metric_block(cal[mk], {k: v[mk] for k, v in base.items()},
                                                         yte[mk], dates[mk])
    results["baselinesOverall"] = {k: round(brier(v, yte), 5) for k, v in base.items()}
    return results, fitted, design, train, test


def gate(res_model: dict, airports_main: list[str]) -> dict:
    t = res_model["test"]
    o = t["overall"]
    checks = {
        "overall_bss_vs_climatology": o["bss_vs_climatology"] >= GATE["overall_bss_vs_climatology_min"],
        "overall_bss_vs_seasonal_cxp": o["bss_vs_seasonal_climatology_x_persistence"]
        >= GATE["overall_bss_vs_seasonal_cxp_min"],
        "overall_bss_vs_seasonal_cxp_ci_low": o["bss_vs_seasonal_climatology_x_persistence_ci95"][0] > 0,
    }
    for a in airports_main:
        b = t["byAirport"].get(a)
        checks[f"{a}_bss"] = bool(b and b["bss_vs_climatology"] >= GATE["main_airport_bss_vs_climatology_min"]
                                  and b["bss_vs_climatology_ci95"][0] > GATE["main_airport_bss_ci_low_min"]
                                  and b["bss_vs_seasonal_climatology_x_persistence"] >= 0)
    gaps = [abs(r["meanPredicted"] - r["observedFrequency"]) for r in t["reliability"] if r["n"] >= 50]
    checks["reliability"] = max(gaps) <= GATE["reliability_max_abs_gap"] if gaps else False
    return {"passed": all(checks.values()), "checks": checks, "maxReliabilityGap": round(max(gaps), 4)}


if __name__ == "__main__":
    df = pd.read_pickle(RAW / "fogmodel" / "dataset.pkl")
    airports = coverage_ok(df)
    print("airports with coverage:", airports)
    out = {}
    import pickle
    keep = {}
    for ih, y in [(18, "y550"), (18, "y200"), (12, "y550"), (21, "y550")]:
        res, fitted, design, train, test = run(ih, y, df, airports)
        keep[f"{ih}:{y}"] = {"fitted": {k: (v[0], v[1], v[2]) for k, v in fitted.items()}, "design": design,
                             "airports": airports, "test": test}
        ck = res["chosenKind"]
        res["models"][ck]["gate"] = gate(res["models"][ck], [a for a in MAIN if a in airports])
        out[f"{ih}:{y}"] = res
        o = {ck: res["models"][ck]["test"]["overall"]}
        print(ih, y, "train", res["trainRows"], "test", res["testRows"], "baselines", res["baselinesOverall"])
        for k in (ck,):
            print(f"   {k}: brier {o[k]['brier']} bss_clim {o[k]['bss_vs_climatology']} {o[k]['bss_vs_climatology_ci95']}"
                  f" bss_cxp {o[k]['bss_vs_climatology_x_persistence']} bss_scxp {o[k]['bss_vs_seasonal_climatology_x_persistence']} {o[k]['bss_vs_seasonal_climatology_x_persistence_ci95']} auprc {o[k]['auprc']} gate {res['models'][k]['gate']['passed']}")
        print("   chosen by CV:", res["chosenKind"])
    (RAW / "fogmodel" / "results.json").write_text(json.dumps(out, indent=1, default=str))
    with open(RAW / "fogmodel" / "fitted.pkl", "wb") as fh:
        pickle.dump(keep, fh)
    print("wrote", RAW / "fogmodel" / "results.json")
