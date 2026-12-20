import { describe, expect, it } from "vitest";
import { announceLines, anythingSerious, caveatOf, changeLevel, legFact, legLevel } from "./model";
import type { Handover, JourneyLeg, LegEstimate, Risk } from "../v2/types";

const RISKS: Risk[] = [
  { kind: "cancellation", level: "high", text: "11905: cancelled on 3 of its last 14 recorded runs.", label: "history", legId: "l3", count: { n: 3, of: 14 } },
  { kind: "tight-change", level: "medium", text: "The change is tight.", label: "estimate", handover: { fromLegId: "l1", toLegId: "l2" } },
  { kind: "long-delay", level: "medium", text: "late on 47 of 90", label: "history", legId: "l3", count: { n: 47, of: 90 } },
  { kind: "flight-fog", level: "low", text: "6E 6815: fog is unusual. This is not flight status. Check with your airline.", label: "history", legId: "l1", count: { n: 0, of: 10 } },
];
const train: JourneyLeg = { id: "l3", kind: "train", number: "11905", from: "AGC", to: "CDG", date: "2027-01-09" };
const flight: JourneyLeg = { id: "l1", kind: "flight", number: "6E 6815", from: "MAA", to: "BLR", date: "2027-01-09" };
const est = (state: LegEstimate["state"], extra: Partial<LegEstimate> = {}) => ({ legId: "l3", kind: "train", state, depart: null, arrive: null, inputs: [], source: null, ...extra }) as LegEstimate;

describe("board model", () => {
  it("a leg takes its most serious own risk; a change takes its verdict", () => {
    expect(legLevel(RISKS, "l3")).toBe("high");
    expect(legLevel(RISKS, "l1")).toBe("low");
    expect(legLevel(RISKS, "l9")).toBeNull();
    expect(changeLevel({ verdict: "tight" } as Handover)).toBe("medium");
    expect(changeLevel({ verdict: "unknown" } as Handover)).toBeNull();
  });
  it("the fact under a row is the counted risk, else the live state, else where the times come from", () => {
    expect(legFact(RISKS, train, est("not-started"))).toEqual({ k: "cancelled", n: 3, of: 14 });
    expect(legFact(RISKS, flight, undefined)).toEqual({ k: "schedule" });
    expect(legFact(RISKS, train, est("cancelled"))).toEqual({ k: "stateCancelled" });
    const live = est("delayed", { inputs: [{ kind: "live-delay", minutes: 25, reasonCode: "running-late", text: "", label: "live", source: null }] });
    expect(legFact([], train, live)).toEqual({ k: "lateNow", min: 25 });
  });
  it("the announcement is at most three lines, sentences kept whole", () => {
    const l = announceLines("Check it runs. It is the only train. If cancelled, change on the way. Full refund.");
    expect(l).toEqual(["Check it runs.", "It is the only train.", "If cancelled, change on the way. Full refund."]);
    expect(announceLines("जाँच लें। यह अकेली ट्रेन है।")).toHaveLength(2);
  });
  it("the flight caveat is found once; an all-low list is calm", () => {
    expect(caveatOf(RISKS)).toBe("This is not flight status. Check with your airline.");
    expect(anythingSerious(RISKS)).toBe(true);
    expect(anythingSerious(RISKS.slice(3))).toBe(false);
  });
});
