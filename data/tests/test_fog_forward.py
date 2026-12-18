import json

import pytest

from conftest import OUT

TRACK = OUT / "track_record_fog.json"
BLEND = OUT / "fog_blend_weights.json"


@pytest.mark.skipif(not TRACK.exists(), reason="forward test not run")
def test_track_record_shape_and_rule():
    t = json.loads(TRACK.read_text())
    model = json.loads((OUT / "fog_model.json").read_text())
    assert set(t["byAirport"]) == set(model["airports"])
    assert t["modelAirports"] == sorted(model["modelAirports"])
    for a, v in t["byAirport"].items():
        s = v["summary"]
        assert len(v["mornings"]) == 18, a
        assert s["productMethod"] == model["airportStatus"][a]["method"], a
        assert s["fogMornings"] + s["clearMornings"] == s["morningsScored"], a
        assert sum(s["outcomes"].values()) == 18, a
        # skill only with at least 5 fog and 5 clear mornings, otherwise a sentence that says so
        if s["fogMornings"] >= 5 and s["clearMornings"] >= 5:
            assert isinstance(s["skill"], dict), a
        else:
            assert isinstance(s["skill"], str) and "too few" in s["skill"], a
        for m in v["mornings"]:
            assert m["issuedAt"].endswith("T18:00:00+05:30")
            fog = m["observed"]["fogHours"]
            assert fog == [h["hour"] for h in m["hours"] if h["observedFog"] == 1]
            if m["outcome"].startswith("fog not forecast"):  # misses are kept, not dropped
                assert fog and m["forecast"]["peakProbability"] < 0.5
            for h in m["hours"]:
                if h["observedFog"] is not None:
                    assert (h["observedFog"] == 1) == (h["lowestVisibilityM"] < 550)


@pytest.mark.skipif(not BLEND.exists(), reason="blend weights not built")
def test_blend_weights():
    b = json.loads(BLEND.read_text())
    for g in b["groups"].values():
        assert list(g["byBucket"]) == ["0-3 h", "3-9 h", "9-18 h"]
        for r in list(g["byBucket"].values()) + g["byLeadHour"]:
            assert 0 <= r["weightPersistence"] <= 1
            assert r["brierBlend"] <= min(r.get("brierClimatology", r.get("brierModel")), r["brierPersistence"]) + 1e-9
        w = [g["byBucket"][k]["weightPersistence"] for k in ("0-3 h", "3-9 h", "9-18 h")]
        assert w[0] > w[1] > w[2]
