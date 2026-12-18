"""End-to-end through HTTP, with recorded outside responses and stand-in data files."""

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from conftest import RECORDED_AT
from fastapi.testclient import TestClient

from foglink.adapters.aviationweather import AviationWeather
from foglink.adapters.http import make_client
from foglink.api.app import create_app
from foglink.engine.contract import Leg, LegStatus
from foglink.service import Services

TRIP = {
    "legs": [
        {
            "id": "leg-1",
            "mode": "train",
            "number": "12230",
            "from": "LKO",
            "to": "NDLS",
            "scheduledDep": "2026-12-17T22:00:00+05:30",
            "scheduledArr": "2026-12-18T06:30:00+05:30",
        },
        {
            "id": "leg-2",
            "mode": "flight",
            "number": "6E 826",
            "from": "DEL",
            "to": "BLR",
            "scheduledDep": "2026-12-18T09:30:00+05:30",
            "scheduledArr": "2026-12-18T12:25:00+05:30",
        },
    ]
}


@pytest.fixture
def client(make_services: Callable[..., Services]) -> TestClient:
    services = make_services(now=RECORDED_AT)
    return TestClient(create_app(lambda: services))


def test_health(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["ok"] is True and body["store"] == "local-sqlite"
    assert body["liveSources"]["railradar"] is False
    assert set(body["dataFiles"].values()) == {"stand-in", "missing"}  # no train timetable among the stand-ins


def test_cors_for_the_web_app(client: TestClient) -> None:
    r = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_fog_for_two_airports_has_live_and_forecast(client: TestClient) -> None:
    body = client.get("/api/fog?airports=DEL,LKO").json()
    assert [f["airport"]["iata"] for f in body] == ["DEL", "LKO"]
    delhi = body[0]
    assert delhi["rawObservation"].startswith("METAR VIDP 171230Z")
    assert delhi["visibilityM"] == 2700 and delhi["band"] == "clear"
    assert delhi["timeline"][0]["freshness"] == "live"
    assert {p["band"] for p in delhi["timeline"]} >= {"fog"}  # tomorrow morning's forecast
    assert delhi["source"]["label"] == "Weather observations: NOAA/NWS Aviation Weather Center"


@pytest.mark.parametrize(
    ("path", "status", "error"),
    [
        ("/api/fog?airports=ZZZ", 404, "not-found"),
        ("/api/fog", 400, "bad-request"),
        ("/api/climatology/XXXX", 404, "not-found"),
        ("/api/plan?from=DEL&to=BLR&date=someday", 400, "bad-request"),
        ("/api/nothing-here", 404, "not-found"),
    ],
)
def test_errors_are_api_error_shaped(client: TestClient, path: str, status: int, error: str) -> None:
    r = client.get(path)
    assert r.status_code == status
    assert r.json()["error"] == error and "detail" in r.json()


def test_climatology_rules_sources_airports(client: TestClient) -> None:
    assert client.get("/api/climatology/vidp").json()["icao"] == "VIDP"
    assert len(client.get("/api/climatology/VIDP").json()["byHour"]) == 24
    assert any(r["status"] == "unsettled" for r in client.get("/api/rules").json())
    assert any(s["id"] == "noaa-awc" for s in client.get("/api/sources").json())
    assert {a["iata"] for a in client.get("/api/airports").json()} >= {"DEL", "LKO"}


def test_plan(client: TestClient) -> None:
    options = client.get("/api/plan?from=DEL&to=BLR&date=2026-12-21").json()
    assert options and [o["rank"] for o in options] == list(range(1, len(options) + 1))
    if options[0]["exposure"]["score"] < options[1]["exposure"]["score"]:
        assert options[0]["tag"] == "fog-safest"
    else:
        assert options[0].get("tag") != "fog-safest"  # a tie is not called safest
    scores = [o["exposure"]["score"] for o in options]
    assert scores == sorted(scores)


def assess(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    r = client.post("/api/trip/assess", json=body)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def test_trip_train_into_delhi_then_morning_flight(client: TestClient) -> None:
    body = assess(client, TRIP)
    assert body["headline"] == {
        "verdict": "tight",
        "text": "Tight: 12230 can run only 30 min late before 6E 826 is at risk.",
    }
    (connection,) = body["connections"]
    assert (connection["bufferMinutes"], connection["neededMinutes"]) == (180, 150)
    exposures = {e["legId"]: e["exposure"] for e in body["exposures"]}
    assert exposures["leg-1"]["forecastBandAtArr"] == "fog"  # 06:30 IST on 18 Dec in the recorded forecast
    assert any("uses fog data from the nearest airport" in r for r in exposures["leg-1"]["reasons"])
    assert [s["freshness"] for s in body["statuses"]] == ["schedule", "schedule"]
    assert {f["airport"]["iata"] for f in body["fog"]} == {"DEL", "LKO", "BLR"}
    titles = [a["title"] for a in body["actions"]]
    assert "Keep a backup for 6E 826" in titles
    assert all(r["legId"] in ("leg-1", "leg-2") for r in body["rights"])
    assert {s["id"] for s in body["sources"]} >= {"noaa-awc", "iem", "irctc-refund-rules", "dgca-car-m4"}
    assert all(a["flight"]["flightNo"] != "6E 826" for a in body["alternatives"])


def test_transfer_override_changes_the_verdict(client: TestClient) -> None:
    body = assess(client, {**TRIP, "transferMinutes": 200})
    assert body["headline"]["verdict"] == "risky"


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"legs": []}, "between 1 and 6 legs"),
        ({}, "$.legs"),
        ({"legs": [{**TRIP["legs"][0], "mode": "bus"}]}, "$.legs[0].mode"),
        ({"legs": [TRIP["legs"][0], TRIP["legs"][0]]}, "unique"),
        ({**TRIP, "transferMinutes": -5}, "transferMinutes"),
        ({**TRIP, "transferMinutes": True}, "transferMinutes"),
    ],
)
def test_assess_rejects_bad_input(client: TestClient, body: dict[str, Any], detail: str) -> None:
    r = client.post("/api/trip/assess", json=body)
    assert r.status_code == 400 and detail in r.json()["detail"]


