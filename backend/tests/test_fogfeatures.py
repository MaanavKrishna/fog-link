import math
from collections.abc import Callable
from datetime import date, datetime, timedelta

import pytest

from foglink.engine.fogfeatures import NoFeatures, Reports, build_features, parse_report, vector
from foglink.engine.timeutil import IST

DAY = date(2026, 12, 19)  # target morning; issue 18:00 IST on 18 Dec


def at(ist: datetime) -> int:
    return int(ist.replace(tzinfo=IST).timestamp())


def history(
    vis_at: Callable[[datetime], str], hours: int = 200, end: datetime = datetime(2026, 12, 18, 17, 30)
) -> Reports:
    """Half-hourly reports for `hours` before `end`; vis_at(dt) gives the visibility group text."""
    items = []
    t = end - timedelta(hours=hours)
    while t <= end:
        items.append((at(t), f"METAR VIDP {t:%d%H%M}Z 27004KT {vis_at(t)} BR 12/10 Q1016 NOSIG"))
        t += timedelta(minutes=30)
    return Reports.from_raw(items)


def test_parse_report_matches_the_training_rules() -> None:
    p = parse_report("METAR VIDP 180230Z 27003KT 0400 FG 09/08 Q1018 NOSIG")
    assert (p.vis, p.t, p.td, p.wspd, p.wdir, p.p, p.fg, p.br) == (400, 9, 8, 3, 270, 1018, 1, 0)
    cavok = parse_report("METAR VIDP 180230Z VRB02MPS CAVOK M01/M03 A3001")
    assert cavok.vis == 9999 and math.isnan(cavok.wdir) and cavok.wspd == pytest.approx(3.88768)
    assert cavok.p == round(30.01 * 33.8639, 1) and (cavok.t, cavok.td) == (-1, -3)
    trend = parse_report("METAR VIDP 180230Z 27003KT 3000 HZ 12/ Q1018 TEMPO 0200 FG")
    assert trend.fg == 0 and trend.hz == 1 and math.isnan(trend.t)


def test_features_for_a_foggy_previous_morning() -> None:
    fog_hours = {3, 4, 5}
    reps = history(lambda t: "0300" if t.date() == date(2026, 12, 18) and t.hour in fog_hours else "2000")
    f = build_features(reps, DAY, 18)
    assert set(f) == set(range(12))
    h4 = f[4]
    assert h4["target_hour"] == 4 and h4["lead_hours"] == 10
    assert h4["prev_same_hour_fog"] == 1.0 and h4["prev_same_hour_fog200"] == 0.0
    assert f[8]["prev_same_hour_fog"] == 0.0
    assert h4["prev_fog_hours"] == 3.0
    assert h4["prev_min_vis_log"] == pytest.approx(math.log10(300))
    assert h4["hours_since_fog"] == pytest.approx(18 - 5.5)  # last foggy report 05:30
    assert h4["vis_now_log"] == pytest.approx(math.log10(2000))
    assert h4["spread_now"] == 2.0 and h4["calm_now"] == 0.0 and h4["br_now"] == 1.0
    assert h4["day_of_season"] == (DAY - date(2026, 11, 1)).days
    v = vector(h4, ["vis_now_log", "p_trend_3h"], ["VIDP", "VILK"], "VILK")
    assert v[1:] == [0.0, 0.0, 1.0]


def test_no_fog_in_the_window_uses_the_cap() -> None:
    f = build_features(history(lambda t: "9999"), DAY, 18)
    assert f[0]["hours_since_fog"] == 168.0 and f[0]["fog_frac_7d"] == 0.0


def test_reports_at_or_after_issue_time_are_not_read() -> None:
    reps = history(lambda t: "9999", end=datetime(2026, 12, 18, 23, 0))
    late_fog = history(
        lambda t: "0100" if t.hour >= 18 and t.date() == date(2026, 12, 18) else "9999",
        end=datetime(2026, 12, 18, 23, 0),
    )
    assert build_features(reps, DAY, 18) == build_features(late_fog, DAY, 18)


