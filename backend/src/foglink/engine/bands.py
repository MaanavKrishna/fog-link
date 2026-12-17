"""Visibility to fog band, using the thresholds fixed in contracts/types.ts.

clear >= 1000 m, mist 550-999 m, fog 200-549 m, dense < 200 m.
550 m is the CAT I runway visual range floor and 300 m the CAT II floor in the DGCA rule (plan file, section 4).
"""

from __future__ import annotations

from foglink.engine.contract import FogBand

BAND_ORDER: dict[FogBand, int] = {"clear": 0, "mist": 1, "fog": 2, "dense": 3}


def band_for(visibility_m: int) -> FogBand:
    if visibility_m < 200:
        return "dense"
    if visibility_m < 550:
        return "fog"
    if visibility_m < 1000:
        return "mist"
    return "clear"


def worse(a: FogBand, b: FogBand) -> FogBand:
    return a if BAND_ORDER[a] >= BAND_ORDER[b] else b