def test_assess_rejects_non_json(client: TestClient) -> None:
    r = client.post("/api/trip/assess", content=b"not json", headers={"content-type": "application/json"})
    assert r.status_code == 400 and r.json()["error"] == "bad-request"


def test_weather_outage_still_assesses_from_history(make_services: Callable[..., Services]) -> None:
    services = make_services()
    services.weather = AviationWeather(make_client(httpx.MockTransport(lambda r: httpx.Response(500))), services.store)
    client = TestClient(create_app(lambda: services))
    body = assess(client, TRIP)
    assert body["fog"] == []
    assert all(e["exposure"]["forecastBandAtDep"] is None for e in body["exposures"])
    assert client.get("/api/fog?airports=DEL").status_code == 502


def test_pulse_endpoint(client: TestClient) -> None:
    body = client.get("/api/pulse?airport=DEL").json()
    assert body["airport"] == "DEL" and len(body["buckets"]) == 8


def test_ticket_parse_endpoint(client: TestClient) -> None:
    text = "PNR:0000000001,TRN:12004,DOJ:19-12-26,CC,LKO-NDLS,DP:06:10,Boarding at LKO only"  # illustrative format
    body = client.post("/api/ticket/parse", json={"text": text}).json()
    assert body["legs"][0]["from"] == "LKO" and body["legs"][0]["scheduledArr"] == ""
    assert body["missing"] == [{"legId": "leg-1", "fields": ["scheduledArr"]}]
    assert body["confidence"] == "low"


@pytest.mark.parametrize("body", [{}, {"text": ""}, {"text": 5}, {"text": "x" * 5001}])
def test_ticket_parse_rejects_bad_text(client: TestClient, body: dict[str, Any]) -> None:
    assert client.post("/api/ticket/parse", json=body).status_code == 400


