// Fog Link shared contract, v1.
// The backend owns this file. The web app imports these types and never redefines them.
// All times are ISO 8601 with offset (+05:30) unless a field name ends in "IST" (then "HH:MM").

export type Mode = "train" | "flight";
export type Verdict = "safe" | "tight" | "risky" | "unknown";
export type FogBand = "clear" | "mist" | "fog" | "dense"; // >=1000 m, 550-999, 200-549, <200
export type Freshness = "live" | "forecast" | "history" | "schedule" | "sample";
export type Lang = "en" | "hi";

/** Every number shown to a user carries where it came from. */
export interface SourceRef {
  id: string; // e.g. "noaa-awc", "dgca-schedule", "irctc-refund-rules"
  label: string; // credit line to print
  url: string;
  asOf?: string; // document date or fetch time
  freshness: Freshness;
}

// ---------- static data files (data/out/*.json) ----------

export interface Airport {
  iata: string;
  icao: string;
  name: string;
  city: string;
  lat: number;
  lon: number;
  /** Certified for CAT III (lowest visibility) landings per official statement. */
  cat3: boolean;
  capabilityNote: string;
  capabilitySource: SourceRef;
}

export interface FogHour {
  hourIST: number; // 0-23
  reports: number;
  pctBelow1000: number;
  pctBelow550: number;
  pctBelow200: number;
}

export interface FogClimatology {
  icao: string;
  window: string; // "10 Dec to 10 Feb"
  winters: string[]; // ["2023-24","2024-25","2025-26"]
  reports: number;
  days: { total: number; anyBelow550: number; anyBelow200: number };
  byHour: FogHour[];
  source: SourceRef;
}

export interface ScheduledFlight {
  flightNo: string; // "6E 2135"
  airline: string; // IATA code
  airlineName: string;
  origin: string; // IATA
  destination: string; // IATA
  depIST: string; // "07:10"
  arrIST: string;
  days: number[]; // 1 = Monday ... 7 = Sunday
  effectiveFrom: string; // YYYY-MM-DD
  effectiveTo: string;
  aircraft?: string;
}

export interface OnTimeRecord {
  airport: string; // IATA
  airline: string; // IATA or "ALL"
  month: string; // "2026-01", or "2026-01/2026-02" for a fog-season record
  onTimePct: number;
  note?: string;
  /** v1.3: "fog-season" rows are the mean of the listed months; plain monthly rows omit `kind`. */
  kind?: "month" | "fog-season";
  months?: string[];
  inputs?: { month: string; onTimePct: number }[];
}

/** v1.3: data/out/trains.json. `days` are the days the train leaves its SOURCE (1 = Monday). */
export interface TrainTimetable {
  number: string;
  name: string;
  days: number[];
  // `day` (1 = source day) is the day of `dep`, or of `arr` at the last stop. An `arr` later in the clock than `dep`
  // at the same stop was the evening before (a halt across midnight).
  stops: { code: string; name?: string; arr: string | null; dep: string | null; day: number }[];
  source: SourceRef; // asOf = the timetable's publication date
}

/** v1.3: GET /lookup. Legs filled from the published schedule or timetable for that date. */
export interface LookupResult {
  found: boolean;
  legs: Leg[]; // a flight number can fly several sectors; a train gives one leg per from/to asked
  stops?: { code: string; name?: string; arr: string | null; dep: string | null; day: number }[]; // trains
  note?: string;
  source: SourceRef | null;
}

export interface Rule {
  id: string; // "train-late-3h"
  mode: Mode;
  situation: string;
  entitlement: string;
  action: string;
  /** How the deadline is computed, so code (not a model) evaluates it. */
  deadline:
    | { kind: "before"; anchor: DeadlineAnchor; offsetMinutes: number }
    | { kind: "within"; anchor: DeadlineAnchor; offsetMinutes: number }
    | { kind: "none" };
  /** "settled" = read in the official text. "unsettled" = official sources conflict; show both. */
  status: "settled" | "unsettled";
  caveat?: string;
  quote: string; // short exact wording from the source
  source: SourceRef;
  /** v1.1: which situation, detected by code from leg statuses, makes this rule apply. See RuleTrigger. */
  trigger?: RuleTrigger;
  /** v1.2: Hindi text, written in the data file. `quote` stays English: it is the source's exact wording. */
  hi?: { situation: string; entitlement: string; action: string; caveat?: string };
}
/**
 * v1.1. A rule without a trigger is shown for its mode as "if-it-happens".
 * Delays are departure delays from the boarding station or airport, and only a live status counts.
 * - train-late-over-3h: train delay at boarding station over 180 min
 * - train-cancelled / flight-cancelled: leg state "cancelled"
 * - train-missed-connection: next leg is a train with linkedToPrevious, and the connection is risky
 * - user-cancels: the traveller chooses to cancel; always "if-it-happens", deadline still computed
 * - flight-delayed-2h: delay reaching the DGCA meal threshold for the block time: 2 h up to 2.5 h block,
 *   3 h up to 5 h, 4 h beyond (name kept from v1.1)
 * - flight-delayed-over-6h: flight delay over 360 min
 * - flight-delayed-hotel: delay over 24 h, or over 6 h for a departure scheduled 20:00 to 03:00 IST
 * - missed-onward-flight: flight leg preceded by another leg; "now" when that connection is risky
 */
export type RuleTrigger =
  | "train-late-over-3h"
  | "train-cancelled"
  | "train-missed-connection"
  | "user-cancels"
  | "flight-delayed-2h"
  | "flight-delayed-over-6h"
  | "flight-delayed-hotel"
  | "flight-cancelled"
  | "missed-onward-flight";
export type DeadlineAnchor =
  | "scheduledDeparture"
  | "actualDeparture"
  | "scheduledArrival"
  | "actualArrival"
  | "firstLegActualArrival";

// ---------- API ----------

export interface Leg {
  id: string;
  mode: Mode;
  number: string; // train number "12302" or flight "6E 2135"
  name?: string;
  from: string; // station code or airport IATA
  to: string;
  fromName?: string;
  toName?: string;
  scheduledDep: string;
  scheduledArr: string;
  classOrFare?: string;
  farePaid?: number;
  /** For trains: was this ticket linked to the previous one at booking? */
  linkedToPrevious?: boolean;
}

