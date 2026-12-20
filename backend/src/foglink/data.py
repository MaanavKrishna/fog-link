"""Static data files (contracts/README.md, "Static data files").

Each file is read from FOGLINK_DATA_DIR (default: the repository's data/out). A file not there yet falls back to the
trimmed copy of the same name under backend/tests/data (see its README). /api/health reports which was used for
each file.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, fields
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any, Literal

from foglink.engine.contract import (
    Airport,
    FogAirportRef,
    FogClimatology,
    OnTimeRecord,
    Rule,
    ScheduledFlight,
    SourceRef,
    Station,
    TrainTimetable,
)
from foglink.engine.decode import from_json

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = BACKEND_DIR.parent / "data" / "out"
STAND_IN_DIR = BACKEND_DIR / "tests" / "data"

FILES = (
    "airports",
    "fog_climatology",
    "schedule",
    "on_time",
    "rules",
    "sources",
    "stations",
    "trains",
    "fog_model",
    "fog_blend_weights",
    "track_record_fog",
    "station_code_aliases",
    "on_time_fog_season",
)
OPTIONAL = {
    "on_time_fog_season",
    "trains",
    "fog_model",
    "fog_blend_weights",
    "track_record_fog",
    "station_code_aliases",
}  # not every build has a train timetable; without one, train lookups say so
Origin = Literal["data/out", "stand-in", "missing"]


@dataclass
class DataSet:
    data_dir: Path
    stand_in_dir: Path

    def _path(self, name: str) -> tuple[Path, Origin]:
        real = self.data_dir / f"{name}.json"
        if real.exists():
            return real, "data/out"
        stand_in = self.stand_in_dir / f"{name}.json"
        if name in OPTIONAL and not stand_in.exists():
            return stand_in, "missing"
        return stand_in, "stand-in"

    def _load(self, name: str) -> Any:
        path, origin = self._path(name)
        if origin == "missing":
            return []
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)

    def origins(self) -> dict[str, Origin]:
        return {name: self._path(name)[1] for name in FILES}

    @cached_property
    def airports(self) -> dict[str, Airport]:
        return {a.iata: a for a in from_json(list[Airport], self._load("airports"))}

    @cached_property
    def climatology(self) -> dict[str, FogClimatology]:
        return from_json(dict[str, FogClimatology], self._load("fog_climatology"))

    @cached_property
    def schedule(self) -> list[ScheduledFlight]:
        return from_json(list[ScheduledFlight], self._load("schedule"))

    @cached_property
    def on_time(self) -> list[OnTimeRecord]:
        return from_json(list[OnTimeRecord], self._load("on_time"))

    @cached_property
    def rules(self) -> list[Rule]:
        return from_json(list[Rule], self._load("rules"))

    @cached_property
    def sources(self) -> list[SourceRef]:
        return from_json(list[SourceRef], self._load("sources"))

    @cached_property
    def trains(self) -> dict[str, TrainTimetable]:
        return {t.number: t for t in from_json(list[TrainTimetable], self._load("trains"))}

    @cached_property
    def stations(self) -> dict[str, Station]:
        from foglink import timing

        started = time.perf_counter()
        rows = self._load("stations")
        timing.add("stations.json", time.perf_counter() - started)
        try:
            return {s.code: s for s in (_station(r) for r in rows)}
        except (TypeError, KeyError, AttributeError):  # an unexpected row: the strict, slower decoder says where
            return {s.code: s for s in from_json(list[Station], rows)}

    @cached_property
    def fog_model(self) -> dict[str, Any] | None:
        """data/out/fog_model.json as shipped (read by foglink.v2.fogprob), or None when absent."""
        raw = self._load("fog_model")
        return raw if isinstance(raw, dict) and raw else None

    @cached_property
    def on_time_fog_season(self) -> list[dict[str, Any]]:
        """data/out/on_time_fog_season.json: per airport and airline, the DGCA monthly on-time figure for January and
        February (the fog season) and its mean; [] when absent."""
        raw = self._load("on_time_fog_season")
        return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []

    @cached_property
    def fog_blend_weights(self) -> dict[str, Any] | None:
        raw = self._load("fog_blend_weights")
        return raw if isinstance(raw, dict) and raw else None

    @cached_property
    def track_record_fog(self) -> dict[str, Any] | None:
        raw = self._load("track_record_fog")
        return raw if isinstance(raw, dict) and raw else None

    @cached_property
    def station_aliases(self) -> dict[str, str]:
        """Old station code -> current code (data/out/station_code_aliases.json plus foglink.v2.stations)."""
        from foglink.v2.stations import aliases_from

        return aliases_from(self._load("station_code_aliases"))

    def airport_by_icao(self, icao: str) -> Airport | None:
        return next((a for a in self.airports.values() if a.icao == icao.upper()), None)

    def source(self, source_id: str) -> SourceRef | None:
        return next((s for s in self.sources if s.id == source_id), None)


_STATION_FIELDS = frozenset(f.name for f in fields(Station))
_FOG_AIRPORT_FIELDS = frozenset(f.name for f in fields(FogAirportRef))


def _station(row: dict[str, Any]) -> Station:
    """One stations.json row. Direct construction: the generic decoder takes about 0.8 s for 5,000 rows (a cold
    start cost), this about 0.03 s. Unknown fields are ignored, as the generic decoder does."""
    values = {k: v for k, v in row.items() if k in _STATION_FIELDS}
    fog = values.get("fogAirport")
    if isinstance(fog, dict):
        values["fogAirport"] = FogAirportRef(**{k: v for k, v in fog.items() if k in _FOG_AIRPORT_FIELDS})
    for key in ("lat", "lon"):
        values[key] = float(values[key])
    return Station(**values)


@lru_cache(maxsize=1)
def dataset_from_env() -> DataSet:
    """One DataSet per process, shared by the services and by station search (which needs no keys)."""
    return DataSet(Path(os.environ.get("FOGLINK_DATA_DIR", str(DEFAULT_DATA_DIR))), STAND_IN_DIR)
