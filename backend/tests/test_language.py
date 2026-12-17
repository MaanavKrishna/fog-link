"""Hindi output: every sentence the API writes comes from templates, so a Hindi request gets Hindi throughout."""

import re
from collections.abc import Callable
from datetime import date

import pytest
from conftest import RECORDED_AT
from fastapi.testclient import TestClient
from test_api import TRIP

from foglink.api.app import create_app
from foglink.data import DataSet
from foglink.engine.examples import build_examples
from foglink.engine.text import _T, missing_translations, t
from foglink.service import Services

DEVANAGARI = re.compile(r"[ऀ-ॿ]")


@pytest.fixture
def client(make_services: Callable[..., Services]) -> TestClient:
    services = make_services(now=RECORDED_AT)
    return TestClient(create_app(lambda: services))


def test_every_template_has_hindi_and_the_same_placeholders() -> None:
    assert missing_translations() == []
    for key, versions in _T.items():
        if versions["en"]:
            fields = set(re.findall(r"{(\w+)}", versions["en"]))
            assert fields == set(re.findall(r"{(\w+)}", versions["hi"])), key


def test_hindi_keeps_numbers_identical() -> None:
    en = t("en", "conn.tight", buffer=180, needed=150, spare=30, margin=45)
    hi = t("hi", "conn.tight", buffer=180, needed=150, spare=30, margin=45)
    assert re.findall(r"\d+", en) == re.findall(r"\d+", hi)


def sentences(body: dict) -> list[str]:  # type: ignore[type-arg]
    out = [body["headline"]["text"]]
    for e in body["exposures"]:
        out += e["exposure"]["reasons"]
    for c in body["connections"]:
        out += c["arithmetic"]
    for a in body["actions"]:
        out += [a["title"], a["detail"]]
    out += [s["note"] for s in body["statuses"] if s.get("note")]
    out += [a["text"] for a in body["assumptions"]]
    return out


def test_trip_in_hindi_has_no_english_sentence(client: TestClient) -> None:
    body = client.post("/api/trip/assess", json={**TRIP, "lang": "hi"}).json()
    for sentence in sentences(body):
        assert DEVANAGARI.search(sentence), sentence
    assert body["headline"]["text"] == "समय कम: 12230 सिर्फ़ 30 मिनट देर से चले तो 6E 826 ख़तरे में आ जाएगी।"
    english = client.post("/api/trip/assess", json=TRIP).json()
    assert english["headline"]["verdict"] == body["headline"]["verdict"]  # language never changes a verdict
    assert [c["bufferMinutes"] for c in english["connections"]] == [c["bufferMinutes"] for c in body["connections"]]
    assert [e["exposure"]["score"] for e in english["exposures"]] == [e["exposure"]["score"] for e in body["exposures"]]


def test_rule_text_uses_the_data_files_hindi_when_present(client: TestClient, dataset: DataSet) -> None:
    rules = client.get("/api/rules?lang=hi").json()
    for shown, original in zip(rules, dataset.rules, strict=True):
        assert shown["quote"] == original.quote  # source wording is never translated
        if original.hi is not None:
            assert shown["situation"] == original.hi.situation
        else:
            assert shown["situation"] == original.situation


def test_assumptions_are_stated(client: TestClient) -> None:
    body = client.post("/api/trip/assess", json=TRIP).json()
    assert [(a["id"], a["minutes"]) for a in body["assumptions"]] == [
        ("tight-margin", 45),
        ("transfer:leg-1:leg-2", 150),
    ]
    override = client.post("/api/trip/assess", json={**TRIP, "transferMinutes": 100}).json()
    assert override["assumptions"][1]["minutes"] == 100


def test_air_india_express_borrowing_is_said(client: TestClient) -> None:
    options = client.get("/api/plan?from=DEL&to=BLR&date=2026-12-21").json()
    ix = [o for o in options if o["flight"]["airline"] == "IX"]
    if not ix:
        pytest.skip("no Air India Express flight in the stand-in schedule for that day")
    assert any("Air India Express has no figure of its own" in r for r in ix[0]["exposure"]["reasons"])
    for o in options:
        assert (
            "On-time record" in o["exposure"]["reasons"][-1]
            or "No DGCA on-time figure" in o["exposure"]["reasons"][-1]
            or "group figure" in o["exposure"]["reasons"][-1]
        )


@pytest.mark.parametrize("lang", ["en", "hi"])
def test_pulse_and_plan_take_lang(client: TestClient, lang: str) -> None:
    pulse = client.get(f"/api/pulse?airport=DEL&lang={lang}").json()
    assert bool(DEVANAGARI.search(pulse["note"])) == (lang == "hi")
    assert client.get("/api/plan?from=DEL&to=BLR&date=2026-12-21&lang=xx").status_code == 400


def test_examples_use_real_schedule_rows(dataset: DataSet) -> None:
    trips = build_examples(dataset.schedule, date(2026, 12, 21))
    assert trips, "the stand-in schedule has Delhi to Bengaluru morning flights on 21 Dec 2026"
    rows = {(f.flightNo, f.origin, f.depIST) for f in dataset.schedule}
    for trip in trips:
        for leg in trip.legs:
            if leg.id in trip.illustrativeLegIds:
                assert leg.mode == "train"
                continue
            assert (leg.number, leg.from_, leg.scheduledDep[11:16]) in rows
    first = trips[0]
    assert first.illustrativeLegIds == ["leg-1"] and "illustrative" in first.notes[0]


def test_examples_endpoint(client: TestClient) -> None:
    body = client.get("/api/examples?lang=hi").json()
    assert all(DEVANAGARI.search(trip["title"]) for trip in body)


def test_ticket_notes_in_hindi(client: TestClient) -> None:
    body = client.post("/api/ticket/parse", json={"text": "hello", "lang": "hi"}).json()
    assert body["notes"] == ["संदेश में कोई ट्रेन या फ़्लाइट नंबर नहीं मिला।"]
