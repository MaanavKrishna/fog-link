"""Coherence and language of what the v2 API says: official forecast over odds, airport sentence parts, Hindi for
every sentence, and a plain error when the AWS SDK is missing locally."""

from __future__ import annotations

import importlib
import json
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from foglink.adapters.aws_media import Media, MediaError
from foglink.engine.contract import SourceRef
from foglink.engine.timeutil import IST
from foglink.service import Services
from foglink.store.local import SqliteStore
from foglink.v2 import fogprob, track
from foglink.v2.model import AirportRef, FogProbability, ForecastFog, LiveFog, RouteFogStop, TimeRange
from foglink.v2.routefog import describe, supersede
from foglink.v2.text import _T

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
SRC = SourceRef("x", "x", "https://example.invalid", "history")
DATA = Path(__file__).resolve().parents[2] / "data" / "out"


def _stop(method: str, live: LiveFog | None = None, forecast: ForecastFog | None = None) -> RouteFogStop:
    when = "2026-12-19T07:30:00+05:30"
    p = FogProbability("2026-12-19T07:00:00+05:30", 0.21, "climatology", "history", None, None, "", "about 2", SRC)
    return RouteFogStop(
        code="LKO",
        legId="l1",
        passAt=TimeRange(when, when, when, "estimate"),
        airport=AirportRef("PGH", "VIPT", "Pantnagar Airport", "Pantnagar"),
        distanceKm=73.4,
        reportsEvery="patchy",
        live=live,
        forecast=forecast,
        historicalPctBelow550=21.0,
        method=method,  # type: ignore[arg-type]
        caveats=["airport-reports-rarely"],
        sources=[],
        fogProbability=p,
    )


def test_official_forecast_supersedes_the_odds() -> None:
    thick = supersede(_stop("forecast", forecast=ForecastFog(100, "dense", "2026-12-19T07:00:00+05:30")), "en")
    assert thick.fogProbability is not None and thick.fogProbability.supersededBy == "forecast"
    assert "official forecast" in thick.fogProbability.text and "100 m" in thick.fogProbability.text
    hi = supersede(_stop("forecast", forecast=ForecastFog(100, "dense", "2026-12-19T07:00:00+05:30")), "hi")
    assert hi.fogProbability is not None and DEVANAGARI.search(hi.fogProbability.text)
    reported = supersede(_stop("live", live=LiveFog(150, "dense", "2026-12-19T07:00:00+05:30")), "en")
    assert reported.fogProbability is not None and reported.fogProbability.supersededBy == "live"
    # Mist (550 m or more) does not contradict the odds; neither does a climatology-only stop.
    mist = supersede(_stop("forecast", forecast=ForecastFog(800, "mist", "2026-12-19T07:00:00+05:30")), "en")
    assert mist.fogProbability is not None and mist.fogProbability.supersededBy is None
    clim = supersede(_stop("climatology"), "en")
    assert clim.fogProbability is not None and clim.fogProbability.supersededBy is None


@pytest.mark.parametrize("lang", ["en", "hi"])
def test_airport_sentence_parts(lang: str) -> None:
    stop = describe(_stop("climatology"), lang)  # type: ignore[arg-type]
    city = "Pantnagar" if lang == "en" else "पंतनगर"  # Hindi sentences use the Hindi city name
    assert stop.airportText is not None and city in stop.airportText and "73" in stop.airportText
    assert "Pantnagar" not in stop.airportText or lang == "en"
    assert "Airport airport" not in stop.airportText and stop.airportText.rstrip().endswith(
        "." if lang == "en" else "।"
    )
    assert stop.caveatTexts and len(stop.caveatTexts) == len(stop.caveats)
    assert all(t.rstrip().endswith("." if lang == "en" else "।") for t in stop.caveatTexts)
    if lang == "hi":
        assert all(DEVANAGARI.search(t) for t in [stop.airportText, *stop.caveatTexts])


