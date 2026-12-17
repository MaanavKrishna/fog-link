"""adsb.fi open data: aircraft positions near an airport, for the airport pulse.

Limits: at most one request per second overall, and each airport is polled at most once a minute. Positions are
reduced to pseudonymous snapshots before storage: the aircraft address is replaced by a salted hash, and no
callsign, registration or address is stored or returned. The salt expires with the history (3 hours), so old keys
cannot be linked to new ones. Terms: personal, non-commercial use, cite adsb.fi with a link.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from foglink.adapters.http import MinInterval, SourceUnavailable, json_object
from foglink.engine.contract import Airport
from foglink.engine.pulse import Aircraft, Snapshot
from foglink.store.base import Store

BASE_URL = "https://opendata.adsb.fi/api/v3"
RADIUS_NM = 25
POLL_EVERY = timedelta(seconds=60)
KEEP = timedelta(hours=3)
_RATE = MinInterval(1.0)


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def to_aircraft(raw: dict[str, Any], salt: str) -> Aircraft | None:
    address = raw.get("hex")
    if not address:
        return None
    alt = raw.get("alt_baro")
    vertical = _number(raw.get("baro_rate"))
    altitude = _number(alt)
    return Aircraft(
        key=hashlib.sha256(f"{salt}:{address}".encode()).hexdigest()[:16],
        onGround=alt == "ground",
        altitudeFt=int(altitude) if altitude is not None else None,
        verticalRateFpm=int(vertical) if vertical is not None else None,
        distanceNm=_number(raw.get("dst")),
        trackRate=_number(raw.get("track_rate")),
        roll=_number(raw.get("roll")),
    )


def _encode(s: Snapshot) -> dict[str, Any]:
    return {"at": s.at.isoformat(), "aircraft": [a.__dict__ for a in s.aircraft]}


def _decode(d: dict[str, Any]) -> Snapshot:
    return Snapshot(datetime.fromisoformat(d["at"]), [Aircraft(**a) for a in d["aircraft"]])


class AdsbFi:
    def __init__(self, client: httpx.Client, store: Store) -> None:
        self._client, self._store = client, store

    def _salt(self) -> str:
        salt = self._store.get("pulse", "salt")
        if salt is None:
            salt = secrets.token_hex(16)
            self._store.put("pulse", "salt", salt, ttl_seconds=int(KEEP.total_seconds()))
        return str(salt)

    def history(self, airport: Airport) -> list[Snapshot]:
        return [_decode(d) for d in self._store.get("pulse", airport.iata) or []]

    def poll(self, airport: Airport, now: datetime) -> list[Snapshot]:
        """Take a snapshot unless one was taken in the last minute; return the stored history."""
        snapshots = self.history(airport)
        if snapshots and now - max(s.at for s in snapshots) < POLL_EVERY:
            return snapshots
        _RATE.wait()
        url = f"{BASE_URL}/lat/{airport.lat}/lon/{airport.lon}/dist/{RADIUS_NM}"
        try:
            response = self._client.get(url)
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise SourceUnavailable(f"adsb.fi unreachable: {type(e).__name__}") from e
        if response.status_code != 200:
            raise SourceUnavailable(f"adsb.fi answered {response.status_code}")
        salt = self._salt()
        rows = json_object(response, "adsb.fi").get("ac") or []
        aircraft = [a for a in (to_aircraft(r, salt) for r in rows) if a is not None]
        snapshots = [s for s in snapshots if now - s.at <= KEEP] + [Snapshot(now.astimezone(UTC), aircraft)]
        self._store.put("pulse", airport.iata, [_encode(s) for s in snapshots], ttl_seconds=int(KEEP.total_seconds()))
        return snapshots