export interface FogPoint {
  time: string; // start of the hour (forecast hours follow the TAF, so they start at :30 IST);
  // for the first point when freshness is "live", the observation time
  visibilityM: number | null;
  band: FogBand;
  freshness: Freshness; // "live" for observations, "forecast" for TAF
  /** v1.1: a TEMPO or PROB group in this hour that is worse than the prevailing forecast. */
  variation?: { kind: string; visibilityM: number; band: FogBand };
}

export interface AirportFog {
  airport: Airport;
  observedAt: string | null;
  visibilityM: number | null;
  band: FogBand;
  /** orLess (v1.1): reported as "M" (below the lowest value measured). trend (v1.1): U up, D down, N no change. */
  runwayVisualRange: { runway: string; metres: number; orMore: boolean; orLess: boolean; trend?: "U" | "D" | "N" }[];
  rawObservation: string | null;
  rawForecast: string | null;
  timeline: FogPoint[]; // hourly, now to +30 h
  // visibilityM/band are the current hour of the timeline. When it is empty, visibilityM is null and band is
  // "clear" only as a placeholder: check visibilityM. source.freshness says whether the value is live or forecast.
  source: SourceRef;
}

export interface LegStatus {
  legId: string;
  freshness: Freshness;
  state: "on-time" | "delayed" | "cancelled" | "diverted" | "departed" | "arrived" | "unknown";
  delayMinutes: number | null;
  expectedDep: string | null;
  expectedArr: string | null;
  platformOrGate?: string;
  note?: string; // e.g. "No live key configured; showing schedule only"
  source: SourceRef | null;
}

export interface FogExposure {
  /** 0 (no fog history) to 100. Higher is worse. */
  score: number;
  depHourPctBelow550: number | null;
  arrHourPctBelow550: number | null;
  forecastBandAtDep: FogBand | null;
  forecastBandAtArr: FogBand | null;
  /** Human-readable arithmetic, one line each, in the order it was applied. */
  reasons: string[];
}

export interface Connection {
  fromLegId: string;
  toLegId: string;
  verdict: Verdict;
  bufferMinutes: number | null; // expected arrival of leg A to scheduled departure of leg B
  neededMinutes: number; // transfer time needed
  arithmetic: string[];
  /** v1.3: minutes late against leg A's SCHEDULED arrival at which the verdict becomes Tight and Risky (0 = already).
   *  Absent when a leg is cancelled or diverted. Lets a slider move without a request per step. */
  delayThresholds?: { tightAtMinutes: number; riskyAtMinutes: number; basis: "scheduledArrival" };
}

export interface Action {
  id: string;
  title: string; // "Leave for the airport by 05:40"
  detail: string;
  deadline: string | null;
  urgency: "now" | "soon" | "later" | "info";
  ruleId?: string;
  link?: { label: string; url: string };
}

/** v1.2: a number the app assumes rather than knows (transfer times, the "tight" margin), for display. */
export interface Assumption {
  id: string; // "tight-margin" or "transfer:<fromLegId>:<toLegId>"
  minutes: number;
  text: string;
}

/** v1.2: GET /examples. Flights are real DGCA schedule rows for tomorrow; train legs are illustrative. */
export interface ExampleTrip {
  id: string;
  title: string;
  legs: Leg[];
  notes: string[];
  illustrativeLegIds: string[];
}

export interface TripAssessment {
  generatedAt: string;
  legs: Leg[];
  statuses: LegStatus[];
  exposures: { legId: string; exposure: FogExposure }[];
  fog: AirportFog[]; // airports touched by the trip (nearest airport for stations)
  connections: Connection[];
  headline: { verdict: Verdict; text: string };
  actions: Action[];
  /** legId (v1.1): the leg this right belongs to; the same rule can appear once per leg. */
  rights: { rule: Rule; applies: "now" | "if-it-happens"; deadline: string | null; legId?: string }[];
  alternatives: PlanOption[];
  sources: SourceRef[];
  assumptions: Assumption[]; // v1.2
  /** v1.3: `alternatives` (flights) and `trainAlternatives` are filled only for a Tight or Risky connection:
   *  later same-day and next-morning (to 12:00) options on the onward leg's route that would be Safe, ranked by
   *  fog exposure. Empty otherwise. */
  trainAlternatives: TrainOption[];
}

export interface PlanOption {
  flight: ScheduledFlight;
  date: string;
  exposure: FogExposure;
  airlineOnTimePct: number | null;
  rank: number;
  tag?: "fog-safest" | "earliest" | "avoid";
  /** v1.1: the month airlineOnTimePct belongs to ("2025-12") and the source note for that record. */
  airlineOnTimeMonth?: string;
  airlineOnTimeNote?: string;
  /** v1.3, alternatives only: minutes to spare given the first leg's current expected arrival (always >= the
   *  Tight margin, so every listed option would be Safe), and the leg it would replace. */
  spareMinutes?: number;
  replacesLegId?: string;
}

/** v1.3: a later train that would make a Tight or Risky connection Safe. Needs trains.json. */
export interface TrainOption {
  leg: Leg;
  exposure: FogExposure;
  spareMinutes: number;
  rank: number;
  replacesLegId: string;
}

export interface Pulse {
  airport: string;
  windowMinutes: number;
  buckets: { start: string; landings: number; takeoffs: number }[];
  /** v1.3: usual movements per 15 minutes in this IST hour from earlier days of polling (at least 3 days with
   *  45+ minutes covered). null, with baselineNote, until then: never call a count "lower than usual" without it. */
  baseline: { hourIST: number; days: number; landingsPer15: number; takeoffsPer15: number } | null;
  baselineNote?: string;
  holding: number; // aircraft currently circling
  freshness: Freshness;
  note?: string;
  source: SourceRef;
}

/** v1.3: Watch my trip. The address is never returned. */
export interface WatchCreated {
  id: string;
  status: "pending";
}
export interface WatchView {
  id: string;
  status: "pending" | "active";
  lang: Lang;
  legs: Leg[];
  transferMinutes: number | null;
  lastVerdict: Verdict | null;
  lastCheckedAt: string | null;
  nextCheckAt: string | null;
  endsAt: string;
}

export interface ApiError {
  error: string;
  detail?: string;
}

