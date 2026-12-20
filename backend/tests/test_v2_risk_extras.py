"""Flight statements (fog at both ends, CAT III, fog days, airline fog-season record, rules), later trains for a
high-risk leg, and the one risk sentence in the spoken summary."""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from foglink.api.v2 import deps_for
from foglink.data import DataSet
from foglink.engine.timeutil import IST
from foglink.service import Services
from foglink.v2.assess import assess
from foglink.v2.flightfacts import flight_facts
from foglink.v2.model import Alternatives, FlightLegInput, Journey, TimeRange, TrainAlternative, TrainLegInput

sys.path.insert(0, str(Path(__file__).parent))
import test_v2_itinerary as itin

DATA_OUT = Path(__file__).resolve().parents[2] / "data" / "out"


@pytest.fixture(scope="module")
def real() -> DataSet:
    if not (DATA_OUT / "airports.json").exists():
        pytest.skip("data/out not present")
    return DataSet(DATA_OUT, Path(__file__).parent / "data")


def test_flight_facts_amritsar_to_delhi(real: DataSet) -> None:
    leg = FlightLegInput("l5", "6E 584", "ATQ", "DEL", "2027-01-17")
    facts = flight_facts(leg, real, [], "en")
    texts = [f.text for f in facts]
    assert "Delhi is on the official CAT III list: its runway is certified for landing in low visibility." in texts
    assert any(t.startswith("Fog below 550 m on 94 of 189 winter days at Delhi (10 Dec to 10 Feb") for t in texts)
    assert any("6E flights at Delhi were on time 65.4% in the fog months 2026-01 to 2026-02" in t for t in texts)
    rules = [f for f in facts if f.kind == "if-it-happens"]
    assert [f.ruleId for f in rules] == ["flight-delay-meals", "flight-delay-6h"]
    assert all(f.label for f in facts) and all(f.source is not None for f in facts if f.kind != "if-it-happens")


def test_flight_facts_agra_has_no_cat3_claim_beyond_the_source(real: DataSet) -> None:
    leg = FlightLegInput("l2", "6E 941", "BLR", "AGR", "2027-01-09")
    landing = [f for f in flight_facts(leg, real, [], "hi") if f.kind == "landing"]
    assert len(landing) == 1 and landing[0].airport == "AGR" and "CAT III" in landing[0].text
    en = [f.text for f in flight_facts(leg, real, [], "en") if f.kind == "landing"]
    assert en == [
        "Agra is not on the official CAT III (low-visibility landing) list; "
        "its exact landing category is not confirmed."
    ]


def test_spoken_summary_says_the_top_risk_as_a_count(make_services: Callable[..., Services]) -> None:
    a = itin._risk_run(make_services)
    assert "cancelled on 3 of its last 14 recorded runs" in a.spoken.en
    assert "पिछली 14 दर्ज यात्राओं में से 3 में रद्द हुई" in a.spoken.hi
    assert a.spoken.en.count("recorded runs") == 1  # at most one risk sentence


def test_high_cancellation_offers_three_later_trains(
    make_services: Callable[..., Services], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Any, ...]] = []

    def fake(
        rail: Any, origin: str, dest: str, day: Any, after: datetime, need: Any, leg_id: Any, client: Any
    ) -> Alternatives:
        calls.append((origin, dest, after))
        tr = TimeRange(
            "2027-01-09T21:00:00+05:30", "2027-01-09T21:00:00+05:30", "2027-01-09T21:10:00+05:30", "schedule"
        )
        return Alternatives(
            leg_id,
            [
                TrainAlternative(n, origin, dest, tr, tr, None, None, leg_id or "", "schedule", None)
                for n in ("11905", "12013", "14681", "12904", "12497")
            ],
            [],
            [],
        )

    import foglink.v2.service as service

    monkeypatch.setattr(service, "alternatives", fake)
    services = make_services(now=datetime(2027, 1, 8, 20, 0, tzinfo=IST), train_key="test-key")
    services.data.stations  # noqa: B018 - load before the journey
    legs = [leg for leg in itin.parse(itin.ITINERARY).legs if isinstance(leg, TrainLegInput) and leg.number == "11905"]
    assert isinstance(legs[0], TrainLegInput) and legs[0].scheduledDep == "2027-01-09T19:10:00+05:30"
    a = assess(Journey(list(legs), 30, "en"), deps_for(services, None))
    assert a.risks and a.risks[0].kind == "cancellation" and a.risks[0].level == "high"
    assert a.alternatives is not None
    assert [t.number for t in a.alternatives.trains] == ["12013", "14681", "12904"]  # not 11905 itself, at most 3
    assert calls and calls[0][:2] == ("AGC", "CDG")


def test_arrival_airport_fog_hour_is_found() -> None:
    from types import SimpleNamespace

    from foglink.engine.contract import FogPoint
    from foglink.engine.timeutil import parse_iso
    from foglink.v2.assess import _airport_fog_kind

    af = SimpleNamespace(
        timeline=[
            FogPoint("2027-01-09T13:00:00+05:30", 300, "fog", "forecast"),
            FogPoint("2027-01-09T14:00:00+05:30", 4000, "clear", "forecast"),
        ]
    )
    assert _airport_fog_kind(af, parse_iso("2027-01-09T13:45:00+05:30")) == "forecast"  # type: ignore[arg-type]
    assert _airport_fog_kind(af, parse_iso("2027-01-09T14:10:00+05:30")) is None  # type: ignore[arg-type]
    assert _airport_fog_kind(None, parse_iso("2027-01-09T13:45:00+05:30")) is None