@pytest.mark.parametrize(
    ("reports", "day", "reason"),
    [
        (history(lambda t: "9999"), date(2026, 4, 1), "outside_season"),
        (history(lambda t: "9999"), date(2026, 11, 1), "outside_season"),
        (history(lambda t: "9999", hours=100), DAY, "short_history"),
        (history(lambda t: "9999", end=datetime(2026, 12, 18, 15, 30)), DAY, "no_recent_report"),
        (Reports([], []), DAY, "short_history"),
    ],
)
def test_refusals_say_why(reports: Reports, day: date, reason: str) -> None:
    with pytest.raises(NoFeatures) as e:
        build_features(reports, day, 18)
    assert e.value.reason == reason


def test_missing_values_become_none() -> None:
    reps = history(lambda t: "9999", hours=200)
    f = build_features(reps, DAY, 18)[0]
    names = ["t_now", "p_trend_24h"]
    assert vector({**f, "t_now": float("nan")}, names, [], "VIDP")[0] is None


# ---------- parity with the data pipeline's reference implementation ----------

import importlib.util  # noqa: E402
import random  # noqa: E402
from pathlib import Path  # noqa: E402

REFERENCE = Path(__file__).resolve().parents[2] / "data" / "build" / "fog_model_reference.py"
WORDS = ["BR", "HZ", "FG", "BCFG", "-RA", "TSRA", "DZ", "", "", ""]


def _random_report(rng: random.Random, t: datetime) -> str:
    wind = rng.choice(["00000KT", "27004KT", "VRB02KT", "31010G20KT", "09003MPS", "27005KT 240V300"])
    vis = rng.choice(["0050", "0150", "0400", "0800", "1500", "3000", "5000", "9999", "CAVOK", ""])
    temp = rng.choice(["12/10", "M01/M03", "08/08", "15/", ""])
    pres = rng.choice(["Q1016", "Q1021", "A3001", ""])
    tail = rng.choice(["NOSIG", "TEMPO 0200 FG", "BECMG 0500 BR", "RMK FG", ""])
    parts = ["METAR VIDP", f"{t:%d%H%M}Z", wind, vis, rng.choice(WORDS), temp, pres, tail]
    return " ".join(p for p in parts if p)


def test_features_match_the_reference_on_random_histories() -> None:
    if not REFERENCE.exists():
        pytest.skip("data pipeline reference implementation not present")
    spec = importlib.util.spec_from_file_location("fog_model_reference", REFERENCE)
    assert spec is not None and spec.loader is not None
    ref = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ref)
    rng = random.Random(11)
    for trial in range(25):
        day = date(2026, 11, 3) + timedelta(days=rng.randrange(110))
        issue = datetime(day.year, day.month, day.day) - timedelta(hours=6)
        items, ref_reports = [], []
        t = issue - timedelta(hours=175)
        while t < issue + timedelta(hours=3):
            if rng.random() > 0.08:  # some reports missing
                raw = _random_report(rng, t)
                items.append((at(t), raw))
                ref_reports.append(ref.parse_report(raw, t))
            t += timedelta(minutes=rng.choice([30, 30, 30, 20, 60]))
        reports = Reports.from_raw(items)
        start = date(day.year if day.month >= 11 else day.year - 1, 11, 1)
        try:
            mine = build_features(reports, day, 18)
        except NoFeatures as e:
            assert e.reason == "no_recent_report"
            with pytest.raises(ValueError):
                ref.features(ref_reports, issue, day, 0, ["VIDP"], "VIDP", start)
            continue
        for h in range(12):
            theirs, onehot = ref.features(ref_reports, issue, day, h, ["VIDP", "VILK"], "VIDP", start)
            assert onehot == [1.0, 0.0]
            for name, value in theirs.items():
                a, b = mine[h][name], value
                assert (math.isnan(a) and math.isnan(b)) or a == b, (trial, h, name, a, b)
