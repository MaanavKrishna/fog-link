"""The right station of the right city: a suggestion when the asked station is not on the train's route but a
station of the same city is, and parsed text fitted to the train's real stops."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from foglink.api.v2 import deps_for, rail_for
from foglink.data import _station
from foglink.engine.contract import Station
from foglink.engine.timeutil import IST
from foglink.service import Services
from foglink.v2 import service as v2
from foglink.v2.assess import assess
from foglink.v2.model import Journey, TrainLegInput
from foglink.v2.parse import parse_text
from foglink.v2.stations import nearby_on_route

DATA = Path(__file__).resolve().parents[2] / "data" / "out" / "stations.json"
REC = Path(__file__).parent / "recorded" / "api.railradar.in" / "v1" / "trains"
pytestmark = pytest.mark.skipif(not DATA.exists(), reason="stations.json not in the repository")
PAIRS = [
    ("LKO", "LJN"),
    ("NDLS", "DLI"),
    ("NDLS", "NZM"),
    ("NDLS", "ANVT"),
    ("HWH", "KOAA"),
    ("HWH", "SDAH"),
    ("PNBE", "RJPB"),
    ("PNBE", "PPTA"),
    ("CNB", "CPA"),
]


@pytest.fixture(scope="module")
def stations() -> dict[str, Station]:
    return {r["code"]: _station(r) for r in json.loads(DATA.read_text())}


@pytest.mark.parametrize(("asked", "used"), PAIRS + [(b, a) for a, b in PAIRS])
def test_same_city_station_is_found(stations: dict[str, Station], asked: str, used: str) -> None:
    far = stations["AGC"]  # Agra: on the route, not in the city
    route = [(used, stations[used].lat, stations[used].lon), ("AGC", far.lat, far.lon)]
    assert nearby_on_route(asked, route, stations) == used


def test_other_city_is_never_suggested(stations: dict[str, Station]) -> None:
    route = [("CNB", stations["CNB"].lat, stations["CNB"].lon)]
    assert nearby_on_route("LKO", route, stations) is None


@pytest.fixture
def services(make_services: Callable[..., Services], stations: dict[str, Station]) -> Services:
    s = make_services(now=datetime(2026, 12, 19, 0, 15, tzinfo=IST), train_key="test-key")
    object.__setattr__(s.data, "stations", stations)
    return s


def test_assess_suggests_the_station_the_train_uses(services: Services) -> None:
    # Lucknow Mail 12230 runs New Delhi -> Lucknow Charbagh; asked from Delhi Junction to Lucknow Junction.
    a = assess(Journey([TrainLegInput("l1", "12230", "DLI", "LJN", "2026-12-19")], 30, "en"), deps_for(services, None))
    problem = a.legs[0].problem
    assert a.recommendedMove.kind == "cannot-assess" and problem is not None
    assert problem.reasonCode == "station-not-on-route"
    assert problem.suggestedStation is not None and problem.suggestedStation.code == "NDLS"
    assert problem.suggestedStation.role == "from" and problem.suggestedStation.name == "New Delhi"
    assert [(s.code, s.role) for s in problem.suggestedStations or []] == [("NDLS", "from"), ("LKO", "to")]
    assert "leaves from New Delhi, not Delhi Junction. Use New Delhi?" in problem.text
    assert "arrives at Lucknow Charbagh, not Lucknow Junction" in problem.text
    assert "DLI" not in problem.text and "LJN" not in problem.text  # names, not codes
    hi = assess(Journey([TrainLegInput("l1", "12230", "DLI", "LJN", "2026-12-19")], 30, "hi"), deps_for(services, None))
    assert hi.legs[0].problem is not None and "लें?" in hi.legs[0].problem.text


def test_parse_fits_a_city_to_the_train_stops(services: Services) -> None:
    schedule = json.loads((REC / "12230.json").read_text())["data"]
    services.store.put("rr-schedule", "12230", {"value": schedule, "fetchedAt": "x"}, 3600)
    stations = services.data.stations
    r = parse_text(
        "Train 12230 from Delhi Junction to Lucknow Junction on 19 Dec",
        date(2026, 12, 19),
        stations,
        services.data.airports,
    )
    r = v2.fit_to_schedule(r, rail_for(services), stations, "en")
    leg = r.legs[0]
    assert isinstance(leg, TrainLegInput) and (leg.from_, leg.to) == ("NDLS", "LKO")
    # The names change with the codes, in both languages.
    assert (leg.fromName, leg.toName) == ("New Delhi", "Lucknow Charbagh")
    assert leg.toNameHi == stations["LKO"].nameHi and leg.fromNameHi == stations["NDLS"].nameHi
    assert any("changed to Lucknow Charbagh, where train 12230 stops" in n for n in r.notes)
    assert not [x for x in services.store.get("budget", "railradar:x") or []]  # no call, no budget


def test_fit_without_a_cached_schedule_changes_nothing(services: Services, transport: Any) -> None:
    stations = services.data.stations
    r = parse_text("Train 12230 DLI to LJN 19 Dec", date(2026, 12, 19), stations, services.data.airports)
    before = [(getattr(x, "from_", None), getattr(x, "to", None)) for x in r.legs]
    r = v2.fit_to_schedule(r, rail_for(services), stations, "en")
    assert [(getattr(x, "from_", None), getattr(x, "to", None)) for x in r.legs] == before
    assert not [q for q in transport.requests if q.url.host == "api.railradar.in"]


def test_parse_sets_hindi_names(services: Services) -> None:
    stations = services.data.stations
    r = parse_text("Train 12230 NDLS to LKO 19 Dec", date(2026, 12, 19), stations, services.data.airports)
    leg = r.legs[0]
    assert isinstance(leg, TrainLegInput) and leg.fromNameHi == stations["NDLS"].nameHi


def test_renamed_code_drops_a_stale_name() -> None:
    body = {
        "journey": {
            "legs": [
                {
                    "kind": "train",
                    "id": "l1",
                    "number": "12302",
                    "from": "MGS",
                    "fromName": "Mughal Sarai",
                    "to": "NDLS",
                    "date": "2026-12-20",
                }
            ],
            "homeToFirstMinutes": 30,
            "lang": "en",
        }
    }
    j = v2.journey_from_body(body, date(2026, 12, 19), {"MGS": "DDU"})
    leg = j.legs[0]
    assert isinstance(leg, TrainLegInput) and leg.from_ == "DDU" and leg.fromName is None
