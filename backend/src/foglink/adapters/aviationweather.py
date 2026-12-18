"""aviationweather.gov (NOAA/NWS Aviation Weather Center): latest reports and forecasts. No key.

The weather job keeps a stored copy for every airport in airports.json, refreshed every 5 minutes in a few batched
calls. Requests read that copy and never wait on the source; each report keeps its own observed time, which is what
"reported in the last 3 hours" is judged on.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from foglink.adapters.http import SourceUnavailable
from foglink.store.base import Store

BASE_URL = "https://aviationweather.gov/api/data"
CACHE_SECONDS = 300
NAMESPACE = "awc"
KEEP_SECONDS = 6 * 3600  # a stored copy is served up to this old (with its real observed time), then dropped
ERROR_SECONDS = 120  # an airport the source failed for, with nothing stored, is not asked again for 2 minutes
REQUEST_TIMEOUT = 3.0  # a request that must fetch (nothing stored) waits at most this long per call
REFRESH_BATCH = 40  # airports per call: 3 hours of reports is at most about 6 rows each (240), under 400 rows
REPORT_HOURS = 3  # as far back as "reported in the last 3 hours" looks
RETRY_PAUSE = 1.0  # the job retries a failed call once (the source answers 502 now and then)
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
        self._last_error = "aviationweather.gov unavailable"

    def _get(self, endpoint: str, params: dict[str, str], timeout: float | None = None) -> list[dict[str, Any]]:
        try:
            if timeout is not None:
                response = self._client.get(f"{BASE_URL}/{endpoint}", params=params, timeout=timeout)
            else:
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
        """Latest report and forecast per airport, for the request path: from the stored copy the weather job keeps
        (every airport in airports.json, every 5 minutes). Only an airport with nothing stored at all is fetched
        here, with a short timeout; an outage then gives "weather unavailable", never a long wait."""
        wanted = sorted({i.upper() for i in icaos})
        entries = {i: self._store.get(NAMESPACE, i) for i in wanted}
        missing = [i for i, e in entries.items() if e is None]
        if missing:
            entries.update(self._refresh(missing, timeout=REQUEST_TIMEOUT))
        failed = [i for i, e in entries.items() if e is not None and "error" in e]
        if failed and len(failed) == len(wanted):
            raise SourceUnavailable(entries[failed[0]]["error"])  # type: ignore[index]
        ok = {i: e for i, e in entries.items() if e is not None and "error" not in e}
        return RawWeather(
            observations={i: e["obs"] for i, e in ok.items() if e["obs"]},
            forecasts={i: e["fc"] for i, e in ok.items() if e["fc"]},
            fetchedAt=min((e["fetchedAt"] for e in ok.values()), default=_now_iso()),
        )

    def refresh_all(self, icaos: list[str]) -> dict[str, int]:
        """The weather job: refresh every airport, in batches small enough for one response each (two calls per
        batch, one per endpoint). Returns counts for the job log."""
        wanted = sorted({i.upper() for i in icaos})
        batches = [wanted[k : k + REFRESH_BATCH] for k in range(0, len(wanted), REFRESH_BATCH)]
        ok = failed = 0
        for batch in batches:
            result = self._refresh(batch, retries=1)
            for entry in result.values():
                if "error" in entry:
                    failed += 1
                else:
                    ok += 1
        return {
            "airports": len(wanted),
            "batches": len(batches),
            "requests": 2 * len(batches),
            "ok": ok,
            "failed": failed,
        }

    def _refresh(self, icaos: list[str], timeout: float | None = None, retries: int = 0) -> dict[str, dict[str, Any]]:
        ids = ",".join(icaos)
        fetched_at = _now_iso()

        def read(endpoint: str, params: dict[str, str]) -> list[dict[str, Any]] | None:
            for attempt in range(retries + 1):
                try:
                    return self._get(endpoint, params, timeout)
                except SourceUnavailable as e:
                    last = e
                    if attempt < retries:
                        time.sleep(RETRY_PAUSE)
            self._last_error = str(last)
            return None

        # Reports and forecasts are separate calls: one failing keeps the other, and the stored copy of the failed part.
        metar_got = read("metar", {"ids": ids, "format": "json", "hours": str(REPORT_HOURS)})
        taf_got = read("taf", {"ids": ids, "format": "json"})
        if metar_got is None and taf_got is None:
            failure = {"error": self._last_error, "fetchedAt": fetched_at}
            out: dict[str, dict[str, Any]] = {}
            for icao in icaos:
                previous = self._store.get(NAMESPACE, icao)
                if previous is not None and "error" not in previous:
                    out[icao] = previous  # a failed refresh never replaces a good stored copy
                else:
                    self._store.put(NAMESPACE, icao, failure, ERROR_SECONDS)  # not asked again for a while
                    out[icao] = failure
            return out
        metar_rows = metar_got or []
        taf_rows = taf_got or []
        newest: dict[str, tuple[int, str]] = {}
        for row in metar_rows:
            station, raw, obs = row.get("icaoId"), row.get("rawOb"), row.get("obsTime") or 0
            if station and raw and (station not in newest or obs > newest[station][0]):
                newest[station] = (obs, raw)
        forecasts: dict[str, str] = {}
        for row in sorted(taf_rows, key=lambda r: r.get("issueTime") or ""):
            if row.get("icaoId") and row.get("rawTAF"):
                forecasts[row["icaoId"]] = row["rawTAF"]  # later issue wins
        result: dict[str, dict[str, Any]] = {}
        for icao in icaos:
            previous = self._store.get(NAMESPACE, icao) or {}
            if "error" in previous:
                previous = {}
            # No report in this window: keep the last one with its own observed time (judged by that time later).
            obs = newest.get(icao, (0, None))[1] or previous.get("obs")
            fc = forecasts.get(icao) or previous.get("fc")
            entry = {"obs": obs, "fc": fc, "fetchedAt": fetched_at}
            self._store.put(NAMESPACE, icao, entry, KEEP_SECONDS)
            result[icao] = entry
        return result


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