// Endpoints (all JSON, prefix /api):
//   GET  /health                               -> { ok: true, store: string, liveSources: Record<string, boolean>,
//                                                   dataFiles: Record<string, "data/out" | "stand-in" | "missing">,
//                                                   features: { watch: boolean } }  (dataFiles v1.1, features v1.3)
//   GET  /airports                             -> Airport[]
//   GET  /fog?airports=DEL,LKO                 -> AirportFog[]
//   GET  /climatology/:icao                    -> FogClimatology
//   GET  /plan?from=DEL&to=BLR&date=YYYY-MM-DD -> PlanOption[]
//   POST /trip/assess   { legs: Leg[], transferMinutes?: number, lang?: Lang,
//                         assumeDelayMinutes?: Record<legId, number> }   -> TripAssessment
//                       assumeDelayMinutes (v1.3, what-if, 0-1440): that leg arrives this many minutes after its
//                       schedule, replacing any live time, for the connection out of it.
//   GET  /lookup?mode=flight|train&number=6E%202329&date=YYYY-MM-DD[&from=LKO&to=NDLS]  -> LookupResult (v1.3)
//   GET  /examples?lang=hi                     -> ExampleTrip[]   (v1.2)
// v1.2 language: every sentence the API writes (headline, reasons, arithmetic, actions, notes, assumptions, rule
// text) comes from templates in the requested language. GET endpoints take ?lang=en|hi, POST bodies take "lang".
// Default "en". Codes, numbers and times stay in digits and Latin letters.
//   POST /ticket/parse  { text: string }       -> { legs: Leg[], confidence: "high"|"low", notes: string[],
//                                                   missing: { legId: string; fields: string[] }[] }  (missing v1.1;
//                                                   a missing time is sent as "" and listed here for the user to fill)
//   POST /explain       { trip: { legs: Leg[], transferMinutes?: number }, lang?: Lang }   (v1.2.1, preferred)
//                     | { assessment: TripAssessment, lang?: Lang }
//                       -> { text: string, generatedBy: "model"|"template" }
//                       With `trip` the server assesses the legs itself and a text model (if configured) may reword
//                       it; an `assessment` sent back by the client is explained from the template only.
//   GET  /pulse?airport=DEL                    -> Pulse
//   GET  /rules                                -> Rule[]
//   GET  /sources                              -> SourceRef[]
//   POST /watch  { trip: { legs, transferMinutes? }, email: string, lang? }  -> 202 WatchCreated   (v1.3)
//   POST /watch/:id/confirm  { token }          -> WatchView
//   GET  /watch/:id      header X-Watch-Token   -> WatchView
//   DELETE /watch/:id    header X-Watch-Token   -> 204
//   Errors: 404 not-found (unknown id or wrong token), 400 bad-request, 429 watch-limit (detail = cap code).
//   Email links: {FOGLINK_PUBLIC_BASE_URL}/watch/confirm#id=..&token=.. and /watch/stop#id=..&token=.. (fragment,
//   so the token never reaches a server or CDN log).

// =====================================================================================================================
// v2 (19 Dec 2026): whole-trip, leave-home-time engine. Additive: every v1 shape and endpoint above stays.
// v2 endpoints live under /api/v2. Every estimated time is a TimeRange; every figure carries a Label and a SourceRef.
// Personal data: names, PNR, booking references, phone numbers and emails are dropped at parse time and never
// returned, stored or logged. Plain code decides every number, verdict and move; no text model is used anywhere.
// =====================================================================================================================

/** How a figure was obtained. "estimate" = our own arithmetic on other inputs (its constants are labelled). */
export type Label = "live" | "forecast" | "history" | "estimate" | "schedule" | "sample";

/** Every estimated time. earliest <= likely <= latest, ISO 8601 with +05:30. */
export interface TimeRange {
  earliest: string;
  likely: string;
  latest: string;
  label: Label;
}

/** A minutes figure with spread (buffers, delays). min <= likely <= max. */
export interface MinutesRange {
  min: number;
  likely: number;
  max: number;
}

// ---------- the trip (input) ----------

export type JourneyLegKind = "train" | "flight" | "appointment" | "ground";

export interface TrainLegInput {
  kind: "train";
  id: string;
  number: string; // "12302"
  from: string; // boarding station code "NDLS"
  to: string; // alighting station code
  date: string; // YYYY-MM-DD, the day the user boards (not the train's source day)
  fromName?: string;
  toName?: string;
  fromNameHi?: string; // v2.11
  toNameHi?: string; // v2.11
  scheduledDep?: string; // filled by the server from the schedule when absent
  scheduledArr?: string;
}

export interface FlightLegInput {
  kind: "flight";
  id: string;
  number: string; // "6E 2135"
  from: string; // IATA
  to: string;
  fromName?: string; // v2.12: names kept from the editor and echoed back
  toName?: string;
  fromNameHi?: string;
  toNameHi?: string;
  date: string; // YYYY-MM-DD local departure date
  scheduledDep?: string;
  scheduledArr?: string;
}

/** "I must be at X by HH:MM": check-in close, an exam, an interview, a wedding. No personal names. */
export interface AppointmentLegInput {
  kind: "appointment";
  id: string;
  place: string; // station code, IATA or free text ("Exam centre, Lucknow")
  by: string; // ISO time
  what?: "check-in" | "exam" | "interview" | "event" | "other";
}

/** Getting from one point to the next on the ground (taxi, walk, metro). */
export interface GroundLegInput {
  kind: "ground";
  id: string;
  minutes: number; // 0-600
  note?: string;
}

export type JourneyLeg = TrainLegInput | FlightLegInput | AppointmentLegInput | GroundLegInput;

/** The v2 trip: an ordered chain. Handovers are between consecutive train/flight/appointment legs. */
export interface Journey {
  legs: JourneyLeg[]; // 1-8
  homeToFirstMinutes: number; // home to the first station or airport, 0-600
  lang: Lang;
}

// ---------- the assessment (output) ----------

