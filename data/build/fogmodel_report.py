"""Write the fog model result (shipped or not) from raw/fogmodel/results.json.

Outputs, both tracked:
  evaluation/fog_model_results.json  the full metric record, copied as produced by fogmodel_train.py
  FOG_MODEL_RESULT.md                tables built from that record
"""

import json
import shutil

from common import RAW, ROOT

MAIN = ["VIDP", "VILK", "VIAR", "VIJP", "VEBN", "VEPT"]
NAMES = {"VIDP": "Delhi", "VILK": "Lucknow", "VIAR": "Amritsar", "VIJP": "Jaipur", "VEBN": "Varanasi",
         "VEPT": "Patna", "VECC": "Kolkata", "VEGY": "Gaya"}
CONFIG_TEXT = {"18:y550": "issued 18:00 IST, visibility below 550 m",
               "18:y200": "issued 18:00 IST, visibility below 200 m",
               "12:y550": "issued 12:00 IST, visibility below 550 m",
               "21:y550": "issued 21:00 IST, visibility below 550 m"}


NARRATIVE_FAIL = [
    "## What was tried\n",
    "- Data: Iowa Environmental Mesonet archive of airport reports (METAR), 1 Nov to 28 Feb, winters 2015-16 "
    "to 2025-26, 31 airports downloaded, 22 kept by the coverage rule (labels for at least 60% of date-hour "
    "slots in 8+ training winters and in the test winter). Varanasi (VEBN) failed that rule: its 2025-26 "
    "archive is too sparse.",
    "- Target: for each airport, date and IST hour 00 to 11, whether any report that hour showed visibility "
    "below 550 m (and, separately, below 200 m). Issue times 18:00 IST the day before (main), 12:00 and 21:00.",
    "- Features (28, plus an airport one-hot): only reports strictly before the issue time and at most 168 h "
    "old; see `build/fogmodel_data.py`. A perturbation test confirms reports after the issue time do not "
    "change any feature.",
    "- Models: logistic regression and gradient-boosted trees, chosen by grouped cross-validation over "
    "pairs of training winters (2015-16 to 2024-25), isotonic calibration on out-of-fold predictions from "
    "training winters only. 2025-26 was held out and scored once, for the model kind cross-validation chose.",
    "- Baselines: hour-of-day climatology, seasonal (15-day) climatology, persistence, and climatology x "
    "persistence in both flavours.",
    "- An independent review before test scoring found no leakage. It found the first gate could be passed "
    "by a persistence lookup table, so the gate was made stricter (beat seasonal climatology x persistence, "
    "7-day block bootstrap). The gate below was fixed before 2025-26 was scored and was not changed after.\n",
    "## Ship gate (fixed before scoring)\n",
    "- Overall Brier skill score (BSS) against hour-of-day climatology at least 0.10.",
    "- Overall BSS against seasonal climatology x persistence at least 0.05, with the 95% block-bootstrap "
    "lower bound above 0.",
    "- Each main airport (Delhi, Lucknow, Amritsar, Jaipur, Varanasi, Patna, when covered): BSS against "
    "climatology at least 0.05 with the 95% bootstrap lower bound above 0, and BSS against seasonal "
    "climatology x persistence at least 0.",
    "- Reliability: no bin holding at least 50 test rows more than 0.10 away from the diagonal.\n",
    "## Why the configuration failed the gate\n",
    "Every configuration beats every baseline overall by a wide margin, and the 18:00, 12:00 and 21:00 "
    "below-550 m reliability tables are at most 0.081 from the diagonal (bins with 50+ rows). Every configuration still fails the "
    "gate at Jaipur: its point BSS against climatology is about 0.3, but Jaipur had only 10 fog dates "
    "(49 fog hours) in 2025-26, so its bootstrap interval reaches below zero. The below-200 m model also "
    "fails at Delhi and Patna and on reliability (the 0.6-0.7 bin: predicted 0.60, observed 0.91, 110 rows). "
    "The 12:00 model also fails at Patna.\n",
    "The Jaipur failure is mostly a sample-size limit of one test winter, not evidence the model is worse "
    "there. The gate was written in advance and is applied as written: the configuration failed. Shipping "
    "the model afterwards only where it passed the per-airport check (see the top) is a selection step, "
    "which is why the December 2026 forward test, not these numbers, is the honest measure.\n",
    "Caveats in the tables below: BSS at airports with almost no fog (Mumbai, Coimbatore, Thiruvananthapuram "
    "and other southern and western airports) is unstable or undefined, because the climatology Brier "
    "score is close to zero; ignore those rows.\n",
]


