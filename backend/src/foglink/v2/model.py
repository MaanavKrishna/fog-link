"""v2 shapes from contracts/types.ts (the section after "v2 (19 Dec 2026)"), field for field, camelCase on purpose.
Serialised with foglink.engine.contract.to_json; `opt()` fields are left out of the JSON when unset."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from foglink.engine.contract import FogBand, Lang, PlanOption, SourceRef, opt

Label = Literal["live", "forecast", "history", "estimate", "schedule", "sample"]
JourneyLegKind = Literal["train", "flight", "appointment", "ground"]
EstimateState = Literal["on-time", "delayed", "cancelled", "diverted", "departed", "arrived", "not-started", "unknown"]
HandoverVerdict = Literal["safe", "tight", "miss", "unknown"]
MoveKind = Literal[
    "cannot-assess",
    "leave-as-planned",
    "leave-by",
    "leave-now",
    "wait-at-home",
    "take-alternative-train",
    "cancel-and-refund",
    "rebook-or-refund-flight",
    "tell-receiver",
    "fix-handover",
]
ReasonCode = Literal[
    "on-time-so-far",
    "running-late",
    "leave-time-passed",
    "late-over-3h",
    "cancelled",
    "diverted",
    "partially-cancelled",
    "rescheduled",
    "history-spread",
    "not-started-yet",
    "no-live-data",
    "fog-observed-on-route",
    "fog-forecast-on-route",
    "fog-usual-on-route",
    "usual-further-loss",
    "handover-safe",
    "handover-tight",
    "handover-miss",
    "appointment-at-risk",
    "refund-open-until-departure",
    "refund-window-closed",
    "flight-delay-over-6h",
    "flight-cancelled",
    "better-train-available",
    "receiver-should-wait",
    "airport-far",
    "airport-reports-rarely",
    "no-airport",
    "no-temperature-report",
    "no-fog-reading-near",
    "weather-unavailable",
    "train-data-limit",
    "train-not-found",
    "train-does-not-run-this-way",
    "station-not-on-route",
    "train-does-not-run-that-day",
    "source-down",
    "timetable-not-live",
    "sample-data",
]
InputKind = Literal[
    "schedule", "live-delay", "usual-further-loss", "route-fog", "platform-margin", "home-travel", "history-spread"
]


@dataclass
class TimeRange:
    earliest: str
    likely: str
    latest: str
    label: Label


@dataclass
class MinutesRange:
    min: int
    likely: int
    max: int


# ---------- input ----------


@dataclass
class TrainLegInput:
    id: str
    number: str
    from_: str
    to: str
    date: str
    kind: Literal["train"] = "train"
    fromName: str | None = opt()
    toName: str | None = opt()
    fromNameHi: str | None = opt()
    toNameHi: str | None = opt()
    scheduledDep: str | None = opt()
    scheduledArr: str | None = opt()


@dataclass
class FlightLegInput:
    id: str
    number: str
    from_: str
    to: str
    date: str
    kind: Literal["flight"] = "flight"
    fromName: str | None = opt()
    toName: str | None = opt()
    fromNameHi: str | None = opt()
    toNameHi: str | None = opt()
    scheduledDep: str | None = opt()
    scheduledArr: str | None = opt()


@dataclass
class AppointmentLegInput:
    id: str
    place: str
    by: str
    kind: Literal["appointment"] = "appointment"
    what: Literal["check-in", "exam", "interview", "event", "other"] | None = opt()


@dataclass
class GroundLegInput:
    id: str
    minutes: int
    kind: Literal["ground"] = "ground"
    note: str | None = opt()


JourneyLeg = TrainLegInput | FlightLegInput | AppointmentLegInput | GroundLegInput


@dataclass
class Journey:
    legs: list[JourneyLeg]
    homeToFirstMinutes: int
    lang: Lang


# ---------- output ----------


@dataclass
class EstimateInput:
    kind: InputKind
    minutes: int | None
    reasonCode: ReasonCode
    text: str
    label: Label
    source: SourceRef | None
    widenMinutes: int | None = opt()


@dataclass
class CurrentStop:
    code: str
    at: str | None
    label: Label
    name: str | None = opt()


@dataclass
class TrainRoute:
    """Where the train really runs (source and destination codes), offered when the asked stations do not fit."""

    from_: str
    to: str


@dataclass
class SuggestedStation:
    """A station of the same city on the train's route, for a one-tap fix."""

    code: str
    name: str
    role: Literal["from", "to"]
    nameHi: str | None = opt()


