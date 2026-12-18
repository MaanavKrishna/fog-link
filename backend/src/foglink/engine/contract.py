"""Shapes from contracts/types.ts, field for field.

Field names are camelCase on purpose so the JSON on the wire is the contract with no mapping layer.
`opt()` marks a field declared optional (`?`) in TypeScript: it is omitted from JSON when unset.
A plain `X | None` field is a nullable field and is always written, as null when unset.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any, Literal

Mode = Literal["train", "flight"]
Verdict = Literal["safe", "tight", "risky", "unknown"]
FogBand = Literal["clear", "mist", "fog", "dense"]
Freshness = Literal["live", "forecast", "history", "schedule", "sample"]
Lang = Literal["en", "hi"]
Urgency = Literal["now", "soon", "later", "info"]
Applies = Literal["now", "if-it-happens"]
LegState = Literal["on-time", "delayed", "cancelled", "diverted", "departed", "arrived", "unknown"]
DeadlineAnchor = Literal[
    "scheduledDeparture", "actualDeparture", "scheduledArrival", "actualArrival", "firstLegActualArrival"
]
RuleTrigger = Literal[
    "train-late-over-3h",
    "train-cancelled",
    "train-missed-connection",
    "user-cancels",
    "flight-delayed-2h",
    "flight-delayed-over-6h",
    "flight-delayed-hotel",
    "flight-cancelled",
    "missed-onward-flight",
]

_OPTIONAL = {"optional": True}


def opt(default: Any = None) -> Any:
    """A field that TypeScript declares with `?`: left out of the JSON when it is None."""
    return field(default=default, metadata=_OPTIONAL)


def to_json(value: Any) -> Any:
    """Turn contract dataclasses (and lists or dicts of them) into JSON-ready values.

    A trailing underscore in a field name (`from_`) is dropped from the JSON key.
    """
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        out: dict[str, Any] = {}
        for f in dataclasses.fields(value):
            item = getattr(value, f.name)
            if item is None and f.metadata.get("optional"):
                continue
            out[f.name.rstrip("_")] = to_json(item)
        return out
    if isinstance(value, list | tuple):
        return [to_json(v) for v in value]
    if isinstance(value, dict):
        return {k: to_json(v) for k, v in value.items()}
    return value


@dataclass(frozen=True)
class SourceRef:
    id: str
    label: str
    url: str
    freshness: Freshness
    asOf: str | None = opt()


@dataclass(frozen=True)
class Airport:
    iata: str
    icao: str
    name: str
    city: str
    lat: float
    lon: float
    cat3: bool
    capabilityNote: str
    capabilitySource: SourceRef


@dataclass(frozen=True)
class FogHour:
    hourIST: int
    reports: int
    pctBelow1000: float | None
    pctBelow550: float | None
    pctBelow200: float | None


@dataclass(frozen=True)
class FogDays:
    total: int
    anyBelow550: int
    anyBelow200: int


@dataclass(frozen=True)
class FogClimatology:
    icao: str
    window: str
    winters: list[str]
    reports: int
    days: FogDays
    byHour: list[FogHour]
    source: SourceRef


@dataclass(frozen=True)
class ScheduledFlight:
    flightNo: str
    airline: str
    airlineName: str
    origin: str
    destination: str
    depIST: str
    arrIST: str
    days: list[int]
    effectiveFrom: str
    effectiveTo: str
    aircraft: str | None = opt()


@dataclass(frozen=True)
class OnTimeInput:
    month: str
    onTimePct: float


@dataclass(frozen=True)
class OnTimeRecord:
    airport: str
    airline: str
    month: str
    onTimePct: float
    note: str | None = opt()
    kind: Literal["month", "fog-season"] | None = opt()
    months: list[str] | None = opt()
    inputs: list[OnTimeInput] | None = opt()


@dataclass(frozen=True)
class TrainStop:
    code: str
    arr: str | None
    dep: str | None
    day: int
    name: str | None = opt()


@dataclass(frozen=True)
class TrainTimetable:
    number: str
    name: str
    days: list[int]
    stops: list[TrainStop]
    source: SourceRef


@dataclass(frozen=True)
class Deadline:
    kind: Literal["before", "within", "none"]
    anchor: DeadlineAnchor | None = opt()
    offsetMinutes: int | None = opt()


@dataclass(frozen=True)
class RuleText:
    """Hindi text for a rule (contract v1.2). The quote stays in English: it is the source's exact wording."""

    situation: str
    entitlement: str
    action: str
    caveat: str | None = opt()


@dataclass(frozen=True)
class Rule:
    id: str
    mode: Mode
    situation: str
    entitlement: str
    action: str
    deadline: Deadline
    status: Literal["settled", "unsettled"]
    quote: str
    source: SourceRef
    caveat: str | None = opt()
    trigger: RuleTrigger | None = opt()
    hi: RuleText | None = opt()


@dataclass(frozen=True)
class FogAirportRef:
    """v2.1: the nearest airport that actually reports, with its measured reporting cadence."""

    icao: str
    iata: str
    distanceKm: float
    cadence: Literal["half-hourly", "hourly", "sparse"]
    medianGapMinutes: float | None = opt()
    morningCoverage: float | None = opt()  # share of 00-11 IST hours with a report, 20 Nov to 18 Dec 2026
    fogMethod: Literal["model", "climatology", "no fog history"] | None = opt()


