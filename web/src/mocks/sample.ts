// Contract-conforming sample data, used only when the API and saved fixtures are unavailable.
// Every value here is labelled "sample" in the interface. Nothing here is a real observation.
import type {
  Action,
  AirportFog,
  Connection,
  FogBand,
  FogClimatology,
  FogExposure,
  FogPoint,
  Lang,
  Leg,
  LegStatus,
  PlanOption,
  Pulse,
  Rule,
  ScheduledFlight,
  SourceRef,
  TripAssessment,
  Verdict,
} from "../api/types";
import type { ExplainResult, TicketParseResult } from "../api/types";
import { HOUR_MS, MIN_MS, addDays, formatIST, istDate, istHour, istIso, toMs } from "../lib/time";
import { PLACE_NAMES, SAMPLE_AIRPORTS, airportFor } from "./places";

export const SAMPLE_SOURCE: SourceRef = {
  id: "sample",
  label: "Sample data for layout and offline use. Not real observations.",
  url: "",
  freshness: "sample",
};

// Shape of a typical North India winter night, used only to draw something plausible offline.
const SAMPLE_PCT550 = [12, 17, 23, 28, 33, 35, 38, 40, 41, 33, 23, 10, 4, 2, 1, 0, 0, 0, 1, 2, 2, 4, 7, 10];
const SAMPLE_PCT200 = [7, 9, 11, 13, 16, 18, 21, 20, 19, 13, 5, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 4];

export function bandFor(visibilityM: number | null): FogBand {
  if (visibilityM === null) return "clear";
  if (visibilityM < 200) return "dense";
  if (visibilityM < 550) return "fog";
  if (visibilityM < 1000) return "mist";
  return "clear";
}

function sampleVisibility(hour: number): number {
  const p = SAMPLE_PCT550[hour];
  if (p >= 38) return 150;
  if (p >= 28) return 350;
  if (p >= 12) return 800;
  return 3000;
}

export function sampleFog(iata: string, now: number): AirportFog {
  const airport = SAMPLE_AIRPORTS.find((a) => a.iata === iata) ?? SAMPLE_AIRPORTS[0];
  const start = Math.floor(now / HOUR_MS) * HOUR_MS - 2 * HOUR_MS;
  const timeline: FogPoint[] = [];
  for (let i = 0; i <= 32; i++) {
    const t = start + i * HOUR_MS;
    const v = sampleVisibility(istHour(t));
    timeline.push({
      time: new Date(t).toISOString(),
      visibilityM: v,
      band: bandFor(v),
      freshness: "sample",
    });
  }
  const cur = sampleVisibility(istHour(now));
  return {
    airport,
    observedAt: null,
    visibilityM: cur,
    band: bandFor(cur),
    runwayVisualRange: [],
    rawObservation: null,
    rawForecast: null,
    timeline,
    source: SAMPLE_SOURCE,
  };
}

export function sampleClimatology(icao: string): FogClimatology {
  return {
    icao,
    window: "10 Dec to 10 Feb",
    winters: ["sample"],
    reports: 0,
    days: { total: 0, anyBelow550: 0, anyBelow200: 0 },
    byHour: SAMPLE_PCT550.map((p, h) => ({
      hourIST: h,
      reports: 0,
      pctBelow1000: Math.min(100, p + 15),
      pctBelow550: p,
      pctBelow200: SAMPLE_PCT200[h],
    })),
    source: SAMPLE_SOURCE,
  };
}

function exposureFor(depIso: string, arrIso: string): FogExposure {
  const dh = istHour(depIso);
  const ah = istHour(arrIso);
  const d = SAMPLE_PCT550[dh];
  const a = SAMPLE_PCT550[ah];
  const score = Math.round(Math.min(100, d * 1.6 + a * 0.8));
  return {
    score,
    depHourPctBelow550: d,
    arrHourPctBelow550: a,
    forecastBandAtDep: bandFor(sampleVisibility(dh)),
    forecastBandAtArr: bandFor(sampleVisibility(ah)),
    reasons: [
      `Departure hour ${String(dh).padStart(2, "0")}:00: sample history has fog below 550 m in ${d}% of reports.`,
      `Arrival hour ${String(ah).padStart(2, "0")}:00: ${a}% of reports.`,
      `Score = ${d} x 1.6 + ${a} x 0.8 = ${score} (sample weights).`,
    ],
  };
}

