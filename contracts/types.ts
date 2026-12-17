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
  buckets: { start: string; landings: number; takeoffs: number   /** v1.3: usual movements per 15 minutes in this IST hour from earlier days of polling (at least 3 days with
   *  45+ minutes covered). null, with baselineNote, until then: never call a count "lower than usual" without it. */
  baseline: { hourIST: number; days: number; landingsPer15: number; takeoffsPer15: number } | null;
  baselineNote?: string;
}[];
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
