from datetime import UTC, datetime, timedelta

import httpx

from foglink.adapters.aviationweather import AviationWeather, read_history, record_history
from foglink.adapters.http import USER_AGENT, make_client
from foglink.store.local import SqliteStore

NOW = datetime(2026, 12, 18, 18, 0, tzinfo=UTC)


def rows_at(*hours_ago: int) -> list[dict]:
    out = []
    for h in hours_ago:
        t = NOW - timedelta(hours=h)
        out.append({"icaoId": "VIDP", "obsTime": int(t.timestamp()), "rawOb": f"METAR VIDP {t:%d%H%M}Z 0800 BR"})
    return out


def weather_returning(rows: list[dict], seen: list[httpx.Request]) -> AviationWeather:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=rows)

    return AviationWeather(make_client(httpx.MockTransport(handle)), SqliteStore(":memory:"))


def test_history_is_fetched_once_an_hour_and_kept_oldest_first():
    seen: list[httpx.Request] = []
    weather = weather_returning(rows_at(0, 1, 25), seen)
    assert record_history(weather, ["vidp"], NOW) == ["VIDP"]
    assert record_history(weather, ["VIDP"], NOW) == []  # inside the hour: no second call
    assert len(seen) == 1
    assert seen[0].url.params["hours"] == "26"
    assert seen[0].headers["User-Agent"] == USER_AGENT
    history = read_history(weather._store, "VIDP")
    times = [t for t, _ in history.reports]
    assert times == sorted(times) and len(times) == 3
    assert history.refreshedAt == "2026-12-18T18:00:00+00:00"


def test_history_merges_and_drops_reports_older_than_30_hours():
    seen: list[httpx.Request] = []
    weather = weather_returning(rows_at(31, 2), seen)
    record_history(weather, ["VIDP"], NOW - timedelta(hours=5))
    weather_later = AviationWeather(
        make_client(httpx.MockTransport(lambda r: httpx.Response(200, json=rows_at(0, 2)))), weather._store
    )
    record_history(weather_later, ["VIDP"], NOW, force=True)
    hours_ago = [round((NOW.timestamp() - t) / 3600) for t, _ in read_history(weather._store, "VIDP").reports]
    assert hours_ago == [2, 0]  # the 31-hour-old report was kept at the first refresh, dropped at the second