const SAMPLE_FLIGHTS: Omit<ScheduledFlight, "origin" | "destination">[] = [
  { flightNo: "SA 101", airline: "SA", airlineName: "Sample Air", depIST: "06:05", arrIST: "08:55", days: [1, 2, 3, 4, 5, 6, 7], effectiveFrom: "2026-10-25", effectiveTo: "2027-03-27" },
  { flightNo: "SA 117", airline: "SA", airlineName: "Sample Air", depIST: "08:30", arrIST: "11:20", days: [1, 2, 3, 4, 5, 6, 7], effectiveFrom: "2026-10-25", effectiveTo: "2027-03-27" },
  { flightNo: "SB 230", airline: "SB", airlineName: "Sample Blue", depIST: "10:15", arrIST: "13:05", days: [1, 2, 3, 4, 5, 6, 7], effectiveFrom: "2026-10-25", effectiveTo: "2027-03-27" },
  { flightNo: "SB 244", airline: "SB", airlineName: "Sample Blue", depIST: "13:30", arrIST: "16:20", days: [1, 2, 3, 4, 5, 6, 7], effectiveFrom: "2026-10-25", effectiveTo: "2027-03-27" },
  { flightNo: "SA 159", airline: "SA", airlineName: "Sample Air", depIST: "16:40", arrIST: "19:30", days: [1, 2, 3, 4, 5, 6, 7], effectiveFrom: "2026-10-25", effectiveTo: "2027-03-27" },
  { flightNo: "SB 288", airline: "SB", airlineName: "Sample Blue", depIST: "21:50", arrIST: "00:40", days: [1, 2, 3, 4, 5, 6, 7], effectiveFrom: "2026-10-25", effectiveTo: "2027-03-27" },
];

export function samplePlan(from: string, to: string, date: string): PlanOption[] {
  const opts = SAMPLE_FLIGHTS.map((f) => {
    const flight: ScheduledFlight = { ...f, origin: from, destination: to };
    const dep = istIso(date, f.depIST);
    const arrDate = f.arrIST < f.depIST ? addDays(date, 1) : date;
    return {
      flight,
      date,
      exposure: exposureFor(dep, istIso(arrDate, f.arrIST)),
      airlineOnTimePct: f.airline === "SA" ? 64 : 71,
    };
  });
  const ranked = [...opts].sort((x, y) => x.exposure.score - y.exposure.score);
  return ranked.map((o, i) => ({
    ...o,
    rank: i + 1,
    tag: i === 0 ? "fog-safest" : o.exposure.score >= 60 ? "avoid" : o.flight.depIST === "06:05" ? "earliest" : undefined,
  }));
}

export function samplePulse(airport: string, now: number): Pulse {
  const start = Math.floor(now / (15 * MIN_MS)) * 15 * MIN_MS - 7 * 15 * MIN_MS;
  const foggy = SAMPLE_PCT550[istHour(now)] >= 28;
  return {
    airport,
    windowMinutes: 15,
    buckets: Array.from({ length: 8 }, (_, i) => ({
      start: new Date(start + i * 15 * MIN_MS).toISOString(),
      landings: foggy ? [3, 4, 2, 3, 2, 4, 3, 2][i] : [9, 11, 10, 12, 9, 10, 11, 8][i],
      takeoffs: foggy ? [2, 1, 2, 3, 1, 2, 2, 1][i] : [10, 9, 12, 10, 11, 9, 10, 12][i],
      baseline: null,
      baselineNote: "Sample data: no baseline.",
    })),
    holding: foggy ? 6 : 1,
    freshness: "sample",
    note: "Sample counts. Not from aircraft positions.",
    source: SAMPLE_SOURCE,
  };
}

// The rule wording below is copied from the documents recorded in the project's verified notes.
// The live rule table comes from /api/rules; this copy exists so the screen is not empty offline.
const IRCTC: SourceRef = {
  id: "irctc-refund-rules",
  label: "IRCTC, Refund Rules and TDR Filing",
  url: "https://contents.irctc.co.in/en/REFUND%20RULES%20wef%2012-Nov-15.pdf",
  asOf: "2026-01-19",
  freshness: "sample",
};
const DGCA: SourceRef = {
  id: "dgca-car-m-iv",
  label: "DGCA CAR Section 3 Series M Part IV, Rev. 4",
  url: "https://www.dgca.gov.in",
  asOf: "2023-01-25",
  freshness: "sample",
};

