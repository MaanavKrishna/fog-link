"""Flight legs are named from the airport table, train legs from the station list, even where the codes collide
(MAA is Chennai airport and Maval station, AGR Agra airport and Amargarh station)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from foglink.data import DataSet
from foglink.v2.airport_names import airport_city
from foglink.v2.assess import _label, namer

ROOT = Path(__file__).resolve().parents[2]
DATA_OUT = ROOT / "data" / "out"


@pytest.fixture(scope="module")
def real() -> DataSet:
    if not (DATA_OUT / "airports.json").exists() or not (DATA_OUT / "stations.json").exists():
        pytest.skip("data/out not present")
    return DataSet(DATA_OUT, Path(__file__).parent / "data")


def _names(data: DataSet) -> Any:
    return namer(SimpleNamespace(data=data), {})  # type: ignore[arg-type]


def test_there_are_colliding_codes(real: DataSet) -> None:
    assert {"MAA", "AGR", "LKO", "BOM"} <= set(real.airports) & set(real.stations)


@pytest.mark.parametrize("lang", ["en", "hi"])
def test_every_colliding_code_named_by_mode(real: DataSet, lang: str) -> None:
    name = _names(real)
    for code in sorted(set(real.airports) & set(real.stations)):
        airport, station = real.airports[code], real.stations[code]
        city = airport_city(code, airport.city, lang)  # type: ignore[arg-type]
        assert name(code, lang, "flight") == city, code
        expected_station = station.nameHi if lang == "hi" and station.nameHi else station.name
        assert name(code, lang, "train") == expected_station, code


def test_unknown_codes_never_borrow_the_other_table(real: DataSet) -> None:
    name = _names(real)
    only_station = next(c for c in sorted(real.stations) if c not in real.airports and len(c) == 3)
    only_airport = next(c for c in sorted(real.airports) if c not in real.stations)
    assert name(only_station, "en", "flight") == only_station
    assert name(only_airport, "en", "train") == only_airport


def test_itinerary_flight_labels_use_cities(real: DataSet) -> None:
    from foglink.v2.model import FlightLegInput, TrainLegInput

    name = _names(real)
    f1 = FlightLegInput("a", "6E 6815", "MAA", "BLR", "2027-01-09")
    f2 = FlightLegInput("b", "6E 941", "BLR", "AGR", "2027-01-09")
    tr = TrainLegInput("c", "11905", "AGC", "CDG", "2027-01-09")
    assert _label(f1, "en", name, {}) == "6E 6815 (Chennai to Bengaluru)"
    assert _label(f2, "en", name, {}) == "6E 941 (Bengaluru to Agra)"
    assert "Maval" not in _label(f1, "hi", name, {}) and "Amargarh" not in _label(f2, "hi", name, {})
    assert _label(tr, "en", name, {}) == "11905 (Agra Cantonment to Chandigarh Railway Station)"