def test_explain_round_trips_an_assessment(client: TestClient) -> None:
    assessment = assess(client, TRIP)
    for lang in ("en", "hi"):
        body = client.post("/api/explain", json={"assessment": assessment, "lang": lang}).json()
        assert body["generatedBy"] == "template"
        assert "12230" in body["text"] and "6E 826" in body["text"]
    assert client.post("/api/explain", json={"assessment": assessment, "lang": "fr"}).status_code == 400
    assert client.post("/api/explain", json={"assessment": {"legs": []}, "lang": "en"}).status_code == 400


@pytest.mark.parametrize(
    ("patch", "detail"),
    [
        ({"scheduledArr": ""}, "$.legs[0].scheduledArr: '' is not an ISO 8601 time"),
        ({"scheduledDep": "tomorrow"}, "$.legs[0].scheduledDep"),
        ({"scheduledArr": "2026-12-17T21:00:00+05:30"}, "scheduledArr must be after scheduledDep"),
    ],
)
def test_assess_rejects_bad_times(client: TestClient, patch: dict[str, str], detail: str) -> None:
    body = {"legs": [{**TRIP["legs"][0], **patch}]}
    r = client.post("/api/trip/assess", json=body)
    assert r.status_code == 400 and detail in r.json()["detail"]


def test_single_leg_without_any_fog_data_is_unknown(client: TestClient) -> None:
    leg = {
        "id": "x",
        "mode": "flight",
        "number": "QP 1",
        "from": "GOI",
        "to": "IXZ",
        "scheduledDep": "2026-12-18T09:00:00+05:30",
        "scheduledArr": "2026-12-18T12:00:00+05:30",
    }
    assert assess(client, {"legs": [leg]})["headline"]["verdict"] == "unknown"


def test_fog_source_freshness_follows_the_current_value(client: TestClient) -> None:
    delhi = client.get("/api/fog?airports=DEL").json()[0]
    assert delhi["source"]["freshness"] == "live"  # recorded report is 15 min old at the test clock
    assert delhi["runwayVisualRange"] == []


def test_cancelled_single_flight_is_risky(make_services: Callable[..., Services]) -> None:
    services = make_services()

    def cancelled(leg: Leg, now: object, lang: str = "en", client: str | None = None) -> LegStatus:
        return LegStatus(leg.id, "live", "cancelled", None, None, None, None)

    services.status = cancelled  # type: ignore[method-assign]
    body = assess(TestClient(create_app(lambda: services)), {"legs": [TRIP["legs"][1]]})
    assert body["headline"] == {"verdict": "risky", "text": "Risky: 6E 826 is cancelled."}
    assert any(r["rule"]["id"] == "flight-cancel-refund" and r["applies"] == "now" for r in body["rights"])


def test_what_if_delay_via_api(client: TestClient) -> None:
    base = assess(client, TRIP)
    th = base["connections"][0]["delayThresholds"]
    worse = assess(client, {**TRIP, "assumeDelayMinutes": {"leg-1": th["riskyAtMinutes"]}})
    assert worse["headline"]["verdict"] == "risky"
    assert client.post("/api/trip/assess", json={**TRIP, "assumeDelayMinutes": {"nope": 5}}).status_code == 400
    assert client.post("/api/trip/assess", json={**TRIP, "assumeDelayMinutes": {"leg-1": 2000}}).status_code == 400


def test_sources_leave_out_what_is_not_used(make_services: Callable[..., Services]) -> None:
    from fastapi.testclient import TestClient

    from foglink.api.app import create_app
    from foglink.engine.contract import SourceRef

    s = make_services()
    extra = [
        SourceRef("strands", "Strands", "https://x", "history"),
        SourceRef("vrs-standing-data", "VRS", "https://x", "history"),
    ]
    object.__setattr__(s.data, "sources", [*s.data.sources, *extra])
    ids = {x["id"] for x in TestClient(create_app(lambda: s)).get("/api/sources").json()}
    assert "strands" not in ids and "vrs-standing-data" not in ids and ids
