"""Search must never spend the assessment allowance: stations from our own data, trains from what we know."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from foglink.adapters.http import make_client
from foglink.adapters.railradar_v2 import RailRadarData
from foglink.data import _station
from foglink.service import Services
from foglink.store.local import SqliteStore
from foglink.v2 import search
from foglink.v2.stations import aliases_from

DATA = Path(__file__).resolve().parents[2] / "data" / "out"


@pytest.fixture(scope="module")
def index() -> search.StationIndex:
    if not (DATA / "stations.json").exists():
        pytest.skip("stations.json not in the repository")
    stations = {r["code"]: _station(r) for r in json.loads((DATA / "stations.json").read_text())}
    raw = (
        json.loads((DATA / "station_code_aliases.json").read_text())
        if (DATA / "station_code_aliases.json").exists()
        else None
    )
    return search.StationIndex(stations, aliases_from(raw))


def test_station_search_is_local_fast_and_ranked(index: search.StationIndex) -> None:
    started = time.perf_counter()
    for q in ("NDLS", "lucknow", "लखनऊ", "kanpur", "pat", "ALD", "MGS", "howrah", "nizam"):
        index.search(q)
    assert (time.perf_counter() - started) / 9 < 0.05  # under 50 ms a search
    assert index.search("NDLS")[0].code == "NDLS"  # exact code first
    assert index.search("ALD")[0].code in ("ALD", "PRYJ")
    assert index.search("MGS")[0].code == "DDU"  # an old code finds its current station
    top = [h.code for h in index.search("lucknow")[:3]]
    assert "LKO" in top and "LJN" in top
    hi = index.search("लखनऊ")
    assert hi and all(h.name.isascii() for h in hi) and any(h.nameHi and "लखनऊ" in h.nameHi for h in hi)
    assert index.search("zzzzqq") == []


def test_train_search_uses_what_we_know_then_its_own_allowance(tmp_path: Any) -> None:
    calls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": [{"number": "12003", "name": "Lucknow Shatabdi", "source": "LJN", "dest": "NDLS"}],
            },
        )

    store = SqliteStore(tmp_path / "s.db")
    rail = RailRadarData(make_client(httpx.MockTransport(answer)), store, "key")
    search.remember_trains(store, [{"number": "12230", "name": "Lucknow Mail", "from": "NDLS", "to": "LKO"}])
    assert [h.number for h in search.search_trains(rail, store, "lucknow", "visitor")] == ["12230"]
    assert search.search_trains(rail, store, "1223", "visitor")[0].number == "12230"
    assert calls == []  # partial queries and known trains never call
    found = search.search_trains(rail, store, "12003", "visitor")
    assert found[0].name == "Lucknow Shatabdi" and calls == ["/v1/lookup/search/trains"]
    search.search_trains(rail, store, "12003", "visitor")  # now known: no second call
    assert len(calls) == 1
    # The assessment allowance is untouched; the search allowance counted one.
    assert rail.budget.usage()["day"]["used"] == 0
    assert store.get("budget", f"railradar-search:{datetime.now(UTC):%Y-%m-%d}") == 1
    for n in ("11111", "22222", "33333", "44444"):
        search.search_trains(rail, store, n, "visitor")
    assert len(calls) == 1 + search.SEARCH_PER_CLIENT - 1  # the visitor's small search share then stops
    assert rail.budget.usage()["day"]["used"] == 0


def test_typing_cannot_block_an_assessment(make_services: Callable[..., Services]) -> None:
    from fastapi.testclient import TestClient

    from foglink.api.app import create_app

    s = make_services(train_key="test-key")
    client = TestClient(create_app(lambda: s))
    for q in ("lu", "luc", "luck", "luckn", "luckno", "lucknow") * 5:
        assert client.get(f"/api/v2/search/stations?q={q}").status_code == 200
    assert s.store.get("budget", f"railradar:{datetime.now(UTC):%Y-%m-%d}") is None


def test_board_has_full_iso_times(make_services: Callable[..., Services]) -> None:
    from fastapi.testclient import TestClient

    from foglink.api.app import create_app

    s = make_services(now=datetime(2026, 12, 19, 0, 15, tzinfo=UTC), train_key="test-key")
    board = TestClient(create_app(lambda: s)).get("/api/v2/stations/LKO/board?hours=8").json()
    first = next(t for t in board["trains"] if t["number"] == "20963")  # left its source on 17 Dec, day 2 here
    assert first["scheduledArr"] == "23:35" and first["scheduledArrAt"] == "2026-12-18T23:35:00+05:30"
    assert first["scheduledDepAt"] == "2026-12-18T23:45:00+05:30"


def test_slow_requests_log_their_stages(
    make_services: Callable[..., Services], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    from fastapi.testclient import TestClient

    from foglink import timing
    from foglink.api.app import create_app

    monkeypatch.setattr(timing, "SLOW_SECONDS", 0.0)  # every request counts as slow here
    s = make_services(now=datetime(2026, 12, 19, 0, 15, tzinfo=UTC), train_key="test-key")
    client = TestClient(create_app(lambda: s))
    body = {
        "journey": {
            "legs": [{"kind": "train", "id": "l1", "number": "12230", "from": "MB", "to": "LKO", "date": "2026-12-19"}],
            "homeToFirstMinutes": 30,
            "lang": "en",
        }
    }
    with caplog.at_level(logging.INFO, "foglink.api"):
        client.post("/api/v2/assess", json=body)
    lines = [json.loads(r.getMessage()) for r in caplog.records if r.getMessage().startswith('{"slow"')]
    assert lines and lines[-1]["slow"] == "/api/v2/assess"
    names = [name for name, _ in lines[-1]["stages"]]
    assert any(n.startswith("call api.railradar.in/v1/trains/12230") for n in names)
    assert not any("?" in n for n in names)  # no query strings (no data) in the log


def test_old_code_returns_only_its_current_station(index: search.StationIndex) -> None:
    hits = index.search("ALD")
    assert [h.code for h in hits] == ["PRYJ"] and hits[0].note == "ALD is now PRYJ"
    assert [h.code for h in index.search("MGS")] == ["DDU"]


def test_old_code_note_in_hindi(index: search.StationIndex) -> None:
    (hit,) = index.search("ALD", "hi")
    assert hit.note == "ALD अब PRYJ है" and hit.name == "Prayagraj Junction"
