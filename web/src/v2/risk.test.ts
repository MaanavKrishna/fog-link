import { describe, expect, it } from "vitest";
import { countUnit, dotsFor, risksOf, splitRisks, topLevel } from "./risk";
import type { JourneyAssessment, Risk } from "./types";

// The live API's ranked risks for trip 1 of the pasted nine-day itinerary (contract v2.20).
const LIVE: Risk[] = [
  { kind: "cancellation", level: "high", text: "Hoshiarpur Express (Agra Cantt Jn to Chandigarh): cancelled on 3 of its last 14 recorded runs.", label: "history", legId: "l3", count: { n: 3, of: 14 } },
  { kind: "tight-change", level: "medium", text: "The change from 6E 6815 (Chennai to Bengaluru) to 6E 941 (Bengaluru to Agra) is tight.", label: "estimate", handover: { fromLegId: "l1", toLegId: "l2" } },
  { kind: "long-delay", level: "medium", text: "late on 47 of 90 recorded runs at your station", label: "history", legId: "l3", count: { n: 47, of: 90 } },
  { kind: "fog", level: "low", text: "Fog below 550 m on about 1 mornings in 10 at Panipat Jn", label: "history", legId: "l3", count: { n: 1, of: 10 } },
  { kind: "flight-fog", level: "low", text: "Fog below 550 m on about 0 mornings in 10 at Chennai", label: "history", legId: "l1", count: { n: 0, of: 10 } },
];

describe("risks", () => {
  it("keeps the API's order, shows the serious ones and folds the low ones", () => {
    const r = risksOf({ risks: LIVE } as JourneyAssessment);
    const { shown, folded } = splitRisks(r);
    expect(shown.map((x) => x.kind)).toEqual(["cancellation", "tight-change", "long-delay"]);
    expect(folded.map((x) => x.kind)).toEqual(["fog", "flight-fog"]);
    expect(topLevel(r)).toBe("high");
  });
  it("an all-low trip still shows its risks", () => {
    const low = LIVE.slice(3);
    expect(splitRisks(low).shown).toHaveLength(2);
  });
  it("draws dots only for N in 10, and says mornings for fog and runs otherwise", () => {
    expect(dotsFor(LIVE[3])).toBe(1);
    expect(dotsFor(LIVE[4])).toBe(0);
    expect(dotsFor(LIVE[0])).toBeNull();
    expect(countUnit(LIVE[3])).toBe("mornings");
    expect(countUnit(LIVE[0])).toBe("runs");
  });
  it("no risk list from an older API means nothing to show", () => {
    expect(risksOf({} as JourneyAssessment)).toEqual([]);
  });
});