/** Plain reason codes. The web app owns their wording in en and hi; the API also sends `text` in the asked lang. */
export type ReasonCode =
  | "on-time-so-far"
  | "running-late"
  | "leave-time-passed" // v2.4
  | "late-over-3h"
  | "cancelled"
  | "diverted" // v2.20: live: diverted (state "diverted" when it will not reach the traveller's station)
  | "partially-cancelled" // v2.20: live: the run stops short of the traveller's station (state "cancelled")
  | "rescheduled" // v2.20: live: leaves later than its timetable
  | "history-spread" // v2.29: latest bound widened from the train's recorded runs at that stop
  | "not-started-yet"
  | "no-live-data"
  | "fog-observed-on-route"
  | "fog-forecast-on-route"
  | "fog-usual-on-route"
  | "usual-further-loss"
  | "handover-safe"
  | "handover-tight"
  | "handover-miss"
  | "appointment-at-risk"
  | "refund-open-until-departure"
  | "refund-window-closed"
  | "flight-delay-over-6h"
  | "flight-cancelled"
  | "better-train-available"
  | "receiver-should-wait"
  | "airport-far" // nearest reporting airport is far from this stop
  | "airport-reports-rarely"
  | "no-airport" // v2.6
  | "no-fog-reading-near" // v2.8: no airport within 120 km reported in the last 3 hours (just checked)
  | "train-data-limit" // v2.9: our RailRadar allowance is used up; LegEstimate.problem.resetsAt
  | "train-not-found"
  | "train-does-not-run-this-way" // problem.trainRoute gives where it really runs
  | "station-not-on-route"
  | "train-does-not-run-that-day"
  | "source-down"
  | "timetable-not-live" // an input: the leg is timed from the timetable (cached), not live
  | "weather-unavailable" // v2.8: the airport weather fetch failed
  | "no-temperature-report" // v2.6
  | "sample-data";

export interface EstimateInput {
  kind: "schedule" | "live-delay" | "usual-further-loss" | "route-fog" | "platform-margin" | "home-travel" | "history-spread"; // v2.29
  minutes: number | null; // contribution to the likely time
  widenMinutes?: number; // added to `latest` by this input (fog widening)
  reasonCode: ReasonCode;
  text: string; // one line, in the asked language
  label: Label;
  source: SourceRef | null;
}

/** v2.20: recorded runs at one station (RailRadar journeys overlay). Counts, never a probability. */
export interface HistoryStop {
  code: string;
  event: "arrival" | "departure";
  onTimeRuns: number;
  runs: number;
  meanLateMinutes: number; // negative: early on average
  worstLateMinutes: number;
  text: string; // "On time on 43 of 72 recorded runs at Lucknow; about 30 min late on average; worst recorded 204 min."
}

/** v2.20: per train leg; a block with fewer than 10 recorded runs is left out and named in `notes`. */
export interface LegHistory {
  label: "history";
  source: SourceRef; // railradar, freshness "history"
  departure: HistoryStop | null; // at the boarding station
  arrival: HistoryStop | null; // at the alighting station
  reliability: { cancelledRuns: number; divertedRuns: number; runsChecked: number; text: string } | null;
  notes: string[];
}

/** v2.20: one ranked risk. Levels come from named thresholds in `constants` (risk-*). */
export interface Risk {
  kind: "cancellation" | "long-delay" | "tight-change" | "fog" | "flight-fog" | "diverted";
  level: "low" | "medium" | "high";
  text: string;
  label: Label; // history, estimate, live, or the fog odds' own label
  legId?: string;
  handover?: { fromLegId: string; toLegId: string };
  count?: { n: number; of: number }; // "3 of 14 recorded runs"; fog: "n mornings in 10"
  /** v2.22: true on a low item the page can fold ("nothing unusual in its recorded runs"). */
  fold?: boolean;
}

/** v2.21: a statement about a flight leg (not a probability). */
export interface LegFact {
  kind: "fog-odds" | "landing" | "fog-days" | "airline-on-time" | "if-it-happens";
  text: string;
  label: Label;
  source: SourceRef | null;
  airport?: string;
  ruleId?: string; // if-it-happens: rules.json id (flight-delay-meals, flight-delay-6h)
}

export interface LegEstimate {
  legId: string;
  kind: JourneyLegKind;
  state: "on-time" | "delayed" | "cancelled" | "diverted" | "departed" | "arrived" | "not-started" | "unknown";
  depart: TimeRange | null; // at the user's boarding point
  arrive: TimeRange | null; // at the user's alighting point
  inputs: EstimateInput[]; // in the order they were applied
  /** Trains: where the train is now, from the live feed. */
  currentStop?: { code: string; name?: string; at: string | null; label: Label };
  platform?: string;
  scheduledDep?: string;
  scheduledArr?: string;
  name?: string; // train or flight name
  source: SourceRef | null;
  /** v2.20: trains: recorded runs at the boarding and alighting stations, cancellations and diversions. */
  history?: LegHistory;
  /** v2.21: flights: fog odds at each end at the scheduled hour, CAT III status of the arrival airport, fog-day counts,
   *  the airline's DGCA fog-season on-time figure at that airport (DEL, LKO), and the rules that apply if it happens. */
  facts?: LegFact[];
  /** v2.9: why this leg cannot be timed (then depart and arrive are null and the move is "cannot-assess"). */
  problem?: {
    reasonCode: ReasonCode;
    text: string;
    resetsAt?: string;
    trainRoute?: { from: string; to: string };
    /** v2.10: a station of the same city (within 12 km) that the train does use, for a one-tap fix. */
    suggestedStation?: { code: string; name: string; nameHi?: string; role: "from" | "to" };
    suggestedStations?: { code: string; name: string; nameHi?: string; role: "from" | "to" }[];
  };
}

export interface Handover {
  fromLegId: string;
  toLegId: string;
  verdict: "safe" | "tight" | "miss" | "unknown";
  bufferMinutes: MinutesRange | null; // next departure (or appointment) minus arrival (+ ground minutes)
  neededMinutes: number; // v2.18: 45 for a flight to a flight at the same airport ("flight-connection")
  reasonCode: ReasonCode;
  text: string;
  /** v2.18: the arrival and the next departure are different places in one city (Agra airport, Agra Cantt): this many
   *  minutes (constant "city-transfer", an estimate) are taken off the spare time and the text says so. Not set when
   *  the journey has a ground leg there; send one to change the minutes. */
  transferMinutes?: number;
  /** v2.20: how late the arriving leg can be against its timetable before this change is missed. */
  absorbMinutes?: number;
  /** v2.20: "You miss this only if 11905 is more than 65 min late. It was on time on 43 of 72 recorded runs; worst
   *  204 min." (or "never that late in 72 recorded runs"). */
  absorbText?: string;
}

