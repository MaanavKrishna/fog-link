"""Airport weather: the job keeps a stored copy for every airport; requests read it and never wait on the source."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from foglink.adapters.aviationweather import NAMESPACE, REFRESH_BATCH, REQUEST_TIMEOUT, AviationWeather
from foglink.adapters.http import make_client
from foglink.store.local import SqliteStore


class Upstream:
    def __init__(self, fail: bool = False) -> None:
        self.seen: list[httpx.Request] = []
        self.fail = fail

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.fail:
            return httpx.Response(503)
        ids = request.url.params["ids"].split(",")
        if request.url.path.endswith("/metar"):
            obs = int(datetime(2026, 12, 19, 0, 0, tzinfo=UTC).timestamp())
            return httpx.Response(
                200, json=[{"icaoId": i, "rawOb": f"METAR {i} 190000Z 0300 FG", "obsTime": obs} for i in ids]
            )
        return httpx.Response(
            200, json=[{"icaoId": i, "rawTAF": f"TAF {i}", "issueTime": "2026-12-18T23:00:00Z"} for i in ids]
        )


def _weather(tmp_path: Any, upstream: Upstream, store: SqliteStore | None = None) -> AviationWeather:
    return AviationWeather(make_client(httpx.MockTransport(upstream)), store or SqliteStore(tmp_path / "s.db"))


ICAOS = [f"V{n:03d}" for n in range(91)]


def test_job_batches_every_airport(tmp_path: Any) -> None:
    up = Upstream()
    counts = _weather(tmp_path, up).refresh_all(ICAOS)
    assert counts == {"airports": 91, "batches": 3, "requests": 6, "ok": 91, "failed": 0}
    assert len(up.seen) == 6 and all(len(r.url.params["ids"].split(",")) <= REFRESH_BATCH for r in up.seen)


def test_request_path_makes_no_call_when_warm(tmp_path: Any) -> None:
    store = SqliteStore(tmp_path / "s.db")
    _weather(tmp_path, Upstream(), store).refresh_all(ICAOS)
    later = Upstream()
    raw = _weather(tmp_path, later, store).fetch(["V001", "V050"])
    assert later.seen == [] and raw.observations["V001"].startswith("METAR V001")


def test_stale_copy_is_served_with_its_own_times(tmp_path: Any) -> None:
    store = SqliteStore(tmp_path / "s.db")
    old = (datetime.now(UTC) - timedelta(minutes=45)).isoformat(timespec="seconds")
    store.put(NAMESPACE, "VIDP", {"obs": "METAR VIDP 182300Z 0200 FG", "fc": None, "fetchedAt": old}, 3600)
    up = Upstream()
    raw = _weather(tmp_path, up, store).fetch(["VIDP"])
    assert up.seen == [] and raw.fetchedAt == old and "182300Z" in raw.observations["VIDP"]


def test_failed_refresh_keeps_the_good_copy(tmp_path: Any) -> None:
    store = SqliteStore(tmp_path / "s.db")
    _weather(tmp_path, Upstream(), store).refresh_all(["VIDP"])
    counts = _weather(tmp_path, Upstream(fail=True), store).refresh_all(["VIDP"])
    assert counts["ok"] == 1  # the stored copy stays
    assert store.get(NAMESPACE, "VIDP")["obs"].startswith("METAR VIDP")  # type: ignore[index]


def test_empty_store_fetches_with_a_short_timeout(tmp_path: Any) -> None:
    up = Upstream()
    _weather(tmp_path, up).fetch(["VILK"])
    assert len(up.seen) == 2
    for r in up.seen:
        assert r.extensions["timeout"]["read"] == REQUEST_TIMEOUT