def test_every_v2_template_has_both_languages_with_the_same_placeholders() -> None:
    for key, by_lang in _T.items():
        assert set(by_lang) == {"en", "hi"}, key
        en, hi = (set(re.findall(r"{(\w+)}", by_lang[x])) for x in ("en", "hi"))
        assert en == hi, key
        assert DEVANAGARI.search(by_lang["hi"]), key
    for key, by_lang in fogprob.FP_TEXT.items():
        assert set(by_lang) == {"en", "hi"} and DEVANAGARI.search(by_lang["hi"]), key


def test_train_track_record_note_in_hindi(tmp_path: Any) -> None:
    store = SqliteStore(tmp_path / "t.db")
    assert DEVANAGARI.search(track.summary(store, datetime(2026, 12, 19, tzinfo=IST), "hi").note)


@pytest.mark.skipif(not (DATA / "fog_model.json").exists(), reason="fog_model.json not shipped")
def test_model_card_and_probability_reasons_in_hindi(tmp_path: Any) -> None:
    model = fogprob.FogModel.load(json.loads((DATA / "fog_model.json").read_text()))
    store = SqliteStore(tmp_path / "s.db")
    now = datetime(2026, 12, 19, 12, 0, tzinfo=IST)
    card = fogprob.card(model, store, now, "hi")
    assert card is not None and card.selectionNoteShort and DEVANAGARI.search(card.selectionNoteShort)
    assert all(DEVANAGARI.search(a.reason) for a in card.airports)
    assert card.history and all(DEVANAGARI.search(h.note) for h in card.history)
    p = fogprob.probability(model, store, "VIDP", datetime(2026, 12, 20, 6, tzinfo=IST), now, "hi")
    assert p is not None and DEVANAGARI.search(p.reason) and DEVANAGARI.search(p.text)


@pytest.mark.skipif(not (DATA / "track_record_fog.json").exists(), reason="track_record_fog.json not shipped")
def test_fog_track_record_sentences_in_hindi() -> None:
    raw = json.loads((DATA / "track_record_fog.json").read_text())
    out = fogprob.fog_track_record(raw, None, "hi")
    assert out is not None and DEVANAGARI.search(out["note"])
    vidp = out["byAirport"]["VIDP"]["summary"]
    assert isinstance(vidp["skill"], str)  # the data's sentence, untouched
    assert DEVANAGARI.search(vidp["skillText"]) and re.search(r"\d", vidp["skillText"])
    viar = out["byAirport"]["VIAR"]
    assert DEVANAGARI.search(viar["summary"]["skillText"]) and DEVANAGARI.search(
        viar["summary"]["productMethodReasonText"]
    )
    assert all(DEVANAGARI.search(m["outcomeText"]) for m in viar["mornings"])
    en = fogprob.fog_track_record(raw, None, "en")
    assert en is not None and en["byAirport"]["VIDP"]["summary"]["skillText"].startswith("Too few fog mornings")


def test_missing_aws_sdk_says_so(monkeypatch: pytest.MonkeyPatch, make_services: Callable[..., Services]) -> None:
    real = importlib.import_module

    def no_boto3(name: str, *args: Any) -> Any:
        if name == "boto3":
            raise ModuleNotFoundError("No module named 'boto3'")
        return real(name, *args)

    monkeypatch.setattr(importlib, "import_module", no_boto3)
    media = Media(bucket=None, local_dir=None)
    with pytest.raises(MediaError, match="boto3"):
        media.speak("Leave home by 01:12.", "en")
    with pytest.raises(MediaError, match="not installed"):
        media.read_document(b"%PDF", "application/pdf")


@pytest.mark.skipif(not (DATA / "airports.json").exists(), reason="airports.json not in the repository")
def test_every_airport_has_a_hindi_city_name() -> None:
    from foglink.v2.airport_names import CITY_HI

    airports = json.loads((DATA / "airports.json").read_text())
    missing = [a["iata"] for a in airports if a["iata"] not in CITY_HI]
    assert missing == []
