"""aviationweather.gov (NOAA/NWS Aviation Weather Center): latest reports and forecasts. No key.

Each airport's report and forecast are cached for 300 s, so no airport is asked for more than once per endpoint
every 5 minutes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from foglink.adapters.http import SourceUnavailable
from foglink.store.base import Store

BASE_URL = "https://aviationweather.gov/api/data"
CACHE_SECONDS = 300
NAMESPACE = "awc"


@dataclass(frozen=True)
class RawWeather:
    """Raw text per ICAO code: newest observation, current forecast, and when they were fetched."""

    observations: dict[str, str]
    forecasts: dict[str, str]
    fetchedAt: str


class AviationWeather:
    def __init__(self, client: httpx.Client, store: Store) -> None:
        self._client, self._store = client, store

    def _get(self, endpoint: str, params: dict[str, str]) -> list[dict[str, Any]]:
        try:
            response = self._client.get(f"{BASE_URL}/{endpoint}", params=params)
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise SourceUnavailable(f"aviationweather.gov unreachable: {type(e).__name__}") from e
        if response.status_code == 204:
            return []
        if response.status_code != 200:
            raise SourceUnavailable(f"aviationweather.gov returned {response.status_code} for {endpoint}")
        data = response.json()
        return data if isinstance(data, list) else []

    def fetch(self, icaos: list[str]) -> RawWeather:
        """Latest report and forecast per airport. Each airport is cached on its own for 5 minutes, so the scheduled
        poller warms the cache for every request, and only airports missing from it are fetched (two calls, one per
        endpoint, for the whole missing set)."""
        wanted = sorted({i.upper() for i in icaos})
        entries = {i: self._store.get(NAMESPACE, i) for i in wanted}
        missing = [i for i, e in entries.items() if e is None]
        if missing:
            entries.update(self._refresh(missing))
        failed = [i for i, e in entries.items() if e is not None and "error" in e]
        if failed and len(failed) == len(wanted):
            raise SourceUnavailable(entries[failed[0]]["error"])  # type: ignore[index]
        ok = {i: e for i, e in entries.items() if e is not None and "error" not in e}
        return RawWeather(
            observations={i: e["obs"] for i, e in ok.items() if e["obs"]},
            forecasts={i: e["fc"] for i, e in ok.items() if e["fc"]},
            fetchedAt=min((e["fetchedAt"] for e in ok.values()), default=_now_iso()),
        )

    def _refresh(self, icaos: list[str]) -> dict[str, dict[str, Any]]:
        ids = ",".join(icaos)
        fetched_at = _now_iso()
        try:
            metar_rows = self._get("metar", {"ids": ids, "format": "json", "hours": "3"})
            taf_rows = self._get("taf", {"ids": ids, "format": "json"})
        except SourceUnavailable as e:
            failure = {"error": str(e), "fetchedAt": fetched_at}
            for icao in icaos:
                self._store.put(NAMESPACE, icao, failure, CACHE_SECONDS)  # not asked again for 5 minutes
            return dict.fromkeys(icaos, failure)
        newest: dict[str, tuple[int, str]] = {}
        for row in metar_rows:
            station, raw, obs = row.get("icaoId"), row.get("rawOb"), row.get("obsTime") or 0
            if station and raw and (station not in newest or obs > newest[station][0]):
                newest[station] = (obs, raw)
        forecasts: dict[str, str] = {}
        for row in sorted(taf_rows, key=lambda r: r.get("issueTime") or ""):
            if row.get("icaoId") and row.get("rawTAF"):
                forecasts[row["icaoId"]] = row["rawTAF"]  # later issue wins
        out: dict[str, dict[str, Any]] = {}
        for icao in icaos:
            entry = {"obs": newest.get(icao, (0, None))[1], "fc": forecasts.get(icao), "fetchedAt": fetched_at}
            self._store.put(NAMESPACE, icao, entry, CACHE_SECONDS)
            out[icao] = entry
        return out


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