@dataclass
class LegProblem:
    """Why a leg cannot be timed. The whole assessment then answers with the move "cannot-assess"."""

    reasonCode: ReasonCode
    text: str
    resetsAt: str | None = opt()  # train-data-limit: when the allowance opens again
    trainRoute: TrainRoute | None = opt()
    suggestedStation: SuggestedStation | None = opt()
    suggestedStations: list[SuggestedStation] | None = opt()


@dataclass
class HistoryStop:
    """Recorded runs at one station (RailRadar journeys overlay): how often on time, how late on average, the worst."""

    code: str
    event: Literal["arrival", "departure"]
    onTimeRuns: int
    runs: int
    meanLateMinutes: int
    worstLateMinutes: int
    text: str


@dataclass
class HistoryReliability:
    """Cancelled and diverted runs among the train's recent recorded runs: round(rate x runs), runs shown."""

    cancelledRuns: int
    divertedRuns: int
    runsChecked: int
    text: str


@dataclass
class LegHistory:
    label: Literal["history"]
    source: SourceRef
    departure: HistoryStop | None
    arrival: HistoryStop | None
    reliability: HistoryReliability | None
    notes: list[str] = field(default_factory=list)  # "too few recorded runs" for a block left out


@dataclass
class RiskCount:
    n: int
    of: int


@dataclass
class Risk:
    kind: Literal["cancellation", "long-delay", "tight-change", "fog", "flight-fog", "diverted"]
    level: Literal["low", "medium", "high"]
    text: str
    label: Label
    legId: str | None = opt()
    handover: HandoverRef | None = opt()
    count: RiskCount | None = opt()
    fold: bool | None = opt()  # v2.22: a low item the page can fold ("nothing unusual")


@dataclass
class LegFact:
    """v2.21: a statement about a flight leg, not a probability: fog odds at an end, whether the airport can land in
    low visibility, fog-day counts, the airline's fog-season on-time figure, or a rule that applies if it happens."""

    kind: Literal["fog-odds", "landing", "fog-days", "airline-on-time", "if-it-happens"]
    text: str
    label: Label
    source: SourceRef | None
    airport: str | None = opt()
    ruleId: str | None = opt()


@dataclass
class LegEstimate:
    legId: str
    kind: JourneyLegKind
    state: EstimateState
    depart: TimeRange | None
    arrive: TimeRange | None
    inputs: list[EstimateInput]
    source: SourceRef | None
    currentStop: CurrentStop | None = opt()
    platform: str | None = opt()
    scheduledDep: str | None = opt()
    scheduledArr: str | None = opt()
    name: str | None = opt()
    problem: LegProblem | None = opt()
    history: LegHistory | None = opt()  # trains: recorded runs (label history), not a probability
    facts: list[LegFact] | None = opt()  # flights: fog, landing capability, fog days, airline record, rules


@dataclass
class Handover:
    fromLegId: str
    toLegId: str
    verdict: HandoverVerdict
    bufferMinutes: MinutesRange | None
    neededMinutes: int
    reasonCode: ReasonCode
    text: str
    transferMinutes: int | None = opt()  # assumed minutes between two different places in one city (estimate)
    absorbMinutes: int | None = opt()  # how late the arriving leg can be (likely case) before the change is missed
    absorbText: str | None = opt()  # that, set against the arriving train's recorded runs


@dataclass
class HandoverRef:
    fromLegId: str
    toLegId: str


@dataclass
class WeakestLink:
    reasonCode: ReasonCode
    text: str
    legId: str | None = opt()
    handover: HandoverRef | None = opt()


@dataclass
class AirportRef:
    iata: str
    icao: str
    name: str  # full name as published, e.g. "Pantnagar Airport"
    city: str | None = opt()  # for composing "<city> airport" without doubling the word


@dataclass
class LiveFog:
    visibilityM: int | None
    band: FogBand
    observedAt: str


@dataclass
class ForecastFog:
    visibilityM: int | None
    band: FogBand
    hour: str


@dataclass
class FogSkill:
    bssVsClimatology: float
    ci95: list[float]
    testWinter: str
    note: str  # the selection note: airports were chosen after seeing held-out results, so this is optimistic


@dataclass
class FogBlend:
    """The latest airport report blended in: p = (1 - weight) * base + weight * live (live = 1 below 550 m)."""

    weight: float
    leadHours: int
    liveObservedAt: str
    liveBelow550: bool
    base: Literal["model", "climatology"]
    baseProbability: float
    note: str


