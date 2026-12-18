import { describe, expect, it } from "vitest";
import type { AirportFog, FogPoint, Pulse } from "../api/types";
import { bucketBaseline, lowestAhead, pulsePaused, safeUrl, timelineEnd, withData } from "./FogNowPage";

const pt = (time: string, visibilityM: number | null, band: FogPoint["band"] = "clear"): FogPoint => ({ time, visibilityM, band, freshness: "forecast" });
const NOW = Date.parse("2026-12-18T19:10:00+05:30");

describe("lowestAhead", () => {
  const tl = [pt("2026-12-18T19:00:00+05:30", 400, "fog"), pt("2026-12-18T20:30:00+05:30", 3000), pt("2026-12-19T05:30:00+05:30", 800, "mist"), pt("2026-12-19T06:30:00+05:30", 800, "mist")];
  it("ignores the hour already under way and picks the earliest lowest", () => {
    expect(lowestAhead(tl, NOW)?.time).toBe("2026-12-19T05:30:00+05:30");
  });
  it("returns null with nothing ahead", () => {
    expect(lowestAhead([tl[0]], NOW)).toBeNull();
  });
  it("skips hours without a value", () => {
    expect(lowestAhead([pt("2026-12-18T21:30:00+05:30", null)], NOW)).toBeNull();
  });
});

describe("timelineEnd", () => {
  it("is the end of the last hour", () => {
    expect(timelineEnd([pt("2026-12-19T01:30:00+05:30", 4000)])).toBe(Date.parse("2026-12-19T02:30:00+05:30"));
    expect(timelineEnd([])).toBeNull();
  });
});

describe("safeUrl", () => {
  it("allows only http and https", () => {
    expect(safeUrl("https://aviationweather.gov")).toBe("https://aviationweather.gov/");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(safeUrl("not a url")).toBeNull();
    expect(safeUrl(undefined)).toBeNull();
  });
});

describe("withData", () => {
  const f = (iata: string, v: number | null, tl: FogPoint[]) => ({ airport: { iata }, visibilityM: v, timeline: tl }) as unknown as AirportFog;
  it("drops airports with no reading and no forecast values", () => {
    const out = withData([f("DEL", 4000, []), f("LKO", null, []), f("JAI", null, [pt("2026-12-18T20:30:00+05:30", 3000)])]);
    expect(out.map((x) => x.airport.iata)).toEqual(["DEL", "JAI"]);
  });
});

describe("pulse", () => {
  const bucket = (start: string, landings: number, takeoffs = 0) => ({ start, landings, takeoffs, baseline: null });
  const base: Pulse = {
    airport: "DEL",
    windowMinutes: 120,
    buckets: [bucket("2026-12-18T18:45:00+05:30", 0), bucket("2026-12-18T19:00:00+05:30", 0)],
    baseline: null,
    holding: 0,
    freshness: "live",
    source: { id: "adsbfi", label: "x", url: "https://adsb.fi", freshness: "live" },
  };
  it("treats all-zero buckets as paused, not as zero traffic", () => {
    expect(pulsePaused(base)).toBe(true);
    expect(pulsePaused({ ...base, buckets: [] })).toBe(true);
    expect(pulsePaused({ ...base, buckets: [bucket("2026-12-18T19:00:00+05:30", 0, 2)] })).toBe(false);
  });
  it("uses a top-level baseline only for buckets in its hour", () => {
    const p = { ...base, baseline: { hourIST: 19, days: 3, landingsPer15: 9, takeoffsPer15: 8 } } as Pulse;
    expect(bucketBaseline(p, p.buckets[1])?.landingsPer15).toBe(9);
    expect(bucketBaseline(p, p.buckets[0])).toBeNull();
    expect(bucketBaseline(base, base.buckets[1])).toBeNull();
  });
});
