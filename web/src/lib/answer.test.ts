import { describe, expect, it } from "vitest";
import type { AirportFog, TripAssessment } from "../api/types";
import { composeAnswer, dur, fogAt, vis } from "./answer";

const DEL: AirportFog = {
  airport: { iata: "DEL", icao: "VIDP", name: "Indira Gandhi International", city: "Delhi", lat: 0, lon: 0, cat3: true, capabilityNote: "", capabilitySource: { id: "x", label: "x", url: "https://x", freshness: "history" } },
  observedAt: null,
  visibilityM: 2500,
  band: "clear",
  runwayVisualRange: [],
  rawObservation: null,
  rawForecast: null,
  timeline: [
    { time: "2026-12-19T03:30:00+05:30", visibilityM: 2200, band: "clear", freshness: "forecast" },
    { time: "2026-12-19T04:30:00+05:30", visibilityM: 2200, band: "clear", freshness: "forecast" },
    { time: "2026-12-19T05:30:00+05:30", visibilityM: 600, band: "mist", freshness: "forecast" },
    { time: "2026-12-19T06:30:00+05:30", visibilityM: 300, band: "fog", freshness: "forecast" },
    { time: "2026-12-19T07:30:00+05:30", visibilityM: 300, band: "fog", freshness: "forecast" },
  ],
  source: { id: "noaa-awc", label: "x", url: "https://x", freshness: "forecast" },
};

// Shape of a real /trip/assess answer for the example trip (train into New Delhi 04:30, flight out 07:30).
const A = {
  generatedAt: "2026-12-18T00:10:00+05:30",
  legs: [
    { id: "leg-1", mode: "train", number: "Example", from: "LKO", to: "NDLS", scheduledDep: "2026-12-18T20:00:00+05:30", scheduledArr: "2026-12-19T04:30:00+05:30" },
    { id: "leg-2", mode: "flight", number: "IX 1261", from: "DEL", to: "BLR", scheduledDep: "2026-12-19T07:30:00+05:30", scheduledArr: "2026-12-19T10:25:00+05:30" },
  ],
  statuses: [],
  exposures: [],
  fog: [DEL],
  connections: [
    { fromLegId: "leg-1", toLegId: "leg-2", verdict: "tight", bufferMinutes: 180, neededMinutes: 150, arithmetic: [], delayThresholds: { tightAtMinutes: 0, riskyAtMinutes: 31, basis: "scheduledArrival" } },
  ],
  headline: { verdict: "tight", text: "Tight: Example can run only 30 min late before IX 1261 is at risk." },
  actions: [],
  rights: [],
  alternatives: [],
  sources: [],
  assumptions: [{ id: "tight-margin", minutes: 45, text: "" }],
  trainAlternatives: [],
} as unknown as TripAssessment;

describe("the answer in words", () => {
  it("says it's tight, with the spare time and the delay that breaks it", () => {
    const x = composeAnswer(A, 0, "en");
    expect(x.verdict).toBe("tight");
    expect(x.title).toBe("It's tight.");
    expect(x.detail).toBe("30 minutes to spare at New Delhi. If the train is 31 minutes late, you miss the flight.");
    expect(x.detail).not.toMatch(/Example|IX 1261/);
  });

  it("flips to a likely miss as the train runs later, using the API's thresholds", () => {
    const x = composeAnswer(A, 60, "en");
    expect(x.verdict).toBe("risky");
    expect(x.title).toBe("You'll probably miss this flight.");
    expect(x.detail).toBe("Arriving at 05:30 leaves you 30 minutes short of the time you need to change at New Delhi.");
  });

  it("moves the scene to the later arrival time, where the fog is thicker", () => {
    expect(composeAnswer(A, 0, "en").focus.fog?.point.visibilityM).toBe(2200);
    expect(composeAnswer(A, 60, "en").focus.fog?.point.visibilityM).toBe(600);
    expect(composeAnswer(A, 120, "en").focus.fog?.point.visibilityM).toBe(300);
  });

  it("does not count a live delay twice when the slider moves", () => {
    // Live: the train is already expected 10 minutes late, so the API's buffer (from the expected arrival) is 170.
    const live = {
      ...A,
      statuses: [{ legId: "leg-1", freshness: "live", state: "delayed", delayMinutes: 10, expectedDep: null, expectedArr: "2026-12-19T04:40:00+05:30", source: null }],
      connections: [{ ...A.connections[0], bufferMinutes: 170 }],
    } as unknown as TripAssessment;
    // 20 minutes late against the schedule: 180 - 20 = 160 buffer, 10 spare, still Tight (risky from 31).
    const x = composeAnswer(live, 20, "en");
    expect(x.verdict).toBe("tight");
    expect(x.detail).toContain("10 minutes to spare");
  });

  it("speaks Hindi naturally", () => {
    const x = composeAnswer(A, 0, "hi");
    expect(x.title).toBe("समय कम है।");
    expect(x.detail).toContain("नई दिल्ली में बस 30 मिनट बचेंगे");
    expect(x.detail).toContain("फ़्लाइट छूट जाएगी");
  });

  it("describes the fog when there is no connection", () => {
    const one = { ...A, legs: [A.legs[1]], connections: [], headline: { verdict: "safe", text: "" } } as TripAssessment;
    const x = composeAnswer(one, 0, "en");
    expect(x.title).toBe("Fog when you leave.");
    expect(x.detail).toBe("Delhi at 07:30: about 300 m.");
    expect(x.focus.variant).toBe("airport");
  });
});

describe("numbers in words", () => {
  it("formats durations long and short", () => {
    expect(dur(30, "en")).toBe("30 minutes");
    expect(dur(60, "en")).toBe("1 hour");
    expect(dur(150, "en")).toBe("2 hours 30 minutes");
    expect(dur(150, "en", true)).toBe("2 h 30 min");
    expect(dur(60, "hi")).toBe("1 घंटा");
    expect(dur(150, "hi")).toBe("2 घंटे 30 मिनट");
  });

  it("rounds visibility the way people say it", () => {
    expect(vis(2200, "en")).toBe("2.2 km");
    expect(vis(5000, "en")).toBe("5 km");
    expect(vis(600, "en")).toBe("600 m");
    expect(vis(48, "en")).toBe("50 m");
    expect(vis(600, "hi")).toBe("600 मीटर");
  });

  it("finds the forecast hour that covers an instant, and nothing outside the forecast", () => {
    expect(fogAt([DEL], "NDLS", Date.parse("2026-12-19T06:00:00+05:30"))?.point.visibilityM).toBe(600);
    expect(fogAt([DEL], "DEL", Date.parse("2026-12-19T02:00:00+05:30"))).toBeNull();
    expect(fogAt([DEL], "BLR", Date.parse("2026-12-19T06:00:00+05:30"))).toBeNull();
  });
});