@dataclass
class FogProbability:
    hour: str
    probability: float
    method: Literal["model", "climatology"]
    label: Label
    issuedAt: str | None
    modelVersion: str | None
    reason: str
    text: str
    source: SourceRef
    skill: FogSkill | None = opt()
    blend: FogBlend | None = opt()
    supersededBy: Literal["forecast", "live"] | None = opt()


@dataclass
class FogModelAirport:
    icao: str
    method: Literal["model", "climatology"]
    reason: str
    bssVsClimatology: float | None = opt()
    ci95: list[float] | None = opt()
    testFogRows: int | None = opt()


@dataclass
class FogHistoryStatus:
    """Reports kept for a model airport: how many were backfilled in one fetch and how many collected live."""

    icao: str
    reports: int
    backfilled: int
    live: int
    oldest: str | None
    newest: str | None
    readyForIssue: str  # the next 18:00 IST issue this status was checked against
    ready: bool  # 160+ hours of reports before that issue
    note: str


@dataclass
class FogModelCard:
    version: str
    predicts: str
    notFor: list[str]
    issuedAtIST: str
    hoursIST: str
    modelAirports: list[str]
    trainingWinters: list[str]
    testWinter: str
    heldOut: dict[str, float]
    selectionNote: str
    gatePassed: bool
    airports: list[FogModelAirport]
    sources: list[SourceRef]
    history: list[FogHistoryStatus] | None = opt()
    selectionNoteShort: str | None = opt()  # one sentence in the asked language; `selectionNote` is the data's text


@dataclass
class RouteFogStop:
    code: str
    legId: str
    passAt: TimeRange | None
    airport: AirportRef | None
    distanceKm: float | None
    reportsEvery: Literal["30min", "hourly", "patchy", "unknown"]
    live: LiveFog | None
    forecast: ForecastFog | None
    historicalPctBelow550: float | None
    method: Literal["live", "forecast", "climatology", "none"]
    caveats: list[ReasonCode]
    sources: list[SourceRef]
    name: str | None = opt()
    fogProbability: FogProbability | None = opt()
    airportText: str | None = opt()  # "Fog reading from Bareilly airport, 10 km away." in the asked language
    historyAirport: AirportRef | None = opt()  # the airport the fog history (and the fog model) is for
    historyDistanceKm: float | None = opt()
    caveatTexts: list[str] | None = opt()  # one sentence per caveat, same order, in the asked language


@dataclass
class Temperature:
    celsius: float
    observedAt: str
    airportIata: str
    label: Label
    source: SourceRef


@dataclass
class TemperatureNote:
    """Why there is no temperature, or a caution about the one given."""

    reasonCode: ReasonCode
    text: str


@dataclass
class TrainAlternative:
    number: str
    from_: str
    to: str
    depart: TimeRange | None
    arrive: TimeRange | None
    liveDelayMinutes: int | None
    spareMinutes: int | None
    replacesLegId: str
    label: Label
    source: SourceRef | None
    name: str | None = opt()
    history: LegHistory | None = opt()  # v2.21: its own recorded runs, when offered inside an assessment


@dataclass
class MoveCheck:
    """v2.23: a second line under the move: check a high-risk later leg before setting out."""

    text: str
    legId: str
    ruleId: str | None = opt()


@dataclass
class Move:
    kind: MoveKind
    rank: int
    reasonCode: ReasonCode
    text: str
    legId: str | None = opt()
    until: str | None = opt()
    deadline: str | None = opt()
    ruleId: str | None = opt()
    alternative: TrainAlternative | None = opt()
    check: MoveCheck | None = opt()
    optionsCount: int | None = opt()  # v2.33: steadier options listed for this trip


@dataclass
class LeaveHome:
    range: TimeRange
    homeToFirstMinutes: int
    platformMarginMinutes: int
    firstLegId: str
    text: str


@dataclass
class WaitAvoided:
    minutes: int
    text: str
    label: Label


@dataclass
class ReceiverSummary:
    arrival: TimeRange | None
    place: str
    shareCode: str | None
    placeName: str | None = opt()  # the arrival place by name (airport city for a flight, station for a train)


@dataclass
class Spoken:
    en: str
    hi: str
    audioKey: str


@dataclass
class Constant:
    id: str
    value: float
    unit: Literal["minutes", "factor", "km", "hours"]
    text: str
    label: Literal["estimate"] = "estimate"


