"""Station codes renamed by Indian Railways. stations.json and RailRadar use the current codes; a ticket or a user
may still write the old one.

The map comes from data/out/station_code_aliases.json (the data pipeline's evidence-backed pairs: the OSM station's
old_ref is the old code, or the names match), plus OUR_ALIASES below, which that evidence does not confirm."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

# Not confirmed by the data pipeline's sources (OSM carries no old_ref for it); added by us because Prayagraj
# Junction (PRYJ) is the code RailRadar's routes use for the station tickets still print as ALD.
OUR_ALIASES = {"ALD": "PRYJ"}
CODE_RE = re.compile(r"^[A-Z]{1,6}$")


def aliases_from(raw: Any) -> dict[str, str]:
    """old code -> current code from station_code_aliases.json, plus OUR_ALIASES (the file wins on a clash)."""
    out = dict(OUR_ALIASES)
    for row in (raw or {}).get("aliases") or [] if isinstance(raw, dict) else []:
        old, new = str(row.get("oldCode", "")).upper(), str(row.get("code", "")).upper()
        if CODE_RE.fullmatch(old) and CODE_RE.fullmatch(new) and old != new:
            out[old] = new
    return out


def current_code(code: str, aliases: Mapping[str, str]) -> str:
    return aliases.get(code.upper(), code.upper())


def rename_in_text(text: str, aliases: Mapping[str, str]) -> str:
    """Old codes written in capitals become current ones (a lower-case word is left alone)."""
    if not aliases:
        return text
    pattern = re.compile(r"\b(" + "|".join(sorted(map(re.escape, aliases), key=len, reverse=True)) + r")\b")
    return pattern.sub(lambda m: aliases[m.group(1)], text)


NEARBY_STATION_KM = 12.0  # another station of the same city (LKO/LJN, NDLS/NZM, HWH/SDAH, PNBE/PPTA, CNB/CPA)


def nearby_on_route(
    code: str, route: Sequence[tuple[str, float | None, float | None]], stations: Mapping[str, Any]
) -> str | None:
    """A station on the train's route close to the asked one (same city), when the asked one is not on it."""
    asked = stations.get(code)
    if asked is None:
        return None
    from foglink.v2.routefog import km

    best: tuple[float, str] | None = None
    for other, lat, lon in route:
        if other == code or lat is None or lon is None:
            continue
        d = km(asked.lat, asked.lon, lat, lon)
        if d <= NEARBY_STATION_KM and (best is None or d < best[0]):
            best = (d, other)
    return best[1] if best else None
