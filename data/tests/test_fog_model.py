"""Fog model: parser, leakage guard, reference feature parity, and the exported artifact."""

import json
import math
import random
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "build"))
from conftest import OUT, RAW  # noqa: E402

HAVE_RAW = (RAW / "iem_long" / "VIDP_2016-17.csv").exists()


def test_report_parser():
    from fogmodel_data import parse_report
    r = parse_report("VIDP 312130Z 00000KT 0700 R28/2000 MIFG NSC 19/15 Q1017 NOSIG")
    assert (r["vis"], r["t"], r["td"], r["wspd"], r["p"], r["fg"]) == (700.0, 19.0, 15.0, 0.0, 1017.0, 1)
    r = parse_report("VIDP 100030Z VRB02KT 0050 FG VV/// M01/M02 Q1019 TEMPO 0200 BR")
    assert r["vis"] == 50.0 and r["t"] == -1.0 and r["td"] == -2.0 and r["br"] == 0  # TEMPO is forecast, ignored
    r = parse_report("VECC 1000Z 18005MPS CAVOK 25/12 A2992")
    assert r["vis"] == 9999.0 and abs(r["wspd"] - 9.7192) < 1e-3 and r["p"] == 1013.2


@pytest.mark.skipif(not HAVE_RAW, reason="archive not downloaded")
def test_no_feature_reads_after_issue():
    import pandas as pd
    from fogmodel_data import FEATURES, build_rows, load_station
    df = load_station("VIDP")
    for issue_hour, issue, target in [(18, datetime(2017, 12, 31, 18), "2018-01-01"),
                                      (12, datetime(2019, 1, 9, 12), "2019-01-10"),
                                      (21, datetime(2016, 12, 20, 21), "2016-12-21")]:
        a = pd.DataFrame(build_rows("VIDP", df, issue_hour))
        d2 = df.copy()
        fut = d2["valid"] >= issue
        for c in ["vis", "t", "td", "wspd", "p"]:
            d2.loc[fut, c] = 1.0
        d2.loc[fut, ["br", "hz", "rain", "fg"]] = 1
        b = pd.DataFrame(build_rows("VIDP", d2, issue_hour))
        fa = a[a["date"] == target][FEATURES].reset_index(drop=True)
        fb = b[b["date"] == target][FEATURES].reset_index(drop=True)
        assert len(fa) and fa.equals(fb), issue


@pytest.mark.skipif(not HAVE_RAW, reason="archive not downloaded")
def test_reference_features_match_training():
    import pandas as pd
    from fog_model_reference import features
    from fogmodel_data import FEATURES, build_rows, load_station
    df = load_station("VIDP")
    rows = pd.DataFrame(build_rows("VIDP", df, 18))
    reports = [{k: (None if (isinstance(v, float) and v != v) else v) for k, v in r.items()}
               for r in df.to_dict("records")]
    rnd = random.Random(7)
    for i in rnd.sample(range(len(rows)), 60):
        row = rows.iloc[i]
        d = date.fromisoformat(row["date"])
        from datetime import timedelta
        issue = datetime(d.year, d.month, d.day, 18) - timedelta(days=1)
        lo = issue - timedelta(hours=168)
        sub = [r for r in reports if lo <= r["valid"] < issue]
        f, _ = features(sub, issue, d, int(row["target_hour"]), ["VIDP"], "VIDP",
                        date(int(row["winter"]), 11, 1))
        for name in FEATURES:
            exp, got = row[name], f[name]
            if exp != exp:
                assert got != got, (i, name, got)
            else:
                assert abs(exp - got) < 1e-9, (i, name, exp, got)


MODEL = OUT / "fog_model.json"


@pytest.mark.skipif(not MODEL.exists(), reason="model not shipped")
def test_model_test_vectors():
    from fog_model_reference import predict
    m = json.loads(MODEL.read_text())
    assert m["testVectors"]
    for tv in m["testVectors"]:
        x = [float("nan") if v is None else v for v in tv["x"]]
        got = predict(m["models"][tv["model"]], x)
        assert abs(got - tv["expected"]) < 1e-6, tv


@pytest.mark.skipif(not MODEL.exists(), reason="model not shipped")
def test_model_card_fields():
    m = json.loads(MODEL.read_text())
    for k in ("features", "baseFeatures", "airports", "issueHours", "trainingWinters", "testWinter", "heldOutMetrics",
              "gate", "models", "source"):
        assert k in m, k
    assert "selectionNote" in m["gate"] and "airportRule" in m["gate"]
    st = m["airportStatus"]
    assert set(m["modelAirports"]) == {a for a, s in st.items() if s["method"] == "model"}
    assert set(m["modelAirports"]) <= set(m["airports"])
    for a, s in st.items():
        assert s["method"] in ("model", "climatology") and s["reason"], a
        assert a in m["climatology"]["byAirport"], a
        if s["method"] == "model":  # the per-airport rule, re-checked from the stored numbers
            h = s["heldOut"]
            assert h["bssVsClimatology"] >= 0.05 and h["bssVsClimatologyCi95"][0] > 0, a
            assert h["bssVsSeasonalClimatologyXPersistence"] >= 0, a
    for a, c in m["climatology"]["byAirport"].items():
        assert [r["hour"] for r in c["byHour"]] == list(range(12)), a
        for r in c["byHour"]:
            assert r["p550"] is None or 0 <= r["p200"] <= r["p550"] <= 1, (a, r)


@pytest.mark.skipif(not MODEL.exists(), reason="model not shipped")
def test_model_test_vectors_from_raw_reports():
    from datetime import date, datetime

    from fog_model_reference import features, parse_report, predict, vector
    m = json.loads(MODEL.read_text())
    for tv in m["testVectors"]:
        reps = [parse_report(r["raw"], datetime.fromisoformat(r["valid"][:16])) for r in tv["reports"]]
        f, oh = features(reps, datetime.fromisoformat(tv["issue"][:19]), date.fromisoformat(tv["targetDate"]),
                         tv["targetHour"], m["airports"], tv["airport"], date.fromisoformat(tv["seasonStart"]))
        x = vector(m, f, oh)
        assert [None if v != v else v for v in x] == tv["x"], tv["airport"]
        assert abs(predict(m["models"][tv["model"]], x) - tv["expected"]) < 1e-6



@pytest.mark.skipif(not HAVE_RAW, reason="archive not downloaded")
def test_reference_parser_matches_training_parser():
    import csv
    from fog_model_reference import parse_report as ref
    from fogmodel_data import parse_report as train
    n = 0
    with open(RAW / "iem_long" / "VIDP_2016-17.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            a, b = train(r["metar"]), ref(r["metar"], None)
            for k in ("vis", "t", "td", "wspd", "wdir", "p", "fg", "br", "hz", "rain"):
                x, y = a[k], b[k]
                assert (x != x and y is None) or x == y, (r["metar"], k, x, y)
            n += 1
    assert n > 5000