@dataclass
class OptionLeg:
    mode: Literal["train", "flight"]
    number: str
    from_: str
    to: str
    date: str
    depart: str | None = opt()
    arrive: str | None = opt()
    name: str | None = opt()


@dataclass
class OptionEvidence:
    onTimeRuns: int | None = opt()
    runs: int | None = opt()
    cancelledRuns: int | None = opt()
    runsChecked: int | None = opt()
    meanLateMinutes: int | None = opt()


@dataclass
class OptionNote:
    """v2.37: why a risky leg has no steadier option, with the trains seen ("No steadier train after 3:10 pm: ...")."""

    forLegId: str
    text: str


@dataclass
class TripOption:
    """v2.33: a concrete steadier option chosen by plain code from timetables and recorded runs (not availability)."""

    kind: Literal["other-train", "via-change", "earlier-flight", "later-leg", "leave-earlier"]
    title: str
    legs: list[OptionLeg]
    why: str
    tradeoff: str
    label: Label
    note: str  # "Seats and fares not checked."
    forLegId: str | None = opt()
    forHandover: HandoverRef | None = opt()
    evidence: OptionEvidence | None = opt()
    better: list[str] | None = opt()  # v2.35: of cancellations, punctuality, arrival, changes
    worse: list[str] | None = opt()


@dataclass
class VerdictAnswer:
    """v2.27: one traveller question answered: will-it-run, how-late, changes, arrive, leave, fog."""

    key: Literal["will-it-run", "how-late", "changes", "arrive", "leave", "fog"]
    question: str
    answer: str
    label: Label
    level: Literal["low", "medium", "high"] | None = opt()


@dataclass
class Verdict:
    """v2.27: the verdict on the whole trip: the highest risk level, one headline, then the answers."""

    level: Literal["low", "medium", "high"]
    headline: str
    answers: list[VerdictAnswer]


@dataclass
class TripSummary:
    """One trip of a longer itinerary (legs joined by handovers under 12 hours). Only the "now" trip is assessed."""

    index: int  # 1-based, in travel order
    legIds: list[str]
    state: Literal["done", "now", "later"]
    start: str | None  # first departure, ISO with +05:30 (midnight when only the date is known)
    end: str | None
    text: str
    watchFrom: str | None = opt()  # for a later trip: the earliest a night watch can be started for it
    risks: list[Risk] | None = opt()  # ranked; for later trips from recorded runs and fog climatology
    riskSummary: str | None = opt()  # v2.22: one line when every item is low
    verdict: Verdict | None = opt()  # v2.27
    options: list[TripOption] | None = opt()  # v2.33: up to 3 steadier options, ranked
    optionsNote: str | None = opt()  # v2.33: when nothing better exists
    optionsNotes: list[OptionNote] | None = opt()  # v2.37: per risky leg, even when other options exist


@dataclass
class JourneyAssessment:
    generatedAt: str
    journey: Journey
    leaveHome: LeaveHome | None
    legs: list[LegEstimate]
    handovers: list[Handover]
    weakestLink: WeakestLink | None
    routeFog: list[RouteFogStop]
    temperature: Temperature | None
    recommendedMove: Move
    otherMoves: list[Move]
    waitAvoided: WaitAvoided | None
    receiver: ReceiverSummary | None
    spoken: Spoken
    constants: list[Constant]
    sources: list[SourceRef]
    temperatureNote: TemperatureNote | None = opt()
    trips: list[TripSummary] | None = opt()  # set when the journey holds more than one trip
    risks: list[Risk] | None = opt()  # ranked, for the assessed trip
    riskSummary: str | None = opt()  # v2.22: one line when every item is low
    verdict: Verdict | None = opt()  # v2.27
    options: list[TripOption] | None = opt()  # v2.33: up to 3 steadier options, ranked
    optionsNote: str | None = opt()  # v2.33: when nothing better exists
    optionsNotes: list[OptionNote] | None = opt()  # v2.37: per risky leg, even when other options exist
    alternatives: Alternatives | None = opt()  # v2.21: later trains when a change is likely missed or a leg high risk


@dataclass
class ReceiverView:
    code: str
    place: str
    arrival: TimeRange | None
    leaveAt: TimeRange | None
    state: EstimateState
    updatedAt: str
    lang: Lang
    text: str
    sources: list[SourceRef]
    placeName: str | None = opt()
    risk: ReceiverRisk | None = opt()  # v2.26: the top medium or high risk to the arrival being met