export const SAMPLE_RULES: Rule[] = [
  {
    id: "train-late-3h",
    mode: "train",
    situation: "Train more than 3 hours late from the station where your journey starts, and you do not travel",
    entitlement: "Full refund",
    action: "File an e-ticket claim (TDR) before the train actually leaves",
    deadline: { kind: "before", anchor: "actualDeparture", offsetMinutes: 0 },
    status: "unsettled",
    caveat: "A government press release of 24 Mar 2026 says the claim requirement for e-tickets has been removed. The IRCTC document has not been updated.",
    quote: "before the actual departure of the train",
    source: IRCTC,
  },
  {
    id: "train-cancelled",
    mode: "train",
    situation: "Train cancelled by the railways",
    entitlement: "Automatic full refund on e-tickets",
    action: "Nothing to file",
    deadline: { kind: "none" },
    status: "settled",
    quote: "full refund",
    source: IRCTC,
  },
  {
    id: "train-missed-connection",
    mode: "train",
    situation: "Missed a connecting train because the first one was late",
    entitlement: "Refund for the unused leg, decided by the zonal railway, not guaranteed",
    action: "File a claim within three hours of the first train's actual arrival",
    deadline: { kind: "within", anchor: "firstLegActualArrival", offsetMinutes: 180 },
    status: "unsettled",
    caveat: "Applies only to linked tickets. The claim requirement may have been removed (press release, 24 Mar 2026).",
    quote: "PNRs should be linked PNRs and TDR shall be filed within Three Hours of actual arrival of train by which passenger has traveled.",
    source: IRCTC,
  },
  {
    id: "flight-delay-6h",
    mode: "flight",
    situation: "Domestic flight delayed more than 6 hours",
    entitlement: "Alternate flight within 6 hours, or a full refund",
    action: "Ask the airline at the counter or on its app",
    deadline: { kind: "none" },
    status: "settled",
    quote: "alternate flight within a period of 6 hours or full refund of ticket",
    source: DGCA,
  },
  {
    id: "flight-weather-meals",
    mode: "flight",
    situation: "Flight delayed by fog",
    entitlement: "Meals and hotel are not legally owed when the delay is due to weather",
    action: "Ask anyway; some airlines offer them",
    deadline: { kind: "none" },
    status: "settled",
    quote: "meteorological conditions",
    source: DGCA,
  },
];

export const SAMPLE_SOURCES: SourceRef[] = [
  { id: "noaa-awc", label: "Weather observations: NOAA/NWS Aviation Weather Center", url: "https://aviationweather.gov", freshness: "live" },
  { id: "iem", label: "Iowa Environmental Mesonet of Iowa State University", url: "https://mesonet.agron.iastate.edu", freshness: "history" },
  { id: "dgca-schedule", label: "DGCA Approved Winter Schedule 2026 (Domestic)", url: "https://www.dgca.gov.in", freshness: "schedule" },
  { id: "railradar", label: "Train data: RailRadar (railradar.in), not affiliated with Indian Railways", url: "https://railradar.in", freshness: "live" },
  { id: "aerodatabox", label: "Flight data by AeroDataBox", url: "https://aerodatabox.com", freshness: "live" },
  { id: "adsbfi", label: "Aircraft positions: adsb.fi open data", url: "https://adsb.fi", freshness: "live" },
  IRCTC,
  DGCA,
  SAMPLE_SOURCE,
];

// ---------- trip assessment, sample engine ----------

function neededMinutes(a: Leg, b: Leg): number {
  if (a.mode === "train" && b.mode === "flight") return 150;
  if (a.mode === "flight" && b.mode === "flight") return 120;
  if (a.mode === "flight" && b.mode === "train") return 90;
  return 45;
}

