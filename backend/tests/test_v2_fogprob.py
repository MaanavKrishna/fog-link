"""The shipped fog model (data/out/fog_model.json, fog-model-1.1): test vectors end to end, the model/climatology
choice per airport and hour, and its place in the v2 assessment. Skipped when the file is not in the repository."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from foglink.adapters.aviationweather import HISTORY_NAMESPACE
from foglink.api.app import create_app
from foglink.api.v2 import deps_for
from foglink.engine.fogfeatures import Reports, build_features, vector
from foglink.engine.timeutil import IST
from foglink.service import Services
from foglink.store.local import SqliteStore
from foglink.v2 import fogprob
from foglink.v2.assess import assess
from foglink.v2.model import FogProbability, Journey, TrainLegInput

MODEL_FILE = Path(__file__).resolve().parents[2] / "data" / "out" / "fog_model.json"
pytestmark = pytest.mark.skipif(not MODEL_FILE.exists(), reason="fog_model.json not shipped")


@pytest.fixture(scope="module")
def raw() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(MODEL_FILE.read_text())
    return data


@pytest.fixture(scope="module")
def model(raw: dict[str, Any]) -> fogprob.FogModel:
    found = fogprob.FogModel.load(raw)
    assert found is not None
    return found


def _unix(valid: str) -> int:
    return int(datetime.strptime(valid, "%Y-%m-%d %H:%M%z").timestamp())


def test_all_test_vectors_end_to_end(raw: dict[str, Any], model: fogprob.FogModel) -> None:
    """Raw reports -> features -> raw score -> calibrated probability, to six decimals (all 14 vectors)."""
    assert len(raw["testVectors"]) == 14
    for v in raw["testVectors"]:
        reports = Reports.from_raw([(_unix(r["valid"]), r["raw"]) for r in v["reports"]])
        feats = build_features(reports, date.fromisoformat(v["targetDate"]), 18, min_history_hours=0)
        x = vector(feats[v["targetHour"]], raw["baseFeatures"], raw["airports"], v["airport"])
        assert len(x) == len(v["x"])
        for got, want in zip(x, v["x"], strict=True):
            assert (got is None and want is None) or (got is not None and want is not None and abs(got - want) < 1e-9)
        assert round(model.scorer.raw(x), 6) == round(v["expectedRaw"], 6)
        assert round(model.scorer.probability(x), 6) == round(v["expected"], 6)


def _vector(raw: dict[str, Any], airport: str) -> dict[str, Any]:
    found: dict[str, Any] = next(v for v in raw["testVectors"] if v["airport"] == airport)
    return found


def test_model_airport_after_issue_uses_the_model(raw: dict[str, Any], model: fogprob.FogModel, tmp_path: Any) -> None:
    v = _vector(raw, "VILK")
    store = SqliteStore(tmp_path / "s.db")
    store.put(HISTORY_NAMESPACE, "VILK", {"reports": [[_unix(r["valid"]), r["raw"]] for r in v["reports"]]})
    hour = int(v["targetHour"])
    target = date.fromisoformat(v["targetDate"])
    when = datetime(target.year, target.month, target.day, hour, 10, tzinfo=IST)
    now = datetime.fromisoformat(v["issue"]).replace(minute=30)
    p = fogprob.probability(model, store, "VILK", when, now, "en")
    assert p is not None and p.method == "model" and p.label == "forecast"
    assert p.probability == round(v["expected"], 4)
    assert p.issuedAt == v["issue"] and p.modelVersion == "fog-model-1.1"
    assert p.skill is not None and "optimistic" in p.skill.note
    assert "mornings in 10" in p.text and "not a guarantee" in p.text
    hi = fogprob.probability(model, store, "VILK", when, now, "hi")
    assert hi is not None and "10 में से" in hi.text


def test_before_issue_or_without_history_uses_climatology(model: fogprob.FogModel, tmp_path: Any) -> None:
    store = SqliteStore(tmp_path / "s.db")
    when = datetime(2026, 12, 20, 6, 0, tzinfo=IST)
    early = fogprob.probability(model, store, "VIDP", when, datetime(2026, 12, 19, 12, 0, tzinfo=IST), "en")
    assert early is not None and early.method == "climatology" and "18:00" in early.reason
    assert early.probability == round(model.climatology("VIDP", 6) or 0, 4)
    late = fogprob.probability(model, store, "VIDP", when, datetime(2026, 12, 19, 19, 0, tzinfo=IST), "en")
    assert late is not None and late.method == "climatology" and "history" in late.reason
    other = fogprob.probability(model, store, "VIJP", when, datetime(2026, 12, 19, 19, 0, tzinfo=IST), "en")
    assert other is not None and other.method == "climatology" and "did not pass" in other.reason
    afternoon = fogprob.probability(model, store, "VIDP", datetime(2026, 12, 20, 14, 0, tzinfo=IST), when, "en")
    assert afternoon is None  # the model and the table cover 00-11 only


def test_mornings_in_ten() -> None:
    assert fogprob.mornings_in_ten(0.62, "en") == "about 6 mornings in 10"
    assert fogprob.mornings_in_ten(0.03, "en") == "fewer than 1 morning in 10"
    assert fogprob.mornings_in_ten(0.0, "en") == "about 0 mornings in 10"


def test_card(model: fogprob.FogModel) -> None:
    c = fogprob.card(model)
    assert c is not None
    assert c.modelAirports == ["VEGY", "VEPT", "VIAR", "VIDP", "VILK"]
    assert c.gatePassed is False and "optimistic" in c.selectionNote
    assert {a.icao for a in c.airports if a.method == "model"} == set(c.modelAirports)
    assert "bss_vs_climatology" in c.heldOut


def test_route_fog_carries_probabilities(make_services: Callable[..., Services], model: fogprob.FogModel) -> None:
    s = make_services(now=datetime(2026, 12, 19, 0, 15, tzinfo=IST), train_key="test-key")
    deps = deps_for(s, None)
    deps.fog_model = lambda: model
    a = assess(Journey([TrainLegInput("l1", "12230", "MB", "LKO", "2026-12-19")], 30, "en"), deps)
    lko = next(x for x in a.routeFog if x.code == "LKO")
    assert lko.fogProbability is not None and lko.fogProbability.hour.startswith("2026-12-19T07:00")
    # VILK is a model airport, but there is no report history in this test store: climatology, with the reason.
    assert lko.fogProbability.method == "climatology" and "history" in lko.fogProbability.reason
    assert any(src.id == "iem-climatology-11w" for src in lko.sources)


def test_model_endpoint(make_services: Callable[..., Services], model: fogprob.FogModel) -> None:
    s = make_services()
    client = TestClient(create_app(lambda: s))
    assert client.get("/api/v2/model").status_code == 404  # the test dataset has no model file
    object.__setattr__(s, "_fog_model", model)
    card = client.get("/api/v2/model").json()
    assert card["version"] == "fog-model-1.1" and card["issuedAtIST"] == "18:00"


def test_station_fog_airport_row_is_used(make_services: Callable[..., Services]) -> None:
    """A v2.1 stations.json row: its measured fogAirport, cadence and distance flag win over the nearest airport."""
    from foglink.engine.contract import Station
    from foglink.engine.decode import from_json
    from foglink.v2.routefog import StopPoint, stop_fog

    row = {
        "code": "HRI",
        "name": "Hardoi",
        "lat": 27.39,
        "lon": 80.13,
        "nearestAirportIata": "LKO",
        "nameHi": "हरदोई",
        "fogAirport": {
            "icao": "VILK",
            "iata": "LKO",
            "distanceKm": 101.0,
            "cadence": "half-hourly",
            "medianGapMinutes": 30,
        },
        "fogAirportDistant": True,
        "sources": ["osm"],
    }
    station = from_json(Station, row, strict=True)
    s = make_services()
    airports = list(s.data.airports.values())
    stop = stop_fog(
        StopPoint("HRI", "Hardoi", 27.39, 80.13, "l1", None),
        airports,
        {},
        {},
        datetime(2026, 12, 19, tzinfo=IST),
        {"HRI": station},
    )
    # The station's measured fog airport (101 km) gives the history; no weather was fetched as recent, so there is
    # no live reading for the stop and it says so.
    assert stop.historyAirport is not None and stop.historyAirport.icao == "VILK" and stop.historyDistanceKm == 101.0
    assert stop.airport is None and "no-fog-reading-near" in stop.caveats


WEIGHTS_FILE = MODEL_FILE.parent / "fog_blend_weights.json"
TRACK_FILE = MODEL_FILE.parent / "track_record_fog.json"


@pytest.mark.skipif(not WEIGHTS_FILE.exists(), reason="fog_blend_weights.json not shipped")
def test_live_report_blend(model: fogprob.FogModel, tmp_path: Any) -> None:
    weights = json.loads(WEIGHTS_FILE.read_text())
    store = SqliteStore(tmp_path / "s.db")
    now = datetime(2026, 12, 20, 3, 40, tzinfo=IST)
    when = datetime(2026, 12, 20, 6, 0, tzinfo=IST)  # lead from 03:40 to 06:00 = 2 h
    base = fogprob.probability(model, store, "VIJP", when, now, "en")  # Jaipur: climatology
    assert base is not None and base.method == "climatology"
    w = fogprob.blend_weight(weights, "VIJP", 2)
    assert w is not None and 0 < w < 1
    clim = model.climatology("VIJP", 6)
    assert clim is not None
    foggy = fogprob.blend_live(base, model, weights, "VIJP", now.replace(minute=30), 200, now, "en")
    assert foggy.blend is not None and foggy.blend.leadHours == 2 and foggy.blend.liveBelow550
    assert foggy.probability == round((1 - w) * clim + w, 4) and foggy.label == "estimate"
    clear = fogprob.blend_live(base, model, weights, "VIJP", now.replace(minute=30), 3000, now, "en")
    assert clear.probability == round((1 - w) * clim, 4)
    stale = fogprob.blend_live(base, model, weights, "VIJP", now.replace(hour=2, minute=0), 200, now, "en")
    assert stale is base  # a report over an hour old is not blended
    # Model base: the modelBase18 weights, only for a report from 19:00 on (the model already used 18:00).
    model_fp = FogProbability(
        base.hour, 0.05, "model", "forecast", "2026-12-19T18:00:00+05:30", "fog-model-1.1", "", "", base.source
    )
    wm = fogprob.blend_weight(weights, "VIDP", 2, "model")
    assert wm is not None and wm < (fogprob.blend_weight(weights, "VIDP", 2) or 1)
    raised = fogprob.blend_live(model_fp, model, weights, "VIDP", now.replace(minute=30), 100, now, "en")
    assert raised.probability == round(0.95 * 0 + (1 - wm) * 0.05 + wm, 4) and raised.blend is not None
    assert raised.blend.base == "model" and raised.label == "forecast"
    lowered = fogprob.blend_live(model_fp, model, weights, "VIDP", now.replace(minute=30), 5000, now, "en")
    assert lowered.probability == round((1 - wm) * 0.05, 4)
    evening = datetime(2026, 12, 19, 18, 30, tzinfo=IST)
    too_early = fogprob.blend_live(model_fp, model, weights, "VIDP", evening, 100, evening, "en")
    assert too_early is model_fp


@pytest.mark.skipif(not TRACK_FILE.exists(), reason="track_record_fog.json not shipped")
def test_fog_track_record_endpoint(make_services: Callable[..., Services]) -> None:
    raw = json.loads(TRACK_FILE.read_text())
    s = make_services()
    object.__setattr__(s.data, "track_record_fog", raw)
    client = TestClient(create_app(lambda: s))
    all_ = client.get("/api/v2/track-record/fog").json()
    assert all_["modelAirports"] == ["VEGY", "VEPT", "VIAR", "VIDP", "VILK"]
    viar = all_["byAirport"]["VIAR"]
    assert "hours" not in viar["mornings"][0] and viar["summary"]["skill"]["vsClimatology"] > 0
    assert isinstance(all_["byAirport"]["VIDP"]["summary"]["skill"], str)  # too few fog mornings: a sentence
    one = client.get("/api/v2/track-record/fog?airport=vilk").json()
    assert list(one["byAirport"]) == ["VILK"] and len(one["byAirport"]["VILK"]["mornings"][0]["hours"]) == 12
    assert client.get("/api/v2/track-record/fog?airport=XXXX").status_code == 404


def test_backfill_job_and_card_history(make_services: Callable[..., Services], raw: dict[str, Any]) -> None:
    from foglink import jobs

    s = make_services(now=datetime(2026, 12, 17, 19, 0, tzinfo=IST))
    object.__setattr__(s.data, "fog_model", raw)
    result = jobs.backfill_history(s)
    assert result["ok"] and result["airports"] == ["VEGY", "VEPT", "VIAR", "VIDP", "VILK"]
    again = jobs.backfill_history(s)
    assert again["reports"] == result["reports"]  # safe to re-run
    model = fogprob.FogModel.load(raw)
    c = fogprob.card(model, s.store, s.clock())
    assert c is not None and c.history is not None
    vidp = next(h for h in c.history if h.icao == "VIDP")
    assert vidp.reports > 0 and vidp.backfilled == vidp.reports and "backfilled" in vidp.note
    assert vidp.readyForIssue == "2026-12-18T18:00:00+05:30"
    assert vidp.ready is False  # the recorded upstream answer covers only a few hours