@dataclass
class ReceiverRisk:
    level: Literal["medium", "high"]
    text: str


# ---------- ways in ----------


@dataclass
class ParseField:
    legId: str
    field: str
    value: str
    confidence: Literal["high", "medium", "low"]


@dataclass
class MissingFields:
    legId: str
    fields: list[str]


@dataclass
class Discarded:
    kind: Literal["name", "pnr", "booking-ref", "phone", "email"]
    count: int


@dataclass
class ParseResult:
    legs: list[JourneyLeg]
    fields: list[ParseField]
    missing: list[MissingFields]
    discarded: list[Discarded]
    notes: list[str]
    input: Literal["text", "image", "pdf", "voice"]
    sources: list[SourceRef]
    recognisedText: str | None = opt()
    readBy: Literal["text-model", "rules"] | None = opt()  # v2.30: which reader produced the legs


@dataclass
class VoiceJob:
    jobId: str
    status: Literal["pending", "done", "failed"]
    result: ParseResult | None = opt()
    error: str | None = opt()


# ---------- boards, search, alternatives, record ----------


@dataclass
class BoardStation:
    code: str
    name: str
    nameHi: str | None = opt()


@dataclass
class BoardTrain:
    number: str
    scheduledArr: str | None
    scheduledDep: str | None
    expectedArr: str | None
    expectedDep: str | None
    delayMinutes: int | None
    state: Literal["on-time", "delayed", "cancelled", "arrived", "departed", "unknown"]
    name: str | None = opt()  # as RailRadar gives it: English only
    platform: str | None = opt()
    scheduledArrAt: str | None = opt()  # full ISO times (+05:30): no client has to guess the date
    scheduledDepAt: str | None = opt()


@dataclass
class StationBoard:
    station: BoardStation
    windowHours: int
    trains: list[BoardTrain]
    lateCount: int
    worstDelayMinutes: int | None
    fetchedAt: str
    label: Label
    source: SourceRef
    sources: list[SourceRef] | None = opt()  # every credit to print, including station names from stations.json


@dataclass
class StationHit:
    code: str
    name: str
    label: Label
    nameHi: str | None = opt()
    note: str | None = opt()  # e.g. "ALD is now PRYJ" for an old code


@dataclass
class TrainHit:
    number: str
    name: str
    label: Label
    from_: str | None = opt()
    to: str | None = opt()


@dataclass
class Alternatives:
    forLegId: str | None
    trains: list[TrainAlternative]
    flights: list[PlanOption]
    sources: list[SourceRef]
    note: str | None = opt()  # v2.23: e.g. trains from the timetable because the date has no live data yet


@dataclass
class Probability:
    probability: float


@dataclass
class TrackRecordEntry:
    id: str
    kind: Literal["train-arrival", "leave-home", "fog"]
    subject: str
    saidAt: str
    said: TimeRange | Probability
    actual: str | None
    outcome: Literal["within", "early", "late", "hit", "miss", "pending", "unchecked"]
    errorMinutes: int | None  # actual minus our likely time
    outsideMinutes: int | None = opt()  # v2.28: how far outside the range (after latest, or before earliest); 0 inside
    lateVsScheduleMinutes: int | None = opt()  # v2.28: actual minus the timetable
    estimatesGiven: int | None = opt()  # v2.28: how many estimates were given for this run (one is scored)


@dataclass
class TrackRecord:
    since: str
    total: int
    settled: int
    within: int
    misses: int
    medianErrorMinutes: float | None
    recent: list[TrackRecordEntry]
    recentMisses: list[TrackRecordEntry]
    note: str
    medianOutsideMinutes: float | None = opt()  # v2.28: over misses only


# ---------- watch ----------


@dataclass
class NightWatchCreated:
    id: str
    token: str
    status: Literal["active", "pending-email"]
    shareCode: str
    endsAt: str


@dataclass
class WatchAlert:
    at: str
    reasonCode: ReasonCode
    text: str


@dataclass
class Channels:
    push: bool
    email: bool


@dataclass
class NightWatchView:
    id: str
    status: Literal["active", "pending-email", "ended", "stopped"]
    thresholdMinutes: int
    lastLeaveHome: TimeRange | None
    lastMove: MoveKind | None
    lastCheckedAt: str | None
    nextCheckAt: str | None
    endsAt: str
    alerts: list[WatchAlert] = field(default_factory=list)
    channels: Channels = field(default_factory=lambda: Channels(False, False))
