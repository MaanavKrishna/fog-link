"""Cold-start work: the station list loads fast and equal to the generic decoder, independent RailRadar reads run
side by side, and the keep-warm event makes no outside call."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from foglink.adapters.http import make_client
from foglink.adapters.railradar_v2 import RailRadarData
from foglink.data import DataSet, _station
from foglink.engine.contract import Station
from foglink.engine.decode import from_json
from foglink.service import Services
from foglink.store.local import SqliteStore

DATA = Path(__file__).resolve().parents[2] / "data" / "out" / "stations.json"


@pytest.mark.skipif(not DATA.exists(), reason="stations.json not in the repository")
def test_fast_station_load_equals_the_decoder() -> None:
    rows = json.loads(DATA.read_text())
    started = time.perf_counter()
    fast = [_station(r) for r in rows]
    took = time.perf_counter() - started
    assert fast == from_json(list[Station], rows)
    assert took < 0.3  # about 0.03 s locally; the generic decoder took about 0.8 s


def test_prefetch_runs_reads_side_by_side(tmp_path: Any) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        time.sleep(0.4)
        return httpx.Response(200, json={"success": True, "data": {"path": request.url.path}})

    store = SqliteStore(tmp_path / "s.db")
    rail = RailRadarData(make_client(httpx.MockTransport(slow)), store, "key")
    started = time.perf_counter()
    rail.prefetch([rail.schedule_read("12230"), rail.delay_read("12230")])
    assert time.perf_counter() - started < 0.7  # two 0.4 s reads, not 0.8 s one after the other
    schedule, _ = rail.schedule("12230")
    delay, _ = rail.delay_history("12230")
    assert schedule == {"path": "/v1/trains/12230"} and delay == {"path": "/v1/trains/12230/delay"}
    assert rail.budget.spent() == 2  # counted once each, served from the cache afterwards


def test_keep_warm_makes_no_outside_call(make_services: Callable[..., Services], transport: Any) -> None:
    from foglink.api import lambda_handler

    services = make_services(train_key="test-key")
    lambda_handler.app.state.services = lambda: services
    result = lambda_handler.handler({"foglink-warm": True}, None)
    assert result["warm"] is True and result["stations"] == len(services.data.stations)
    assert transport.requests == []


def test_dataset_is_a_dataset() -> None:
    assert DataSet.__dataclass_fields__  # the fast loader lives on the same class the app uses