export interface WeakestLink {
  legId?: string;
  handover?: { fromLegId: string; toLegId: string };
  reasonCode: ReasonCode;
  text: string;
}

export interface RouteFogStop {
  code: string;
  name?: string;
  legId: string;
  passAt: TimeRange | null; // when the train or flight is expected here
  /** v2.8: the nearest airport that reported in the last 3 hours, within 120 km (live report and forecast come
   *  from it); null when none did ("no-fog-reading-near"). */
  airport: { iata: string; icao: string; name: string; city?: string } | null;
  distanceKm: number | null;
  reportsEvery: "30min" | "hourly" | "patchy" | "unknown";
  live: { visibilityM: number | null; band: FogBand; observedAt: string } | null;
  forecast: { visibilityM: number | null; band: FogBand; hour: string } | null; // TAF hour nearest passAt
  historicalPctBelow550: number | null; // climatology for the passAt hour
  /** Which figure is used for this stop's fog, in this order of preference when available. */
  method: "live" | "forecast" | "climatology" | "none";
  caveats: ReasonCode[]; // "airport-far", "airport-reports-rarely"
  sources: SourceRef[];
  /** v2.1: chance of fog below 550 m in the passing hour, 00-11 IST only. Separate from any score; never a verdict. */
  fogProbability?: FogProbability;
  /** v2.4: "Pantnagar airport, 73 km away." in the asked language, and one sentence per caveat (same order). */
  airportText?: string;
  caveatTexts?: string[];
  /** v2.8: the airport the fog history and the fog model are for (the station's measured fog airport, within
   *  120 km); may differ from `airport`. */
  historyAirport?: { iata: string; icao: string; name: string; city?: string };
  historyDistanceKm?: number;
}

/** v2.1. "model" only at the fog model's airports (GET /v2/model `modelAirports`), after its 18:00 IST issue and with
 *  7 days of reports; otherwise the 11-winter climatology (1 Nov to 28 Feb) with `reason` saying why. */
export interface FogProbability {
  hour: string; // start of the IST hour
  probability: number; // 0-1: chance that at least one airport report in that hour is below 550 m
  method: "model" | "climatology";
  label: Label; // "forecast" for the model, "history" for climatology
  issuedAt: string | null; // model: 18:00 IST the evening before
  modelVersion: string | null;
  reason: string;
  text: string; // "about 6 mornings in 10", in the asked language, with the method's limit
  source: SourceRef;
  /** Model only: held-out skill. Always show `note` with it: the airports were chosen after seeing held-out
   *  results, so the figure is optimistic. */
  skill?: { bssVsClimatology: number; ci95: number[]; testWinter: string; note: string };
  /** v2.2: the latest airport report (from the last hour) blended in: p = (1 - weight) * base + weight * live, with
   *  weights by lead hour from data/out/fog_blend_weights.json. With a model base the report can only raise the
   *  figure, and only up to the climatology blend (weights against the model were not derived). */
  /** v2.4: set when the official forecast (TAF) for the passing hour, or the airport's report at that time, has fog
   *  below 550 m. Then show the forecast or report, not `probability`; `text` says why. */
  supersededBy?: "forecast" | "live";
  blend?: {
    weight: number;
    leadHours: number;
    liveObservedAt: string;
    liveBelow550: boolean;
    base: "model" | "climatology";
    baseProbability: number;
    note: string;
  };
}

/** v2.2: GET /v2/track-record/fog[?airport=ICAO]. Forward test of the 18:00 forecast on data the model never saw
 *  (data/out/track_record_fog.json). Without ?airport, mornings come without `hours`. */
export interface FogTrackRecord {
  version: string;
  what: string;
  rules: string;
  model: string;
  period: { from: string; to: string; issueHour: number };
  freshness: "history";
  overall: Record<string, unknown>;
  modelAirports: string[];
  byAirport: Record<string, { summary: FogTrackSummary; mornings: FogTrackMorning[] }>;
  source: SourceRef;
  note: string; // v2.4, in the asked language
  lang: Lang;
}
export interface FogTrackSummary {
  productMethod: "model" | "climatology";
  productMethodReason: string;
  morningsScored: number;
  fogMornings: number;
  clearMornings: number;
  hoursScored: number;
  fogHours: number;
  outcomes: Record<string, number>;
  brier: { model: number; climatology: number; persistence: number };
  /** A sentence when there were too few fog mornings to score: show it as is, and no number. */
  skill: { vsClimatology: number; vsClimatologyCi95: number[]; vsPersistence: number; vsPersistenceCi95: number[] } | string;
  reliability: { bin: string; n: number; meanPredicted: number; observedFrequency: number }[];
  skillText: string; // v2.4: `skill` as one sentence in the asked language (numbers, or the too-few sentence)
  productMethodReasonText: string; // v2.4, in the asked language
}
export interface FogTrackMorning {
  date: string;
  issuedAt: string;
  productMethod: "model" | "climatology";
  hours?: { hour: number; model: number; climatology: number; product: number; observedFog: 1 | 0 | null; lowestVisibilityM: number | null }[];
  observed: { labelledHours: number; fogHours: number[]; fogMorning: boolean; lowestVisibilityM: number | null };
  forecast:
    | { status: string; peakProbability: number; peakHour: number; peakModel: number; peakClimatology: number }
    | { status: "no forecast"; reason: string };
  /** "fog forecast, fog seen" | "fog not forecast, fog seen (miss)" | "fog forecast, not seen (false alarm)" |
   *  "clear forecast, clear" | "no forecast" | "not scored: no reports that morning" (0.5 display threshold). */
  outcome: string;
  outcomeText: string; // v2.4: `outcome` in the asked language
}

/** v2.1: GET /v2/model (404 when no model is shipped). */
export interface FogModelCard {
  version: string;
  predicts: string;
  notFor: string[];
  issuedAtIST: string; // "18:00"
  hoursIST: string; // "00-11"
  modelAirports: string[]; // ICAO
  trainingWinters: string[];
  testWinter: string;
  heldOut: Record<string, number>; // overall held-out metrics, model and baselines (Brier, log loss, BSS, ...)
  selectionNote: string;
  gatePassed: boolean; // false: the configuration as a whole failed its gate; per-airport use only
  airports: { icao: string; method: "model" | "climatology"; reason: string; bssVsClimatology?: number; ci95?: number[]; testFogRows?: number }[];
  sources: SourceRef[];
  /** v2.3: reports kept per model airport, split into backfilled (one fetch when collection started) and collected
   *  live; `ready` = 160+ hours of reports before the next 18:00 IST issue. */
  selectionNoteShort?: string; // v2.4: one sentence in the asked language; `selectionNote` is the data's English text
  history?: {
    icao: string;
    reports: number;
    backfilled: number;
    live: number;
    oldest: string | null;
    newest: string | null;
    readyForIssue: string;
    ready: boolean;
    note: string;
  }[];
}

