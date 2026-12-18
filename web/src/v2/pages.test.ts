import { describe, expect, it } from "vitest";
import { worstForecast } from "./FogTonight";
import { verdictOf } from "./FogRecord";
import type { AirportFog } from "../api/types";
import type { FogTrackSummary } from "./types";

const fog = (points: [string, number | null, "live" | "forecast"][]): AirportFog =>
  ({
    timeline: points.map(([time, v, freshness]) => ({ time, visibilityM: v, band: v === null ? "clear" : v < 200 ? "dense" : v < 550 ? "fog" : v < 1000 ? "mist" : "clear", freshness })),
  }) as unknown as AirportFog;

describe("Fog tonight: worst forecast hour up to 10 am", () => {
  const now = Date.parse("2026-12-19T22:00:00+05:30");
  it("takes the lowest forecast visibility before 10 am tomorrow", () => {
    const f = fog([
      ["2026-12-19T22:30:00+05:30", 900, "forecast"],
      ["2026-12-20T05:30:00+05:30", 150, "forecast"],
      ["2026-12-20T11:30:00+05:30", 50, "forecast"],
    ]);
    expect(worstForecast(f, now)).toMatchObject({ at: "2026-12-20T05:30:00+05:30", m: 150, band: "dense" });
  });
  it("ignores live points and empty hours, and says nothing when the forecast does not reach", () => {
    expect(worstForecast(fog([["2026-12-19T22:00:00+05:30", 100, "live"], ["2026-12-20T03:30:00+05:30", null, "forecast"]]), now)).toBeNull();
  });
});

describe("Track record verdict", () => {
  const s = (skill: FogTrackSummary["skill"]) => ({ skill }) as FogTrackSummary;
  it("too few mornings when the API gives a sentence", () => expect(verdictOf(s("too few fog mornings"))).toBe("tooFew"));
  it("better only when the whole range is above zero", () => {
    expect(verdictOf(s({ vsClimatology: 0.53, vsClimatologyCi95: [0.25, 0.73], vsPersistence: 0, vsPersistenceCi95: [0, 0] }))).toBe("better");
    expect(verdictOf(s({ vsClimatology: 0.08, vsClimatologyCi95: [-0.1, 0.35], vsPersistence: 0, vsPersistenceCi95: [0, 0] }))).toBe("notShown");
  });
});

import { stationNote } from "./Search";
describe("station search note", () => {
  it("shows the note an old code comes with, and nothing otherwise", () => {
    expect(stationNote({ code: "PRYJ", name: "Prayagraj Junction", label: "schedule", note: "ALD is now PRYJ" } as never)).toBe("ALD is now PRYJ");
    expect(stationNote({ code: "LKO", name: "Lucknow Charbagh", label: "schedule" })).toBeUndefined();
  });
});