@dataclass(frozen=True)
class Station:
    code: str
    name: str
    lat: float
    lon: float
    nearestAirportIata: str
    nameHi: str | None = opt()
    state: str | None = opt()
    fogAirport: FogAirportRef | None = opt()
    fogAirportDistant: bool | None = opt()
    sources: list[str] | None = opt()
    stateApproximate: bool | None = opt()


@dataclass(frozen=True)
class Leg:
    id: str
    mode: Mode
    number: str
    # `from` is a Python keyword; to_json strips the trailing underscore.
    from_: str
    to: str
    scheduledDep: str
    scheduledArr: str
    name: str | None = opt()
    fromName: str | None = opt()
    toName: str | None = opt()
    classOrFare: str | None = opt()
    farePaid: float | None = opt()
    linkedToPrevious: bool | None = opt()


@dataclass(frozen=True)
class LookupResult:
    found: bool
    legs: list[Leg]
    source: SourceRef | None
    stops: list[TrainStop] | None = opt()
    note: str | None = opt()


@dataclass(frozen=True)
class FogVariation:
    """A TEMPO or PROB group overlapping this hour: conditions that may occur for part of it."""

    kind: str  # "TEMPO", "PROB30", "PROB40", "PROB30 TEMPO", "PROB40 TEMPO"
    visibilityM: int
    band: FogBand


@dataclass(frozen=True)
class FogPoint:
    time: str
    visibilityM: int | None
    band: FogBand
    freshness: Freshness
    variation: FogVariation | None = opt()


@dataclass(frozen=True)
class RunwayVisualRange:
    runway: str
    metres: int
    orMore: bool
    orLess: bool = False
    trend: Literal["U", "D", "N"] | None = opt()


@dataclass(frozen=True)
class AirportFog:
    airport: Airport
    observedAt: str | None
    visibilityM: int | None
    band: FogBand
    runwayVisualRange: list[RunwayVisualRange]
    rawObservation: str | None
    rawForecast: str | None
    timeline: list[FogPoint]
    source: SourceRef


@dataclass(frozen=True)
class LegStatus:
    legId: str
    freshness: Freshness
    state: LegState
    delayMinutes: int | None
    expectedDep: str | None
    expectedArr: str | None
    source: SourceRef | None
    platformOrGate: str | None = opt()
    note: str | None = opt()


@dataclass(frozen=True)
class FogExposure:
    score: int
    depHourPctBelow550: float | None
    arrHourPctBelow550: float | None
    forecastBandAtDep: FogBand | None
    forecastBandAtArr: FogBand | None
    reasons: list[str]


@dataclass(frozen=True)
class DelayThresholds:
    """Minutes late against the scheduled arrival of the first leg at which the verdict turns (contract v1.3)."""

    tightAtMinutes: int
    riskyAtMinutes: int
    basis: Literal["scheduledArrival"] = "scheduledArrival"


@dataclass(frozen=True)
class Connection:
    fromLegId: str
    toLegId: str
    verdict: Verdict
    bufferMinutes: int | None
    neededMinutes: int
    arithmetic: list[str]
    delayThresholds: DelayThresholds | None = opt()


@dataclass(frozen=True)
class Link:
    label: str
    url: str


@dataclass(frozen=True)
class Action:
    id: str
    title: str
    detail: str
    deadline: str | None
    urgency: Urgency
    ruleId: str | None = opt()
    link: Link | None = opt()


@dataclass(frozen=True)
class Right:
    rule: Rule
    applies: Applies
    deadline: str | None
    legId: str | None = opt()


@dataclass(frozen=True)
class Headline:
    verdict: Verdict
    text: str


@dataclass(frozen=True)
class LegExposure:
    legId: str
    exposure: FogExposure


@dataclass(frozen=True)
class PlanOption:
    flight: ScheduledFlight
    date: str
    exposure: FogExposure
    airlineOnTimePct: float | None
    rank: int
    tag: Literal["fog-safest", "earliest", "avoid"] | None = opt()
    airlineOnTimeMonth: str | None = opt()
    airlineOnTimeNote: str | None = opt()
    spareMinutes: int | None = opt()
    replacesLegId: str | None = opt()


@dataclass(frozen=True)
class TrainOption:
    """A later train that would make a Tight or Risky connection Safe (contract v1.3)."""

    leg: Leg
    exposure: FogExposure
    spareMinutes: int
    rank: int
    replacesLegId: str


@dataclass(frozen=True)
class Assumption:
    """A number the app assumes rather than knows (contract v1.2)."""

    id: str
    minutes: int
    text: str


@dataclass(frozen=True)
class TripAssessment:
    generatedAt: str
    legs: list[Leg]
    statuses: list[LegStatus]
    exposures: list[LegExposure]
    fog: list[AirportFog]
    connections: list[Connection]
    headline: Headline
    actions: list[Action]
    rights: list[Right]
    alternatives: list[PlanOption]
    sources: list[SourceRef]
    assumptions: list[Assumption] = field(default_factory=list)
    trainAlternatives: list[TrainOption] = field(default_factory=list)


@dataclass(frozen=True)
class PulseBucket:
    start: str
    landings: int
    takeoffs: int


@dataclass(frozen=True)
class PulseBaseline:
    """Usual movements per 15 minutes in this IST hour, from earlier days of polling (contract v1.3)."""

    hourIST: int
    days: int
    landingsPer15: float
    takeoffsPer15: float


@dataclass(frozen=True)
class Pulse:
    airport: str
    windowMinutes: int
    buckets: list[PulseBucket]
    holding: int
    freshness: Freshness
    source: SourceRef
    note: str | None = opt()
    baseline: PulseBaseline | None = None
    baselineNote: str | None = opt()