export interface Temperature {
  celsius: number;
  observedAt: string;
  airportIata: string;
  label: Label; // "live"
  source: SourceRef;
}

export interface TrainAlternative {
  number: string;
  name?: string;
  history?: LegHistory; // v2.21: inside an assessment
  from: string;
  to: string;
  depart: TimeRange | null;
  arrive: TimeRange | null;
  liveDelayMinutes: number | null;
  spareMinutes: number | null; // at the next handover, likely case
  replacesLegId: string;
  label: Label;
  source: SourceRef | null;
}

export type MoveKind =
  | "cannot-assess" // v2.9: a train leg could not be timed; LegEstimate.problem says why; no leave time is given
  | "leave-as-planned"
  | "leave-by" // v2.4: now is inside the leave window: leave by `deadline`
  | "leave-now" // v2.4: the latest safe leave time (`deadline`) has passed
  | "wait-at-home"
  | "take-alternative-train"
  | "cancel-and-refund"
  | "rebook-or-refund-flight"
  | "tell-receiver"
  | "fix-handover"; // v2.18: a handover is likely to be missed; `legId` is the leg after it. Ranks above leave advice.

export interface Move {
  kind: MoveKind;
  rank: number; // 1 = recommended
  reasonCode: ReasonCode;
  text: string;
  legId?: string;
  until?: string; // wait-at-home: stay home until this time
  deadline?: string | null; // cancel-and-refund: claim before this (the train's actual departure: estimated)
  ruleId?: string; // from GET /rules
  alternative?: TrainAlternative;
  /** v2.23: a second line when a later train leg is high risk for cancellation: check it runs before setting out,
   *  what to do if not (first later train, or ask for the next one), and the cancelled-train rule's text. */
  check?: { text: string; legId: string; ruleId?: string };
  /** v2.33: how many steadier options are listed for this trip ("2 better options below"). */
  optionsCount?: number;
}

export interface LeaveHome {
  range: TimeRange; // latest is never after the earliest plausible departure minus travel and margin
  homeToFirstMinutes: number;
  platformMarginMinutes: number;
  firstLegId: string;
  text: string;
}

export interface ReceiverView {
  code: string; // short share code
  place: string;
  placeName?: string;
  arrival: TimeRange | null;
  /** Receiver's own leave-at, when they gave their travel minutes (?travel=). */
  leaveAt: TimeRange | null;
  state: LegEstimate["state"];
  updatedAt: string;
  lang: Lang;
  text: string;
  sources: SourceRef[];
  /** v2.26: the top medium or high risk to the arrival being met (cancellation, diversion or long delay on the last
   *  leg, or a tight or missed change into it), in the receiver's language; absent when all are low. */
  risk?: { level: "medium" | "high"; text: string };
}

export interface JourneyAssessment {
  generatedAt: string;
  journey: Journey; // as resolved (schedule times filled in)
  leaveHome: LeaveHome | null; // null when the first leg cannot be timed
  legs: LegEstimate[];
  handovers: Handover[];
  weakestLink: WeakestLink | null;
  routeFog: RouteFogStop[];
  temperature: Temperature | null; // at the origin's nearest reporting airport
  /** v2.6: why `temperature` is null (airport silent for 3 h, no temperature in its report, no airport), or a caution
   *  when it comes from a far airport. */
  temperatureNote?: { reasonCode: ReasonCode; text: string };
  recommendedMove: Move;
  otherMoves: Move[]; // ranked
  /** Scheduled departure minus advised arrival at the station; label "estimate". */
  waitAvoided: { minutes: number; text: string; label: Label } | null;
  /** v2.19: `placeName`: the arrival place by name (an airport's city for a flight, the station for a train). */
  receiver: { arrival: TimeRange | null; place: string; shareCode: string | null; placeName?: string } | null;
  spoken: { en: string; hi: string; audioKey: string }; // GET /v2/speak/:audioKey?lang=
  constants: { id: string; value: number; unit: "minutes" | "factor" | "km" | "hours"; text: string; label: "estimate" }[];
  sources: SourceRef[];
  /** v2.17: present only when the journey holds more than one trip (legs joined by handovers under 12 hours; without
   *  times, legs two or more days apart). Only the "now" trip is assessed: `legs`, `handovers`, `leaveHome` and the
   *  moves cover it alone, while `journey` still holds every leg. */
  trips?: TripSummary[];
  /** v2.20: ranked risks for the assessed trip (at most 5). */
  risks?: Risk[];
  /** v2.22: one line when every risk is low. */
  riskSummary?: string;
  /** v2.27: the verdict on the assessed trip: lead with this; the leave time is one of its answers. */
  verdict?: TripVerdict;
  /** v2.33: up to 3 steadier options, ranked, for medium or high risks. */
  options?: TripOption[];
  /** v2.33: why there is none ("No better option found: ..."). */
  optionsNote?: string;
  /** v2.37: per risky train leg without a steadier option, even when other options exist (times as "3:10 pm"). */
  optionsNotes?: { forLegId: string; text: string }[];
  /** v2.21: up to three later trains (each with `history`) when the move is "fix-handover" for a train leg, or a
   *  train leg is high risk for cancellation. */
  alternatives?: Alternatives;
}

/** v2.27: one traveller question answered, in this order when present. */
export interface VerdictAnswer {
  key: "will-it-run" | "how-late" | "changes" | "arrive" | "leave" | "fog";
  question: string; // "Will it run?"
  answer: string; // "11905 was cancelled on 3 of its last 14 recorded runs"
  label: Label;
  level?: "low" | "medium" | "high";
}

/** v2.27: the verdict on the whole trip, ahead of the leave time. Plain code from the risks and handovers.
 *  (Named TripVerdict: `Verdict` is the v1 connection verdict.) */