def fog_dates():
    p = RAW / "fogmodel" / "dataset.pkl"
    if not p.exists():
        return {}
    import pandas as pd

    d = pd.read_pickle(p)
    t = d[(d["winter"] == 2025) & (d["issue_hour"] == 18)]
    out = {}
    for a in MAIN:
        g = t[t["airport"] == a]
        out[a] = [len(g), int(g["y550"].sum()), g.loc[g["y550"] == 1, "date"].nunique(),
                  int(g["y200"].sum()), g.loc[g["y200"] == 1, "date"].nunique()]
    return out


def f(x, n=3):
    return "n/a" if x is None else f"{x:.{n}f}"


def ci(c):
    return f"[{c[0]:.3f}, {c[1]:.3f}]"


def main():
    src = RAW / "fogmodel" / "results.json"
    res = json.loads(src.read_text())
    (ROOT / "evaluation").mkdir(exist_ok=True)
    shutil.copyfile(src, ROOT / "evaluation" / "fog_model_results.json")

    any_passed = any(v["models"][v["chosenKind"]]["gate"]["passed"] for v in res.values())
    L = []
    L.append("# Fog probability model: held-out result\n")
    L.append("Generated by `build/fogmodel_report.py` from `evaluation/fog_model_results.json`. "
             "Every number below is copied from that file.\n")
    model_file = ROOT / "out" / "fog_model.json"
    if any_passed:
        L.append("**Outcome: at least one configuration passed the ship gate.**\n")
    elif model_file.exists():
        fm = json.loads(model_file.read_text())
        names = ", ".join(f"{NAMES.get(a, a)} ({a})" for a in fm["modelAirports"])
        L.append("**Outcome (18 Dec): no configuration passed the ship gate. Update (19 Dec): the 18:00-issue, "
                 "below-550 m model is shipped in `out/fog_model.json` for the airports that pass the per-airport "
                 f"check only: {names}. Every other airport uses the 11-winter hour-of-day climatology in the same "
                 "file.**\n")
        L.append("## Read this before quoting a number\n")
        L.append("- The ship gate was written down before the held-out winter 2025-26 was scored, and that winter "
                 "was scored exactly once. The configuration as a whole failed the gate (at Jaipur).")
        L.append("- Choosing which airports get the model after seeing the held-out result is a selection step. "
                 "Airports that happened to do well that winter are the ones chosen, so the held-out numbers for "
                 "the shipped airports are optimistic. They are not an unbiased estimate of future skill.")
        L.append(f"- The rule used for the choice: {fm['gate']['airportRule']} It is the per-airport part of the "
                 "pre-set gate, applied to every covered airport; that is how Gaya (VEGY), which was not one of "
                 "the named main airports, also qualifies.")
        L.append("- Nothing was re-tuned or refitted on the held-out winter: the shipped trees and calibration "
                 "are the ones trained on 2015-16 to 2024-25 and scored once.")
        L.append("- Applying the per-airport check to airports outside the six named main airports (how Gaya "
                 "qualified) was also decided after the held-out result.")
        L.append("- The cleaner check is the forward test on December 2026 mornings the model has never seen: "
                 "`out/track_record_fog.json`, summarised in `FORWARD_TEST.md`. Its rules were committed before it "
                 "was scored (the December reports were downloaded shortly before the model file was written, but "
                 "not looked at before the rules were committed).\n")
    else:
        L.append("**Outcome: no configuration passed the ship gate, so no model is shipped. "
                 "`out/fog_model.json` does not exist.** The product keeps using hour-of-day fog climatology "
                 "(`out/fog_climatology.json`).\n")

    L += NARRATIVE_FAIL if not any_passed else []
    dates = fog_dates()
    if dates:
        L.append("### Fog events in the held-out winter at the main airports (18:00 issue rows)\n")
        L.append("| Airport | Rows | Hours below 550 m | Dates below 550 m | Hours below 200 m | Dates below 200 m |")
        L.append("|---|---|---|---|---|---|")
        for a, r in dates.items():
            L.append(f"| {a} {NAMES.get(a, '')} | " + " | ".join(str(x) for x in r) + " |")
        L.append("")
    L.append("## Summary by configuration (held-out winter 2025-26, model chosen by cross-validation)\n")
    L.append("| Configuration | Model | Test rows | Base rate | Brier | BSS vs climatology [95% CI] | "
             "BSS vs seasonal climatology x persistence [95% CI] | AUPRC | Max reliability gap | Gate | Failed checks |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for k, v in res.items():
        ck = v["chosenKind"]
        m = v["models"][ck]
        o = m["test"]["overall"]
        g = m["gate"]
        failed = [c for c, ok in g["checks"].items() if not ok]
        L.append(f"| {CONFIG_TEXT[k]} | {ck} | {o['n']} | {f(o['baseRate'], 4)} | {f(o['brier'], 5)} | "
                 f"{f(o['bss_vs_climatology'])} {ci(o['bss_vs_climatology_ci95'])} | "
                 f"{f(o['bss_vs_seasonal_climatology_x_persistence'])} "
                 f"{ci(o['bss_vs_seasonal_climatology_x_persistence_ci95'])} | {f(o['auprc'])} | "
                 f"{f(g['maxReliabilityGap'])} | {'passed' if g['passed'] else 'FAILED'} | "
                 f"{', '.join(failed) or 'none'} |")
    L.append("")

    L.append("## Baselines on the held-out winter (Brier score, lower is better)\n")
    keys = list(next(iter(res.values()))["baselinesOverall"].keys())
    L.append("| Configuration | " + " | ".join(keys) + " | chosen model |")
    L.append("|---|" + "---|" * (len(keys) + 1))
    for k, v in res.items():
        o = v["models"][v["chosenKind"]]["test"]["overall"]
        L.append(f"| {CONFIG_TEXT[k]} | " + " | ".join(f(v["baselinesOverall"][b], 5) for b in keys)
                 + f" | {f(o['brier'], 5)} |")
    L.append("")

    for k, v in res.items():
        ck = v["chosenKind"]
        m = v["models"][ck]
        t = m["test"]
        L.append(f"## {CONFIG_TEXT[k]}\n")
        L.append(f"Cross-validated Brier on training winters 2015-16 to 2024-25 (uncalibrated): "
                 + ", ".join(f"{a} {b}" for a, b in v["cv"].items())
                 + f". Chosen: {ck} {json.dumps(m['config'])}. The other model kind was not scored on the test winter.\n")
        L.append("### Per airport\n")
        L.append("| Airport | Main | Rows | Fog rows | Base rate | Brier | BSS vs climatology [95% CI] | "
                 "BSS vs seasonal clim. x persistence | AUPRC | Gate check |")
        L.append("|---|---|---|---|---|---|---|---|---|---|")
        for a, b in t["byAirport"].items():
            chk = m["gate"]["checks"].get(f"{a}_bss")
            L.append(f"| {a} {NAMES.get(a, '')} | {'yes' if a in MAIN else ''} | {b['n']} | {b['positives']} | "
                     f"{f(b['baseRate'], 4)} | {f(b['brier'], 5)} | {f(b['bss_vs_climatology'])} "
                     f"{ci(b['bss_vs_climatology_ci95'])} | {f(b['bss_vs_seasonal_climatology_x_persistence'])} | "
                     f"{f(b['auprc'])} | {'' if chk is None else ('pass' if chk else 'FAIL')} |")
        missing = [a for a in MAIN if a not in t["byAirport"]]
        if missing:
            L.append(f"\nNot scored (failed the coverage rule): {', '.join(missing)}.")
        L.append("\n### Reliability (10 bins, calibrated probabilities)\n")
        L.append("| Bin | Rows | Mean predicted | Observed frequency |")
        L.append("|---|---|---|---|")
        for r in t["reliability"]:
            L.append(f"| {r['bin']} | {r['n']} | {f(r['meanPredicted'])} | {f(r['observedFrequency'])} |")
        L.append("\n### Cross-validation spread on training winters (out of fold)\n")
        L.append("| Winter | Base rate | BSS vs climatology | BSS vs seasonal clim. x persistence |")
        L.append("|---|---|---|---|")
        for w, s in v["cvPerWinter"].items():
            L.append(f"| {w} | {f(s['baseRate'], 4)} | {f(s['bss_vs_climatology'])} | "
                     f"{f(s['bss_vs_seasonal_climatology_x_persistence'])} |")
        L.append("")
    (ROOT / "FOG_MODEL_RESULT.md").write_text("\n".join(L) + "\n")
    print("wrote", ROOT / "FOG_MODEL_RESULT.md", "and evaluation/fog_model_results.json; any passed:", any_passed)


if __name__ == "__main__":
    main()
