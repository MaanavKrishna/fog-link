import { describe, expect, it } from "vitest";
import { absorbMinutes, countView, legHistory, risksOf, topLevel } from "./risk";
import type { Handover, JourneyAssessment, LegEstimate } from "./types";

describe("risk reading", () => {
  it("keeps the API's order and drops malformed risks and impossible counts", () => {
    const a = {
      risks: [
        { kind: "cancellation", level: "medium", text: "Cancelled on 3 of 14 runs", count: { n: 3, of: 14, unit: "runs" } },
        { kind: "fog", level: "bogus", text: "x" },
        { kind: "long-delay", level: "high", text: "Often late", count: { n: 15, of: 14 } },
      ],
    } as unknown as JourneyAssessment;
    const r = risksOf(a);
    expect(r.map((x) => x.kind)).toEqual(["cancellation", "long-delay"]);
    expect(r[0].count).toEqual({ n: 3, of: 14, unit: "runs" });
    expect(r[1].count).toBeNull();
    expect(topLevel(r)).toBe("high");
    expect(risksOf({} as JourneyAssessment)).toEqual([]);
  });
  it("draws N in 10 as dots and anything else as words, never a percent", () => {
    expect(countView({ n: 3, of: 10 })).toEqual({ kind: "dots", n: 3 });
    expect(countView({ n: 3, of: 14 })).toEqual({ kind: "words", n: 3, of: 14 });
  });
  it("reads a train's recorded runs and what a change absorbs", () => {
    const est = { history: { runs: 72, onTimeRuns: 43, averageLateMinutes: 30, worstLateMinutes: 204 } } as unknown as LegEstimate;
    expect(legHistory(est)).toMatchObject({ runs: 72, onTimeRuns: 43, worstLateMinutes: 204, label: "history" });
    expect(legHistory({} as LegEstimate)).toBeNull();
    expect(absorbMinutes({ absorbMinutes: 65 } as unknown as Handover)).toBe(65);
    expect(absorbMinutes({} as Handover)).toBeNull();
  });
});
