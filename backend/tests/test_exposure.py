from datetime import datetime

import pytest

from foglink.data import DataSet
from foglink.engine.contract import FogBand
from foglink.engine.exposure import CAT3_FACTOR, EndFog, leg_exposure
from foglink.engine.timeutil import parse_iso

DEP = parse_iso("2026-12-18T07:10:00+05:30")
ARR = parse_iso("2026-12-18T09:55:00+05:30")


def end(
    dataset: DataSet, icao: str | None, band: FogBand | None = None, vis: int | None = None, cat3: bool = False
) -> EndFog:
    clim = dataset.climatology.get(icao) if icao else None
    return EndFog(icao or "XXX", clim, band, vis, cat3)


def pct(dataset: DataSet, icao: str, hour: int) -> float:
    rec = next(h for h in dataset.climatology[icao].byHour if h.hourIST == hour)
    assert rec.pctBelow550 is not None
    return rec.pctBelow550


def test_history_only_uses_the_worse_end(dataset: DataSet) -> None:
    exp = leg_exposure("train", DEP, ARR, end(dataset, "VIDP"), end(dataset, "VILK"))
    dep, arr = pct(dataset, "VIDP", 7), pct(dataset, "VILK", 9)
    assert exp.depHourPctBelow550 == dep and exp.arrHourPctBelow550 == arr
    assert exp.score == round(max(dep, arr))
    assert exp.reasons[-1] == f"Exposure is the worse end: {exp.score} of 100."
    assert "were below 550 m" in exp.reasons[0]


def test_forecast_is_averaged_with_history(dataset: DataSet) -> None:
    exp = leg_exposure("train", DEP, ARR, end(dataset, "VIDP", "dense", 50), end(dataset, None))
    assert exp.score == round((pct(dataset, "VIDP", 7) + 100) / 2)
    assert exp.forecastBandAtDep == "dense"
    assert any("50 m, dense fog band, scored 100" in r for r in exp.reasons)


def test_cat3_reduces_flights_but_not_trains(dataset: DataSet) -> None:
    train = leg_exposure("train", DEP, ARR, end(dataset, "VIDP", cat3=True), end(dataset, None))
    flight = leg_exposure("flight", DEP, ARR, end(dataset, "VIDP", cat3=True), end(dataset, None))
    assert flight.score == round(pct(dataset, "VIDP", 7) * CAT3_FACTOR)
    assert train.score == round(pct(dataset, "VIDP", 7))
    assert any("CAT III" in r for r in flight.reasons)
    assert not any("CAT III" in r for r in train.reasons)


def test_forecast_only_when_no_history(dataset: DataSet) -> None:
    exp = leg_exposure("flight", DEP, ARR, end(dataset, None, "fog", 300), end(dataset, None))
    assert exp.score == 70
    assert exp.depHourPctBelow550 is None


def test_nothing_known_scores_zero_and_says_unknown(dataset: DataSet) -> None:
    exp = leg_exposure("flight", DEP, ARR, end(dataset, None), end(dataset, None))
    assert exp.score == 0
    assert "unknown, not safe" in exp.reasons[-1]


def test_hour_comes_from_ist_even_for_utc_input(dataset: DataSet) -> None:
    utc_dep = datetime.fromisoformat("2026-12-18T01:40:00+00:00")  # 07:10 IST
    exp = leg_exposure("train", utc_dep, ARR, end(dataset, "VIDP"), end(dataset, None))
    assert exp.depHourPctBelow550 == pct(dataset, "VIDP", 7)


def test_proxy_note_is_explained(dataset: DataSet) -> None:
    proxy = EndFog("NDLS (via DEL)", dataset.climatology["VIDP"], None, None, False, "New Delhi uses Delhi airport.")
    exp = leg_exposure("train", DEP, ARR, proxy, end(dataset, None))
    assert exp.reasons[0] == "New Delhi uses Delhi airport."


@pytest.mark.parametrize(("band", "score"), [("clear", 0), ("mist", 30), ("fog", 70), ("dense", 100)])
def test_band_scores(dataset: DataSet, band: FogBand, score: int) -> None:
    assert leg_exposure("flight", DEP, ARR, end(dataset, None, band), end(dataset, None)).score == score