export interface TripVerdict {
  level: "low" | "medium" | "high"; // the highest risk level
  headline: string; // "One serious risk on this trip: ..." / "This trip should work, with 1 thing to watch: ..." /
  // "This trip looks steady: ..."; a cannot-assess trip keeps its own text
  answers: VerdictAnswer[];
}

/** v2.33: a steadier option, chosen by plain code from timetables and recorded runs. Not availability. */
export interface TripOption {
  kind: "other-train" | "via-change" | "earlier-flight" | "later-leg" | "leave-earlier";
  title: string; // "Train 14681 at 21:00", "12903, then 12011 via Ambala", "Flight 6E 6081 at 07:10"
  legs: { mode: Mode; number: string; from: string; to: string; date: string; depart?: string; arrive?: string; name?: string }[];
  why: string; // one sentence with counts
  tradeoff: string; // "Arrives 1 h 47 min later." / "One extra change."
  label: Label;
  note: string; // always "Seats and fares not checked."
  forLegId?: string;
  forHandover?: { fromLegId: string; toLegId: string };
  evidence?: { onTimeRuns?: number; runs?: number; cancelledRuns?: number; runsChecked?: number; meanLateMinutes?: number };
  /** v2.35: both sides against the planned leg. */
  better?: OptionSide[];
  worse?: OptionSide[];
}

/** v2.35/v2.37: what an option improves or worsens against the plan. Flights use change-time, leave-earlier, fog,
 *  airline (a different airline: separate ticket and baggage). */
export type OptionSide =
  | "cancellations" | "punctuality" | "arrival" | "changes" | "change-time" | "leave-earlier" | "fog" | "airline";

/** v2.17: one trip of a longer itinerary. */
export interface TripSummary {
  index: number; // 1-based, in travel order
  legIds: string[];
  state: "done" | "now" | "later";
  start: string | null; // first departure, ISO +05:30 (midnight when only the date is known)
  end: string | null;
  text: string; // "Trip 2 of 3, 15 Jan: we will check this nearer the day"
  /** For a later trip: the earliest a night watch can be started for it (7 days before `start`). To watch it, send
   *  only its legs as the journey of POST /v2/watch. */
  watchFrom?: string;
  /** v2.20: ranked risks; for a later trip from recorded runs and fog climatology for that date and hour. */
  risks?: Risk[];
  /** v2.22: one line when every item is low: "12013: on time on 80 of 82 recorded runs; nothing unusual." */
  riskSummary?: string;
  /** v2.27: later trips answer will-it-run, how-late and fog from history; "leave" says when checking opens. */
  verdict?: TripVerdict;
  /** v2.33: up to 3 steadier options, ranked, for medium or high risks. */
  options?: TripOption[];
  /** v2.33: why there is none ("No better option found: ..."). */
  optionsNote?: string;
  /** v2.37: per risky train leg without a steadier option, even when other options exist (times as "3:10 pm"). */
  optionsNotes?: { forLegId: string; text: string }[];
}

// ---------- ways in ----------

export interface ParseField {
  legId: string;
  field: string; // "number", "from", "to", "date", "time", "by"
  value: string;
  confidence: "high" | "medium" | "low";
}

export interface ParseResult {
  legs: JourneyLeg[];
  fields: ParseField[];
  missing: { legId: string; fields: string[] }[];
  /** What was dropped and never returned or stored: counts only, never the values. */
  discarded: { kind: "name" | "pnr" | "booking-ref" | "phone" | "email"; count: number }[];
  notes: string[];
  input: "text" | "image" | "pdf" | "voice";
  /** v2.5: no longer returned (free text can hold personal data the scrubber does not know). Kept in the type for
   *  compatibility; always absent. */
  recognisedText?: string;
  sources: SourceRef[]; // e.g. Amazon Textract / Amazon Transcribe credit
  /** v2.30: which reader produced the legs: the text model (validated by code) or the rule parser. */
  readBy?: "text-model" | "rules";
}

export interface VoiceJob {
  jobId: string;
  status: "pending" | "done" | "failed";
  result?: ParseResult;
  error?: string;
}

// ---------- boards, search, alternatives, record ----------

export interface StationBoard {
  station: { code: string; name: string; nameHi?: string };
  windowHours: number;
  trains: {
    number: string;
    name?: string;
    scheduledArr: string | null;
    scheduledDep: string | null;
    expectedArr: string | null;
    expectedDep: string | null;
    delayMinutes: number | null;
    state: "on-time" | "delayed" | "cancelled" | "arrived" | "departed" | "unknown";
    platform?: string;
    /** v2.12: the scheduled times as full ISO (+05:30); `scheduledArr`/`scheduledDep` stay "HH:MM". */
    scheduledArrAt?: string;
    scheduledDepAt?: string;
  }[]; // train names are as RailRadar gives them: English only
  lateCount: number; // delay >= 15 min
  worstDelayMinutes: number | null;
  fetchedAt: string;
  label: Label;
  source: SourceRef;
  sources?: SourceRef[]; // v2.7: every credit to print, including OpenStreetMap when a Hindi station name is shown
}

/** v2.12: from our own stations.json (never RailRadar): `name` is always English, `nameHi` when known, whatever the
 *  asked language. Old codes (ALD, MGS) find their current station. */
export interface StationHit {
  code: string;
  name: string;
  nameHi?: string;
  note?: string; // v2.14: for an old code, "ALD is now PRYJ" (in the asked language)
  label: Label;
}

/** v2.12: from trains already known here; only an exact unknown 5-digit number is looked up, on a separate small
 *  search allowance, so typing never uses up the assessment allowance. Names are English. */
export interface TrainHit {
  number: string;
  name: string;
  from?: string;
  to?: string;
  label: Label;
}

export interface Alternatives {
  forLegId: string | null;
  trains: TrainAlternative[];
  flights: PlanOption[];
  sources: SourceRef[];
  /** v2.23: e.g. "Later trains from the timetable for 9 Jan (no live data that far ahead); check they run that day." */
  note?: string;
}

