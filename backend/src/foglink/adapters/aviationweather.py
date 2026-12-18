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
# Rolling history of reports per airport, kept for the fog probability features (the latest report and the days
# before it). Refreshed by the scheduled weather job at most once an hour.
# aviationweather.gov returns at most 400 rows per response (checked 18 Dec 2026: three airports over 168 hours came
# back as exactly 400 rows, the oldest cut off), so requests are split to stay well under that: an airport with less
# than BOOTSTRAP_HOURS of history is fetched alone over BOOTSTRAP_HOURS (about 2 reports an hour), the rest in small
# groups over HISTORY_FETCH_HOURS.
HISTORY_NAMESPACE = "awc-history"
HISTORY_KEEP_HOURS = 264
HISTORY_FETCH_HOURS = 26
BOOTSTRAP_HOURS = 168
ROWS_PER_RESPONSE_LIMIT = 400
ROWS_PER_REQUEST_TARGET = 300
REPORTS_PER_HOUR = 2
HISTORY_REFRESH_SECONDS = 3600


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


@dataclass(frozen=True)
class ReportHistory:
    """Reports for one airport, oldest first: (observation time as unix seconds, raw text)."""

    icao: str
    reports: list[tuple[int, str]]
    refreshedAt: str | None


def _merge(old: list[list[Any]], new: list[tuple[int, str]], now_s: int) -> list[tuple[int, str]]:
    keep_after = now_s - HISTORY_KEEP_HOURS * 3600
    merged: dict[int, str] = {}
    for t, raw in [(int(r[0]), str(r[1])) for r in old] + new:
        if t >= keep_after:
            merged[t] = raw  # the newer fetch wins for the same time (a corrected report)
    return sorted(merged.items())


def _history_rows(weather: AviationWeather, icaos: list[str], hours: int) -> list[tuple[str, int, str]]:
    rows = weather._get("metar", {"ids": ",".join(icaos), "format": "json", "hours": str(hours)})
    out = []
    for row in rows:
        station, raw, obs = row.get("icaoId"), row.get("rawOb"), row.get("obsTime")
        if station in icaos and isinstance(raw, str) and raw and isinstance(obs, int) and not isinstance(obs, bool):
            out.append((station, obs, raw))
    return out


def record_history(
    weather: AviationWeather, icaos: list[str], now: datetime, force: bool = False, backfill: bool = False
) -> list[str]:
    """Merge recent reports for the airports into the stored history. Skipped when the last refresh was under an
    hour ago, unless forced. Returns the airports refreshed.

    An airport fetched over BOOTSTRAP_HOURS (no history yet, too shallow, a gap, or `backfill`) is a backfill: its
    entry records `backfilledUntil`, so reports observed up to then count as backfilled and later ones as collected
    live (`liveSince` is the first ordinary refresh). Same source, same storage; re-running only merges."""
    store = weather._store
    if not force and store.get(HISTORY_NAMESPACE, "_refreshed") is not None:
        return []
    wanted = sorted({i.upper() for i in icaos})
    now_s = int(now.timestamp())
    stored = {i: (store.get(HISTORY_NAMESPACE, i) or {}).get("reports", []) for i in wanted}
    # Fetched alone over BOOTSTRAP_HOURS: no history, history not yet BOOTSTRAP_HOURS deep, or a gap since the last
    # stored report that a HISTORY_FETCH_HOURS request would not close.
    entries = {i: store.get(HISTORY_NAMESPACE, i) or {} for i in wanted}
    short = [
        i
        for i in wanted
        if backfill
        or not stored[i]
        or int(stored[i][0][0]) > now_s - (BOOTSTRAP_HOURS - 2) * 3600
        or int(stored[i][-1][0]) < now_s - (HISTORY_FETCH_HOURS - 2) * 3600
    ]
    full = [i for i in wanted if i not in short]
    group = max(1, ROWS_PER_REQUEST_TARGET // (HISTORY_FETCH_HOURS * REPORTS_PER_HOUR))
    requests = [([i], BOOTSTRAP_HOURS) for i in short]
    requests += [(full[k : k + group], HISTORY_FETCH_HOURS) for k in range(0, len(full), group)]
    fresh: dict[str, list[tuple[int, str]]] = {i: [] for i in wanted}
    for ids, hours in requests:
        for station, obs, raw in _history_rows(weather, ids, hours):
            fresh[station].append((obs, raw))
    stamp = now.astimezone(UTC).isoformat(timespec="seconds")
    for icao in wanted:
        reports = _merge(stored[icao], fresh[icao], now_s)
        entry: dict[str, Any] = {"reports": reports, "refreshedAt": stamp}
        before = entries[icao]
        if before.get("backfilledUntil") is not None:
            entry["backfilledUntil"] = before["backfilledUntil"]
        if before.get("liveSince") is not None:
            entry["liveSince"] = before["liveSince"]
        if icao in short:
            entry["backfilledUntil"] = max(int(before.get("backfilledUntil") or 0), now_s)
        elif entry.get("liveSince") is None:
            entry["liveSince"] = now_s
        store.put(HISTORY_NAMESPACE, icao, entry, HISTORY_KEEP_HOURS * 3600)
    store.put(HISTORY_NAMESPACE, "_refreshed", stamp, HISTORY_REFRESH_SECONDS - 60)
    return wanted


def history_status(store: Store, icao: str) -> dict[str, Any]:
    """Counts for the model card: reports kept, how many were backfilled and how many collected live."""
    entry = store.get(HISTORY_NAMESPACE, icao.upper()) or {}
    times = [int(r[0]) for r in entry.get("reports", [])]
    until = entry.get("backfilledUntil")
    live_since = entry.get("liveSince")
    backfilled = [t for t in times if until is not None and t <= until and (live_since is None or t < live_since)]
    return {
        "reports": len(times),
        "backfilled": len(backfilled),
        "live": len(times) - len(backfilled),
        "oldest": times[0] if times else None,
        "newest": times[-1] if times else None,
        "backfilledUntil": until,
        "liveSince": live_since,
        "refreshedAt": entry.get("refreshedAt"),
    }


def read_history(store: Store, icao: str) -> ReportHistory:
    entry = store.get(HISTORY_NAMESPACE, icao.upper()) or {}
    return ReportHistory(
        icao.upper(), [(int(t), str(raw)) for t, raw in entry.get("reports", [])], entry.get("refreshedAt")
    )


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
