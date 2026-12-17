"""aviationweather.gov (NOAA/NWS Aviation Weather Center): latest reports and forecasts. No key.

At most one call per endpoint per airport set every 5 minutes: responses are cached for 300 s under a key made of
the sorted airport codes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from foglink.adapters.http import SourceUnavailable, cached
from foglink.store.base import Store

BASE_URL = "https://aviationweather.gov/api/data"
CACHE_SECONDS = 300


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
        except httpx.HTTPError as e:
            raise SourceUnavailable(f"aviationweather.gov unreachable: {type(e).__name__}") from e
        if response.status_code == 204:
            return []
        if response.status_code != 200:
            raise SourceUnavailable(f"aviationweather.gov returned {response.status_code} for {endpoint}")
        data = response.json()
        return data if isinstance(data, list) else []

    def fetch(self, icaos: list[str]) -> RawWeather:
        ids = ",".join(sorted({i.upper() for i in icaos}))

        def metars() -> dict[str, str]:
            rows = self._get("metar", {"ids": ids, "format": "json", "hours": "3"})
            newest: dict[str, tuple[int, str]] = {}
            for row in rows:
                station, raw, obs = row.get("icaoId"), row.get("rawOb"), row.get("obsTime") or 0
                if station and raw and (station not in newest or obs > newest[station][0]):
                    newest[station] = (obs, raw)
            return {k: v[1] for k, v in newest.items()}

        def tafs() -> dict[str, str]:
            rows = self._get("taf", {"ids": ids, "format": "json"})
            out: dict[str, str] = {}
            for row in sorted(rows, key=lambda r: r.get("issueTime") or ""):
                if row.get("icaoId") and row.get("rawTAF"):
                    out[row["icaoId"]] = row["rawTAF"]  # later issue wins
            return out

        obs, fetched_at = cached(self._store, "awc-metar", ids, CACHE_SECONDS, metars)
        fc, _ = cached(self._store, "awc-taf", ids, CACHE_SECONDS, tafs)
        return RawWeather(obs, fc, fetched_at)
