// Sample trip for layout, offline use and the "see a sample" button, in the shared contract's shapes. Every value
// is labelled "sample" on screen, the numbers are invented, and the train and flight numbers are made up (S-101,
// S-202) so they cannot be mistaken for real services.
import type {
  JourneyAssessment,
  JourneyLeg,
  ParseResult,
  ReceiverView,
  SourceRef,
  StationBoard,
  TimeRange,
  TrackRecord,
} from "./types";

const DAY = 24 * 3600_000;
const IST = 5.5 * 3600_000;
export const SAMPLE_SRC: SourceRef = { id: "sample", label: "Sample data to show how it works. Not real.", url: "", freshness: "sample" };

/** Tomorrow's date in IST as YYYY-MM-DD. */
function tomorrow(now: number): string {
  return new Date(now + IST + DAY).toISOString().slice(0, 10);
}
const at = (date: string, hm: string) => `${date}T${hm}:00+05:30`;
const range = (date: string, e: string, l: string, x: string): TimeRange => ({ earliest: at(date, e), likely: at(date, l), latest: at(date, x), label: "sample" });

export function sampleLegs(now: number): JourneyLeg[] {
  const d = tomorrow(now);
  return [
    { kind: "train", id: "s1", number: "S-101", from: "LKO", to: "NDLS", fromName: "Lucknow", toName: "New Delhi", date: d, scheduledDep: at(d, "04:25"), scheduledArr: at(d, "10:45") },
    { kind: "ground", id: "s2", minutes: 60, note: "Delhi airport" },
    { kind: "flight", id: "s3", number: "S-202", from: "DEL", to: "BLR", date: d, scheduledDep: at(d, "15:10"), scheduledArr: at(d, "17:55") },
  ];
}

export function sampleParse(now: number): ParseResult {
  return {
    legs: sampleLegs(now),
    fields: [],
    missing: [],
    discarded: [
      { kind: "name", count: 2 },
      { kind: "pnr", count: 1 },
    ],
    notes: [],
    input: "text",
    sources: [SAMPLE_SRC],
  };
}

/** A read that only half worked, for the "here is what I got" state. */
export function samplePartial(now: number): ParseResult {
  const d = tomorrow(now);
  return {
    legs: [{ kind: "train", id: "s1", number: "S-101", from: "LKO", to: "", fromName: "Lucknow", date: d, scheduledDep: at(d, "04:25") }],
    fields: [{ legId: "s1", field: "number", value: "S-101", confidence: "medium" }],
    missing: [{ legId: "s1", fields: ["to"] }],
    discarded: [
      { kind: "name", count: 1 },
      { kind: "pnr", count: 1 },
    ],
    notes: [],
    input: "voice",
    recognisedText: "S-101 Lucknow se kal subah 4 baj kar 25 minute, [removed] coach C3",
    sources: [SAMPLE_SRC],
  };
}

export function sampleAnswer(now: number, homeMinutes = 35): JourneyAssessment {
  const d = tomorrow(now);
  const legs = sampleLegs(now);
  const t = new Date(now).toISOString();
  return {
    generatedAt: t,
    journey: { legs, homeToFirstMinutes: homeMinutes, lang: "en" },
    // Printed departure 04:25; the sample train is expected 04:55 at the earliest. Leave by 04:55 - 10 min on the
    // platform - the minutes from home.
    leaveHome: { range: range(d, "03:55", "04:05", "04:10"), homeToFirstMinutes: homeMinutes, platformMarginMinutes: 10, firstLegId: "s1", text: "" },
    legs: [
      {
        legId: "s1",
        kind: "train",
        state: "delayed",
        depart: range(d, "04:55", "05:20", "05:50"),
        arrive: range(d, "11:20", "12:05", "13:40"),
        inputs: [],
        scheduledDep: at(d, "04:25"),
        scheduledArr: at(d, "10:45"),
        name: "Sample overnight train",
        source: SAMPLE_SRC,
      },
      { legId: "s2", kind: "ground", state: "unknown", depart: range(d, "11:35", "12:20", "13:55"), arrive: range(d, "12:35", "13:20", "14:55"), inputs: [], source: null },
      {
        legId: "s3",
        kind: "flight",
        state: "not-started",
        depart: range(d, "15:10", "15:25", "16:30"),
        arrive: range(d, "17:55", "18:10", "19:15"),
        inputs: [],
        scheduledDep: at(d, "15:10"),
        scheduledArr: at(d, "17:55"),
        source: SAMPLE_SRC,
      },
    ],
    handovers: [{ fromLegId: "s1", toLegId: "s3", verdict: "tight", bufferMinutes: { min: -45, likely: 50, max: 105 }, neededMinutes: 60, reasonCode: "handover-tight", text: "" }],
    weakestLink: { handover: { fromLegId: "s1", toLegId: "s3" }, reasonCode: "handover-tight", text: "" },
    routeFog: [
      stop("LKO", "Lucknow", d, "04:30", { iata: "LKO", icao: "VILK", name: "Lucknow" }, 13, 300, null, 33),
      { ...stop("CNB", "Kanpur Central", d, "05:50", { iata: "KNU", icao: "VIKA", name: "Kanpur" }, 11, null, 150, 42), fogProbability: odds(d, "05:30", 0.6, "model") },
      { ...stop("ETW", "Etawah", d, "07:25", { iata: "AGR", icao: "VIAG", name: "Agra" }, 118, null, null, 38, ["airport-far"]), fogProbability: odds(d, "07:30", 0.38, "climatology") },
      stop("ALJN", "Aligarh", d, "09:10", { iata: "DEL", icao: "VIDP", name: "Delhi" }, 125, null, 400, 30, ["airport-far"]),
      stop("NDLS", "New Delhi", d, "12:05", { iata: "DEL", icao: "VIDP", name: "Delhi" }, 14, null, 800, 22),
    ],
    temperature: { celsius: 7, observedAt: t, airportIata: "LKO", label: "sample", source: SAMPLE_SRC },
    recommendedMove: { kind: "wait-at-home", rank: 1, reasonCode: "running-late", text: "", legId: "s1", until: at(d, "04:10") },
    otherMoves: [
      { kind: "tell-receiver", rank: 2, reasonCode: "receiver-should-wait", text: "" },
      {
        kind: "take-alternative-train",
        rank: 3,
        reasonCode: "better-train-available",
        text: "",
        legId: "s1",
        alternative: {
          number: "S-303",
          from: "LKO",
          to: "NDLS",
          depart: range(d, "02:50", "02:55", "03:10"),
          arrive: range(d, "09:40", "10:15", "11:50"),
          liveDelayMinutes: null,
          spareMinutes: 115,
          replacesLegId: "s1",
          label: "sample",
          source: SAMPLE_SRC,
        },
      },
      { kind: "cancel-and-refund", rank: 4, reasonCode: "refund-open-until-departure", text: "", legId: "s1", deadline: at(d, "04:25"), ruleId: "train-late-3h" },
    ],
    waitAvoided: { minutes: 30, text: "", label: "sample" },
    receiver: { arrival: range(d, "17:55", "18:10", "19:15"), place: "BLR", shareCode: null },
    spoken: { en: "", hi: "", audioKey: "" },
    constants: [],
    sources: [SAMPLE_SRC],
  };
}

