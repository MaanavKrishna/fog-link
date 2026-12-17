"""The rest of a METAR that the fog probability features may need: temperature, dew point, wind and sky cover.

Kept apart from the fog timeline parser (weather.py), which reads only visibility and weather. Values are raw report
values; any derived figure (relative humidity, dew-point spread, changes over time) is computed by the feature
builder from these, exactly as the model's feature definitions say.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from foglink.engine.weather import Observation, WeatherParseError, _normalise, parse_metar

_TEMP = re.compile(r"^(M?\d{2})/(M?\d{2})?$")
_WIND = re.compile(r"^(?P<dir>\d{3}|VRB)(?P<spd>\d{2,3})(?:G(?P<gust>\d{2,3}))?(?P<unit>KT|MPS)$")
_SKY = re.compile(r"^(FEW|SCT|BKN|OVC|VV)(\d{3}|///)")
SKY_OKTAS = {"SKC": 0, "CLR": 0, "NSC": 0, "NCD": 0, "CAVOK": 0, "FEW": 2, "SCT": 4, "BKN": 7, "OVC": 8, "VV": 8}
KNOTS_PER_MPS = 1.943844


@dataclass(frozen=True)
class ReportFields:
    observation: Observation
    temperatureC: float | None
    dewpointC: float | None
    windDirectionDeg: int | None  # None for variable or missing
    windSpeedKt: float | None  # 0 for calm (00000KT)
    gustKt: float | None
    skyOktas: int | None  # the most cover reported in any layer, None when no sky group


def _celsius(text: str) -> float:
    return -float(text[1:]) if text.startswith("M") else float(text)


def parse_fields(raw: str, reference: datetime) -> ReportFields:
    observation = parse_metar(raw, reference)
    tokens = _normalise(raw)
    temp = dew = None
    direction = None
    speed = gust = None
    sky: int | None = None
    for token in tokens:
        if token in ("NOSIG", "BECMG", "TEMPO", "RMK"):
            break
        if speed is None and (w := _WIND.match(token)):
            factor = KNOTS_PER_MPS if w.group("unit") == "MPS" else 1.0
            direction = None if w.group("dir") == "VRB" else int(w.group("dir"))
            speed = int(w.group("spd")) * factor
            gust = int(w.group("gust")) * factor if w.group("gust") else None
        elif temp is None and (t := _TEMP.match(token)):
            temp = _celsius(t.group(1))
            dew = _celsius(t.group(2)) if t.group(2) else None
        elif token in SKY_OKTAS and not _SKY.match(token):
            sky = max(sky or 0, SKY_OKTAS[token])
        elif s := _SKY.match(token):
            sky = max(sky or 0, SKY_OKTAS[s.group(1)])
    return ReportFields(observation, temp, dew, direction, speed, gust, sky)


__all__ = ["ReportFields", "WeatherParseError", "parse_fields"]
