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
  month: string; // "2026-01"
  onTimePct: number;
  note?: string;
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
}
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
  time: string;
  visibilityM: number | null;
  band: FogBand;
  freshness: Freshness; // "live" for observations, "forecast" for TAF
}

export interface AirportFog {
  airport: Airport;
  observedAt: string | null;
  visibilityM: number | null;
  band: FogBand;
  runwayVisualRange: { runway: string; metres: number; orMore: boolean }[];
  rawObservation: string | null;
  rawForecast: string | null;
  timeline: FogPoint[]; // hourly, now to +30 h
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

export interface TripAssessment {
  generatedAt: string;
  legs: Leg[];
  statuses: LegStatus[];
  exposures: { legId: string; exposure: FogExposure }[];
  fog: AirportFog[]; // airports touched by the trip (nearest airport for stations)
  connections: Connection[];
  headline: { verdict: Verdict; text: string };
  actions: Action[];
  rights: { rule: Rule; applies: "now" | "if-it-happens"; deadline: string | null }[];
  alternatives: PlanOption[];
  sources: SourceRef[];
}

export interface PlanOption {
  flight: ScheduledFlight;
  date: string;
  exposure: FogExposure;
  airlineOnTimePct: number | null;
  rank: number;
  tag?: "fog-safest" | "earliest" | "avoid";
}

export interface Pulse {
  airport: string;
  windowMinutes: number;
  buckets: { start: string; landings: number; takeoffs: number }[];
  holding: number; // aircraft currently circling
  freshness: Freshness;
  note?: string;
  source: SourceRef;
}

export interface ApiError {
  error: string;
  detail?: string;
}

// Endpoints (all JSON, prefix /api):
//   GET  /health                               -> { ok: true, store: string, liveSources: Record<string, boolean> }
//   GET  /airports                             -> Airport[]
//   GET  /fog?airports=DEL,LKO                 -> AirportFog[]
//   GET  /climatology/:icao                    -> FogClimatology
//   GET  /plan?from=DEL&to=BLR&date=YYYY-MM-DD -> PlanOption[]
//   POST /trip/assess   { legs: Leg[], transferMinutes?: number }   -> TripAssessment
//   POST /ticket/parse  { text: string }       -> { legs: Leg[], confidence: "high"|"low", notes: string[] }
//   POST /explain       { assessment: TripAssessment, lang: Lang }  -> { text: string, generatedBy: "model"|"template" }
//   GET  /pulse?airport=DEL                    -> Pulse
//   GET  /rules                                -> Rule[]
//   GET  /sources                              -> SourceRef[]