export interface TrackRecordEntry {
  id: string;
  kind: "train-arrival" | "leave-home" | "fog";
  subject: string; // "12302 at CNB", "VILK 06:00"
  saidAt: string;
  said: TimeRange | { probability: number };
  actual: string | null; // actual time, or "fog" / "no-fog"
  outcome: "within" | "early" | "late" | "hit" | "miss" | "pending" | "unchecked"; // v2.29: unchecked = no observed arrival 24 h after schedule
  errorMinutes: number | null;
  /** v2.28: minutes outside the range (after latest, or before earliest); 0 when inside. */
  outsideMinutes?: number;
  /** v2.28: actual arrival minus the timetable (how late the train was, not how wrong we were). */
  lateVsScheduleMinutes?: number;
  /** v2.28: estimates given for this run; only one is scored. */
  estimatesGiven?: number;
}

export interface TrackRecord {
  since: string;
  total: number;
  settled: number;
  within: number; // actual inside the range we gave
  misses: number;
  medianErrorMinutes: number | null;
  recent: TrackRecordEntry[];
  recentMisses: TrackRecordEntry[];
  note: string;
  /** v2.28: median minutes outside the range, over misses only. (`medianErrorMinutes` is against our likely time.) */
  medianOutsideMinutes?: number;
}

// ---------- watch and share ----------

/** Standard Web Push subscription (PushSubscription.toJSON()). */
export interface PushSubscriptionInput {
  endpoint: string; // https only
  keys: { p256dh: string; auth: string };
}

export interface NightWatchCreated {
  id: string;
  token: string; // shown once; send as X-Watch-Token
  status: "active" | "pending-email";
  shareCode: string;
  endsAt: string;
}

export interface NightWatchView {
  id: string;
  status: "active" | "pending-email" | "ended" | "stopped";
  thresholdMinutes: number;
  lastLeaveHome: TimeRange | null;
  lastMove: MoveKind | null;
  lastCheckedAt: string | null;
  nextCheckAt: string | null;
  endsAt: string;
  alerts: { at: string; reasonCode: ReasonCode; text: string }[];
  channels: { push: boolean; email: boolean };
}

// v2 endpoints (prefix /api/v2, JSON unless noted; GET endpoints take ?lang=en|hi):
//   POST /v2/assess          { journey: Journey }                       -> JourneyAssessment
//   POST /v2/parse           { text: string, lang? }                    -> ParseResult
//   POST /v2/parse/upload    body: image/jpeg|image/png|application/pdf, at most 4 MB -> ParseResult
//                            (file read by Amazon Textract, then deleted; never stored)
//   POST /v2/parse/voice     body: audio/webm|audio/ogg|audio/mp4|audio/wav|audio/mpeg, at most 4 MB, 60 s
//                            -> 202 VoiceJob (pending); GET /v2/parse/voice/:jobId -> VoiceJob
//   GET  /v2/speak/:audioKey?lang=en|hi        -> audio/mpeg (a summary this server generated; never arbitrary text)
//   GET  /v2/stations/:code/board?hours=2|4|6|8 -> StationBoard
//   GET  /v2/search/stations?q=&lang=          -> StationHit[]
//   GET  /v2/search/trains?q=                  -> TrainHit[]
//   GET  /v2/alternatives?from=&to=&date=&after=ISO[&legId=] -> Alternatives
//   GET  /v2/track-record                      -> TrackRecord
//   GET  /v2/model                             -> FogModelCard (v2.1; 404 when none is shipped)
//   GET  /v2/track-record/fog[?airport=ICAO]   -> FogTrackRecord (v2.2; 404 when none is shipped)
//   v2.4: GET /v2/model, /v2/track-record and /v2/track-record/fog take ?lang=en|hi.
//   POST /v2/share           { journey: Journey }                       -> { code: string }
//   GET  /v2/share/:code?travel=minutes&lang=  -> ReceiverView (no personal data)
//   GET  /v2/push/key                          -> { vapidPublicKey: string | null }
//   POST /v2/watch           { journey, push?: PushSubscriptionInput, email?: string, thresholdMinutes?: 10-120 }
//                            -> 201 NightWatchCreated (at least one of push, email; email needs confirming)
//   GET  /v2/watch/:id       header X-Watch-Token -> NightWatchView
//   DELETE /v2/watch/:id     header X-Watch-Token -> 204
//   Errors as v1: { error, detail? } with 400 / 404 / 413 / 429 / 502.

// ---------- v2.34: trip conversation ----------

/** POST /api/v2/chat body. The client keeps the transcript (at most 12 turns, 600 characters each). */
export interface ChatRequest {
  journey: Journey; // the understood legs
  messages: { role: "user" | "assistant"; text: string }[];
  lang?: Lang;
  tripIndex?: number; // 0-based trip of a longer itinerary
  prefs?: Record<string, unknown>; // reserved
  /** v2.36/v2.39: the `offer` of the previous reply, sent back so a yes runs it. */
  offer?: ChatOffer;
}

/** An option card, built by code from find_options / check_variant results (never from model text). */
export interface ChatCard {
  title: string;
  legs: { mode: Mode; number: string; from: string; to: string; date: string; depart?: string; arrive?: string; name?: string }[];
  why: string;
  tradeoff: string;
  label: Label;
  note: string; // "Seats and fares not checked."
  /** The replace spec for "Check this instead": POST it as a new journey after swapping the legs. */
  variant: { legId: string; with: { mode: Mode; number: string; date: string; from: string; to: string }[] }[];
  evidence?: { onTimeRuns?: number; runs?: number; cancelledRuns?: number; runsChecked?: number; meanLateMinutes?: number };
  better?: ("cancellations" | "punctuality" | "arrival" | "changes")[];
  worse?: ("cancellations" | "punctuality" | "arrival" | "changes")[];
}

export interface ChatResponse {
  reply: string; // grounded model text, or code templates when not grounded ("rules")
  cards: ChatCard[];
  suggestions: string[]; // up to 3 next questions
  readBy: "text-model" | "rules";
  proposedJourney?: Journey; // after check_variant: the plan with the option swapped in
  /** v2.36/v2.39: what a yes means next turn: a card to check (replace list) or the closing question's action. */
  offer?: ChatOffer;
  /** v2.42: the model's allowance is used ("visitor": this visitor's daily share; "daily": everyone's); the reply
   * comes from the checker alone. */
  capReached?: "visitor" | "daily" | null;
}

/** v2.39: a card to check, or a closing question a yes answers. */
export type ChatOffer =
  | { legId: string; with: { mode: Mode; number: string; date: string; from: string; to: string }[] }[]
  | { kind: "question"; action: "options" | "cancel" | "switch"; legId?: string | null; args?: Record<string, unknown> };