function odds(d: string, hm: string, p: number, method: "model" | "climatology"): NonNullable<JourneyAssessment["routeFog"][number]["fogProbability"]> {
  return { hour: at(d, hm), probability: p, method, label: "sample", issuedAt: null, modelVersion: null, reason: "", text: "", source: SAMPLE_SRC };
}

function stop(
  code: string,
  name: string,
  d: string,
  hm: string,
  ap: { iata: string; icao: string; name: string },
  km: number,
  live: number | null,
  forecast: number | null,
  hist: number,
  caveats: ("airport-far" | "airport-reports-rarely")[] = [],
): JourneyAssessment["routeFog"][number] {
  const band = (v: number | null) => (v === null ? "clear" : v < 200 ? "dense" : v < 550 ? "fog" : v < 1000 ? "mist" : "clear");
  const t = at(d, hm);
  return {
    code,
    name,
    legId: "s1",
    passAt: { earliest: t, likely: t, latest: t, label: "sample" },
    airport: ap,
    distanceKm: km,
    reportsEvery: "30min",
    live: live !== null ? { visibilityM: live, band: band(live), observedAt: t } : null,
    forecast: forecast !== null ? { visibilityM: forecast, band: band(forecast), hour: t } : null,
    historicalPctBelow550: hist,
    method: live !== null ? "live" : forecast !== null ? "forecast" : "climatology",
    caveats,
    sources: [SAMPLE_SRC],
  };
}

export function sampleReceiver(now: number): ReceiverView {
  const d = tomorrow(now);
  return {
    code: "sample",
    place: "BLR",
    placeName: "Bengaluru airport",
    arrival: range(d, "17:55", "18:10", "19:15"),
    leaveAt: range(d, "17:00", "17:15", "18:20"),
    state: "not-started",
    updatedAt: new Date(now).toISOString(),
    lang: "en",
    text: "",
    sources: [SAMPLE_SRC],
  };
}

export function sampleBoard(now: number): StationBoard {
  const iso = (m: number) => new Date(now + m * 60_000).toISOString();
  const row = (number: string, name: string, m: number, delay: number): StationBoard["trains"][number] => ({
    number,
    name,
    scheduledArr: iso(m),
    scheduledDep: iso(m + 10),
    expectedArr: iso(m + delay),
    expectedDep: iso(m + delay + 10),
    delayMinutes: delay,
    state: delay >= 15 ? "delayed" : "on-time",
  });
  return {
    station: { code: "NDLS", name: "New Delhi", nameHi: "नई दिल्ली" },
    windowHours: 4,
    trains: [row("S-411", "Sample express", 40, 245), row("S-412", "Sample mail", 70, 130), row("S-413", "Sample superfast", 95, 55), row("S-414", "Sample passenger", 150, 0)],
    lateCount: 3,
    worstDelayMinutes: 245,
    fetchedAt: new Date(now).toISOString(),
    label: "sample",
    source: SAMPLE_SRC,
  };
}

export function sampleRecord(now: number): TrackRecord {
  return { since: new Date(now).toISOString(), total: 0, settled: 0, within: 0, misses: 0, medianErrorMinutes: null, recent: [], recentMisses: [], note: "" };
}