export function sampleAssess(legs: Leg[], transferMinutes: number | undefined, now: number): TripAssessment {
  const sorted = [...legs].sort((x, y) => toMs(x.scheduledDep) - toMs(y.scheduledDep));
  const statuses: LegStatus[] = sorted.map((l) => ({
    legId: l.id,
    freshness: "sample",
    state: "unknown",
    delayMinutes: null,
    expectedDep: null,
    expectedArr: null,
    note: "Sample mode: no live status. Times are from your ticket.",
    source: SAMPLE_SOURCE,
  }));
  const exposures = sorted.map((l) => ({ legId: l.id, exposure: exposureFor(l.scheduledDep, l.scheduledArr) }));

  const airports = new Set<string>();
  for (const l of sorted) for (const c of [l.from, l.to]) {
    const ap = airportFor(c);
    if (ap) airports.add(ap);
  }
  const fog = [...airports].map((ap) => sampleFog(ap, now));

  const connections: Connection[] = [];
  for (let i = 0; i + 1 < sorted.length; i++) {
    const a = sorted[i];
    const b = sorted[i + 1];
    const need = transferMinutes ?? neededMinutes(a, b);
    const buffer = Math.round((toMs(b.scheduledDep) - toMs(a.scheduledArr)) / MIN_MS);
    const arrFog = exposures[i].exposure.arrHourPctBelow550 ?? 0;
    const margin = buffer - need;
    let verdict: Verdict = margin >= 90 ? "safe" : margin >= 0 ? "tight" : "risky";
    if (verdict === "safe" && arrFog >= 30) verdict = "tight";
    connections.push({
      fromLegId: a.id,
      toLegId: b.id,
      verdict,
      bufferMinutes: buffer,
      neededMinutes: need,
      arithmetic: [
        `${a.number} arrives ${formatIST(a.scheduledArr)} (scheduled; no live delay in sample mode).`,
        `${b.number} departs ${formatIST(b.scheduledDep)}.`,
        `Buffer ${buffer} min minus ${need} min needed to change = ${margin} min spare.`,
        arrFog >= 30 ? `Arrival hour has fog in ${arrFog}% of sample reports, so a safe margin is downgraded to tight.` : `Arrival hour fog history: ${arrFog}% of sample reports.`,
      ],
    });
  }
  const order: Verdict[] = ["risky", "tight", "unknown", "safe"];
  const worst = connections.length
    ? connections.map((c) => c.verdict).sort((x, y) => order.indexOf(x) - order.indexOf(y))[0]
    : exposures.some((e) => e.exposure.score >= 60) ? "tight" : "safe";

  const actions: Action[] = [];
  const first = sorted[0];
  if (first) {
    actions.push({
      id: "check-first",
      title: `Check ${first.number} running status`,
      detail: "Look at the live status two hours before departure; fog delays build overnight.",
      deadline: new Date(toMs(first.scheduledDep) - 2 * HOUR_MS).toISOString(),
      urgency: "soon",
    });
  }
  connections.forEach((c) => {
    const b = sorted.find((l) => l.id === c.toLegId)!;
    if (b.mode === "flight") {
      actions.push({
        id: `leave-${b.id}`,
        title: `Leave for the airport by ${formatIST(toMs(b.scheduledDep) - 150 * MIN_MS)}`,
        detail: "Check your airline's check-in cut-off. Allow for slow roads in fog. (Sample timing.)",
        deadline: new Date(toMs(b.scheduledDep) - 150 * MIN_MS).toISOString(),
        urgency: "later",
      });
    }
    if (c.verdict !== "safe") {
      actions.push({
        id: `backup-${b.id}`,
        title: `Note a later ${b.mode === "flight" ? "flight" : "train"} as a backup`,
        detail: "If the first leg runs late, you will want the next option ready.",
        deadline: null,
        urgency: "info",
      });
    }
  });

  const rights = SAMPLE_RULES.filter((r) => sorted.some((l) => l.mode === r.mode)).map((rule) => {
    let deadline: string | null = null;
    if (rule.deadline.kind !== "none") {
      const anchorLeg = rule.deadline.anchor === "firstLegActualArrival" ? sorted[0] : sorted.find((l) => l.mode === rule.mode);
      if (anchorLeg) {
        const base = rule.deadline.anchor.includes("Arrival") ? anchorLeg.scheduledArr : anchorLeg.scheduledDep;
        deadline = new Date(toMs(base) + rule.deadline.offsetMinutes * MIN_MS).toISOString();
      }
    }
    return { rule, applies: "if-it-happens" as const, deadline };
  });

  const text =
    worst === "safe"
      ? "Your connection has room to spare, even with some fog."
      : worst === "tight"
        ? "Your connection works on time, but fog could eat the spare minutes."
        : worst === "risky"
          ? "Your connection does not leave enough time to change. Plan a backup tonight."
          : "Not enough information to judge the connection yet.";

  return {
    generatedAt: new Date(now).toISOString(),
    legs: sorted,
    statuses,
    exposures,
    fog,
    connections,
    headline: { verdict: worst, text },
    actions,
    rights,
    alternatives: [],
    sources: [SAMPLE_SOURCE, IRCTC, DGCA],
    assumptions: [],
    trainAlternatives: [],
  };
}

