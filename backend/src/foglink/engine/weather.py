"""Parser for airport weather reports (METAR) and forecasts (TAF), and the hourly fog timeline built from them.

Only what fog needs is decoded: prevailing visibility, CAVOK, runway visual range, present weather, and the
TAF change groups (FM, BECMG, TEMPO, PROB30/40) with their validity. Wind, cloud and pressure are skipped.

Interpretation choices, applied the same way everywhere and documented in the README:
- `9999` and `CAVOK` mean 10 km or more and are stored as 10000 m.
- BECMG: the change happens at an unknown moment inside its window, so for hours inside the window the lower of
  the old and new visibility is shown; from the window's end the new value holds.
- FM: replaces the prevailing conditions from its time.
- TEMPO and PROB groups do not change the prevailing value; they are attached to the hour as a `variation`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from foglink.engine.bands import band_for
from foglink.engine.contract import FogPoint, FogVariation, RunwayVisualRange
from foglink.engine.timeutil import floor_hour, to_ist_iso

CLEAR_VISIBILITY_M = 10000
METRES_PER_STATUTE_MILE = 1609.344
METRES_PER_FOOT = 0.3048
# An observation older than this is not shown as the current hour.
OBSERVATION_MAX_AGE = timedelta(minutes=90)


class WeatherParseError(ValueError):
    """The text is not a report this parser can read."""


_TIME = re.compile(r"^(\d{2})(\d{2})(\d{2})Z$")
_PERIOD = re.compile(r"^(\d{2})(\d{2})/(\d{2})(\d{2})$")
_FM = re.compile(r"^FM(\d{2})(\d{2})(\d{2})$")
_VIS_METRES = re.compile(r"^(\d{4})(NDV)?$")
_VIS_SM = re.compile(r"^([MP])?(?:(\d+)|(\d+)/(\d+))SM$")
_WHOLE_MILES = re.compile(r"^\d$")
_RVR = re.compile(
    r"^R(?P<rwy>\d{2}[LRC]?)/(?P<p1>[MP])?(?P<v1>\d{4})(?:V(?P<p2>[MP])?(?P<v2>\d{4}))?(?P<ft>FT)?/?(?P<trend>[UDN])?$"
)
_WEATHER = re.compile(
    r"^[-+]?(VC)?(MI|BC|PR|DR|BL|SH|TS|FZ)?(DZ|RA|SN|SG|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PY|SQ|FC|SS|DS)+$"
)
_METAR_TREND_START = {"NOSIG", "BECMG", "TEMPO", "RMK"}


@dataclass(frozen=True)
class Observation:
    station: str
    time: datetime
    visibilityM: int | None
    runwayVisualRange: list[RunwayVisualRange]
    weather: list[str]
    raw: str


@dataclass(frozen=True)
class ForecastGroup:
    kind: str  # "BASE", "FM", "BECMG", "TEMPO", "PROB30", "PROB40", "PROB30 TEMPO", "PROB40 TEMPO"
    start: datetime
    end: datetime
    visibilityM: int | None  # None: the group does not change visibility


@dataclass(frozen=True)
class Forecast:
    station: str
    issued: datetime
    validFrom: datetime
    validTo: datetime
    groups: list[ForecastGroup]
    raw: str


# ---------- day and hour resolution ----------


def _resolve(day: int, hour: int, minute: int, reference: datetime) -> datetime:
    """A report gives only day of month and time. Pick the month that puts it nearest the reference time.

    Hour 24 (used in TAF periods such as 1722/1724) means 00 the next day.
    """
    ref = reference.astimezone(UTC)
    candidates = []
    for month_shift in (-1, 0, 1):
        year, month = ref.year, ref.month + month_shift
        if month == 0:
            year, month = year - 1, 12
        elif month == 13:
            year, month = year + 1, 1
        try:
            base = datetime(year, month, day, tzinfo=UTC)
        except ValueError:
            continue  # day 31 in a 30-day month, and so on
        candidates.append(base + timedelta(hours=hour, minutes=minute))
    if not candidates:
        raise WeatherParseError(f"day {day} does not exist near {ref.date()}")
    return min(candidates, key=lambda c: abs(c - ref))


# ---------- shared token readers ----------


def _read_visibility(tokens: list[str], i: int) -> tuple[int, int] | None:
    """Read a visibility at tokens[i]. Returns (metres, tokens consumed) or None."""
    token = tokens[i]
    if token == "CAVOK":
        return CLEAR_VISIBILITY_M, 1
    m = _VIS_METRES.match(token)
    if m:
        metres = int(m.group(1))
        return (CLEAR_VISIBILITY_M if metres == 9999 else metres), 1
    # US style: "P6SM", "3SM", "1/2SM", "M1/4SM", or "1 1/2SM" across two tokens.
    if _WHOLE_MILES.match(token) and i + 1 < len(tokens):
        frac = _VIS_SM.match(tokens[i + 1])
        if frac and frac.group(3):
            miles = int(token) + int(frac.group(3)) / int(frac.group(4))
            return round(miles * METRES_PER_STATUTE_MILE), 2
    m = _VIS_SM.match(token)
    if m:
        if m.group(1) == "P":
            return CLEAR_VISIBILITY_M, 1
        miles = float(m.group(2)) if m.group(2) else int(m.group(3)) / int(m.group(4))
        return round(miles * METRES_PER_STATUTE_MILE), 1
    return None


def parse_rvr(token: str) -> RunwayVisualRange | None:
    """Decode one runway visual range group, for example R29L/0500, R28/P2000, R09/M0050, R27/0300V0600U."""
    m = _RVR.match(token)
    if not m:
        return None
    scale = METRES_PER_FOOT if m.group("ft") else 1.0
    low = round(int(m.group("v1")) * scale)
    trend = m.group("trend")
    return RunwayVisualRange(
        runway=m.group("rwy"),
        metres=low,  # for a variable group (V) the lower bound, the conservative reading
        orMore=m.group("p1") == "P",
        orLess=m.group("p1") == "M",
        trend=trend if trend in ("U", "D", "N") else None,  # type: ignore[arg-type]
    )


def _normalise(raw: str) -> list[str]:
    tokens = raw.replace("=", " ").split()
    if not tokens:
        raise WeatherParseError("empty report")
    return tokens


# ---------- METAR ----------


def parse_metar(raw: str, reference: datetime) -> Observation:
    """Parse one METAR or SPECI. `reference` is a time shortly after the report, used to find its month."""
    tokens = _normalise(raw)
    i = 0
    if tokens[i] in ("METAR", "SPECI"):
        i += 1
    while i < len(tokens) and tokens[i] in ("COR", "AMD"):
        i += 1
    if i >= len(tokens) or not re.fullmatch(r"[A-Z]{4}", tokens[i]):
        raise WeatherParseError(f"no station code in {raw!r}")
    station = tokens[i]
    i += 1
    if i >= len(tokens) or not (m := _TIME.match(tokens[i])):
        raise WeatherParseError(f"no report time in {raw!r}")
    time = _resolve(int(m.group(1)), int(m.group(2)), int(m.group(3)), reference)
    i += 1
    if i < len(tokens) and tokens[i] == "NIL":
        raise WeatherParseError(f"{station} report is NIL")

    visibility: int | None = None
    rvr: list[RunwayVisualRange] = []
    weather: list[str] = []
    while i < len(tokens) and tokens[i] not in _METAR_TREND_START:
        token = tokens[i]
        if visibility is None and (vis := _read_visibility(tokens, i)):
            visibility, used = vis
            i += used
            continue
        if parsed := parse_rvr(token):
            rvr.append(parsed)
        elif _WEATHER.match(token):
            weather.append(token)
        i += 1
    return Observation(station, time, visibility, rvr, weather, " ".join(tokens))


# ---------- TAF ----------


def _is_change_start(tokens: list[str], i: int) -> bool:
    t = tokens[i]
    return bool(_FM.match(t)) or t in ("BECMG", "TEMPO", "PROB30", "PROB40")


def _read_conditions(tokens: list[str], i: int) -> tuple[int | None, int]:
    """Read tokens up to the next change group. Returns (visibility or None, next index)."""
    visibility: int | None = None
    while i < len(tokens) and not _is_change_start(tokens, i):
        if visibility is None and (vis := _read_visibility(tokens, i)):
            visibility, used = vis
            i += used
            continue
        i += 1
    return visibility, i


def parse_taf(raw: str, reference: datetime) -> Forecast:
    """Parse one TAF. `reference` is a time near the issue time, used to find the month."""
    tokens = _normalise(raw)
    i = 0
    while i < len(tokens) and tokens[i] in ("TAF", "AMD", "COR", "RTD"):
        i += 1
    if i >= len(tokens) or not re.fullmatch(r"[A-Z]{4}", tokens[i]):
        raise WeatherParseError(f"no station code in {raw!r}")
    station = tokens[i]
    i += 1
    if i >= len(tokens) or not (m := _TIME.match(tokens[i])):
        raise WeatherParseError(f"no issue time in {raw!r}")
    issued = _resolve(int(m.group(1)), int(m.group(2)), int(m.group(3)), reference)
    i += 1
    if i < len(tokens) and tokens[i] in ("NIL", "CNL"):
        raise WeatherParseError(f"{station} forecast is {tokens[i]}")
    if i >= len(tokens) or not (p := _PERIOD.match(tokens[i])):
        raise WeatherParseError(f"no validity period in {raw!r}")
    valid_from = _resolve(int(p.group(1)), int(p.group(2)), 0, issued)
    valid_to = _resolve(int(p.group(3)), int(p.group(4)), 0, issued)
    i += 1

    base_vis, i = _read_conditions(tokens, i)
    groups = [ForecastGroup("BASE", valid_from, valid_to, base_vis)]
    while i < len(tokens):
        token = tokens[i]
        if fm := _FM.match(token):
            start = _resolve(int(fm.group(1)), int(fm.group(2)), int(fm.group(3)), issued)
            vis, i = _read_conditions(tokens, i + 1)
            groups.append(ForecastGroup("FM", start, valid_to, vis))
            continue
        kind = token
        i += 1
        if token.startswith("PROB") and i < len(tokens) and tokens[i] == "TEMPO":
            kind = f"{token} TEMPO"
            i += 1
        if i >= len(tokens) or not (p := _PERIOD.match(tokens[i])):
            raise WeatherParseError(f"{kind} without a period in {raw!r}")
        start = _resolve(int(p.group(1)), int(p.group(2)), 0, issued)
        end = _resolve(int(p.group(3)), int(p.group(4)), 0, issued)
        vis, i = _read_conditions(tokens, i + 1)
        groups.append(ForecastGroup(kind, start, end, vis))
    return Forecast(station, issued, valid_from, valid_to, groups, " ".join(tokens))


@dataclass(frozen=True)
class ForecastHour:
    visibilityM: int | None
    variation: FogVariation | None


def forecast_at(forecast: Forecast, hour_start: datetime) -> ForecastHour:
    """Prevailing visibility for the hour starting at `hour_start`, and the worst TEMPO/PROB variation in it."""
    hour_end = hour_start + timedelta(hours=1)
    prevailing: int | None = None
    variation: FogVariation | None = None
    for g in forecast.groups:
        if g.kind == "BASE":
            prevailing = g.visibilityM
        elif g.kind == "FM":
            if hour_start >= g.start and g.visibilityM is not None:
                prevailing = g.visibilityM
        elif g.kind == "BECMG":
            if g.visibilityM is None or hour_start < g.start:
                continue
            if hour_start >= g.end or prevailing is None:
                prevailing = g.visibilityM
            else:
                prevailing = min(prevailing, g.visibilityM)
        elif (
            g.visibilityM is not None
            and g.start < hour_end
            and g.end > hour_start
            and (variation is None or g.visibilityM < variation.visibilityM)
        ):
            variation = FogVariation(g.kind, g.visibilityM, band_for(g.visibilityM))
    if variation is not None and prevailing is not None and variation.visibilityM >= prevailing:
        variation = None  # not worse than what already prevails, so nothing to show
    return ForecastHour(prevailing, variation)


# ---------- timeline ----------


def build_timeline(
    observation: Observation | None,
    forecast: Forecast | None,
    now: datetime,
    hours: int = 30,
) -> list[FogPoint]:
    """Hourly points from the current hour to `hours` ahead.

    The current hour uses the latest observation when it is recent; every other hour comes from the forecast.
    Hours outside the forecast's validity are left out rather than guessed.
    """
    points: list[FogPoint] = []
    start = floor_hour(now.astimezone(UTC))
    for offset in range(hours + 1):
        hour = start + timedelta(hours=offset)
        if (
            offset == 0
            and observation is not None
            and observation.visibilityM is not None
            and now - observation.time <= OBSERVATION_MAX_AGE
        ):
            points.append(
                FogPoint(
                    time=to_ist_iso(observation.time),
                    visibilityM=observation.visibilityM,
                    band=band_for(observation.visibilityM),
                    freshness="live",
                )
            )
            continue
        if forecast is None or not (forecast.validFrom <= hour < forecast.validTo):
            continue
        fh = forecast_at(forecast, hour)
        if fh.visibilityM is None:
            continue
        points.append(
            FogPoint(
                time=to_ist_iso(hour),
                visibilityM=fh.visibilityM,
                band=band_for(fh.visibilityM),
                freshness="forecast",
                variation=fh.variation,
            )
        )
    return points