export function sampleExplain(a: TripAssessment, lang: Lang): ExplainResult {
  const c = a.connections[0];
  if (lang === "hi") {
    const v = { safe: "सुरक्षित", tight: "कम समय वाला", risky: "जोखिम भरा", unknown: "अभी साफ़ नहीं" }[a.headline.verdict];
    return {
      generatedBy: "template",
      text: c
        ? `आपका कनेक्शन ${v} है। बीच में ${c.bufferMinutes ?? "?"} मिनट हैं और बदलने में करीब ${c.neededMinutes} मिनट लगेंगे। यह नमूना डेटा पर आधारित है।`
        : `आपकी यात्रा ${v} दिखती है। यह नमूना डेटा पर आधारित है।`,
    };
  }
  return {
    generatedBy: "template",
    text: c
      ? `Your connection is ${a.headline.verdict}. You have ${c.bufferMinutes ?? "?"} minutes between legs and need about ${c.neededMinutes} to change. Based on sample data.`
      : `Your trip looks ${a.headline.verdict}. Based on sample data.`,
  };
}

// ---------- ticket reading, sample ----------

const TIME_RE = /\b([01]?\d|2[0-3])[:.]([0-5]\d)\b/g;

export function sampleParseTicket(text: string, now: number): TicketParseResult {
  const notes: string[] = ["Read on this device with simple patterns (sample mode). Check every field."];
  const dateM = text.match(/\b(\d{1,2})[-/.](\d{1,2})[-/.](20\d{2})\b/);
  const date = dateM ? `${dateM[3]}-${dateM[2].padStart(2, "0")}-${dateM[1].padStart(2, "0")}` : istDate(now + 24 * HOUR_MS);
  if (!dateM) notes.push("No date found; assumed tomorrow.");
  const times = [...text.matchAll(TIME_RE)].map((m) => `${m[1].padStart(2, "0")}:${m[2]}`);
  const codes = [...text.matchAll(/\b(?:fr(?:o)?m|from)\s*:?\s*([A-Z]{2,5})\b[^A-Z]{0,12}?\bto\s*:?\s*([A-Z]{2,5})\b/gi)].map((m) => [m[1].toUpperCase(), m[2].toUpperCase()]);
  const arrow = text.match(/\b([A-Z]{3})\s*(?:-|to|→|>)\s*([A-Z]{3})\b/);
  const train = text.match(/\b(?:trn|train)\s*(?:no\.?)?\s*:?\s*(\d{5})\b/i) ?? text.match(/\b(\d{5})\b/);
  const flight = text.match(/\b(6E|AI|UK|SG|QP|IX|I5|G8)\s?-?(\d{2,4})\b/i);
  const legs: Leg[] = [];
  const mk = (mode: Leg["mode"], number: string, from: string, to: string, dep: string, arr: string): Leg => {
    const arrDate = arr < dep ? addDays(date, 1) : date;
    return {
      id: `leg-${legs.length + 1}-${number.replace(/\s/g, "")}`,
      mode,
      number,
      from,
      to,
      fromName: PLACE_NAMES[from],
      toName: PLACE_NAMES[to],
      scheduledDep: istIso(date, dep),
      scheduledArr: istIso(arrDate, arr),
    };
  };
  if (flight) {
    const [f, t] = arrow ? [arrow[1], arrow[2]] : codes[0] ?? ["DEL", "BLR"];
    legs.push(mk("flight", `${flight[1].toUpperCase()} ${flight[2]}`, f.toUpperCase(), t.toUpperCase(), times[0] ?? "08:00", times[1] ?? "10:30"));
  } else if (train) {
    const [f, t] = codes[0] ?? (arrow ? [arrow[1], arrow[2]] : ["LKO", "NDLS"]);
    legs.push(mk("train", train[1], f, t, times[0] ?? "22:00", times[1] ?? "07:00"));
  }
  if (times.length < 2 && legs.length) notes.push("Departure or arrival time not found; filled with a guess.");
  return { legs, confidence: legs.length && times.length >= 2 && dateM ? "high" : "low", notes };
}
