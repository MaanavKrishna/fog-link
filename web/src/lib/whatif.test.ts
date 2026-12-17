import { describe, expect, it } from "vitest";
import type { Connection } from "../api/types";
import { whatIf } from "./whatif";

const base: Connection = { fromLegId: "a", toLegId: "b", verdict: "safe", bufferMinutes: 240, neededMinutes: 150, arithmetic: [] };

describe("what-if delay", () => {
  it("returns the API verdict unchanged at zero delay", () => {
    expect(whatIf({ ...base, verdict: "tight" }, 0)).toEqual({ verdict: "tight", bufferMinutes: 240, spareMinutes: 90 });
  });

  it("uses the API thresholds when present", () => {
    const c = { ...base, delayThresholds: { tightAtMinutes: 46, riskyAtMinutes: 91, basis: "scheduledArrival" as const } };
    expect(whatIf(c, 45).verdict).toBe("safe");
    expect(whatIf(c, 46).verdict).toBe("tight");
    expect(whatIf(c, 91)).toEqual({ verdict: "risky", bufferMinutes: 149, spareMinutes: -1 });
  });

  it("falls back to the stated tight margin", () => {
    const margin = [{ id: "tight-margin", minutes: 45, text: "" }];
    expect(whatIf(base, 40, margin).verdict).toBe("safe"); // 50 spare
    expect(whatIf(base, 50, margin).verdict).toBe("tight"); // 40 spare
    expect(whatIf(base, 100, margin).verdict).toBe("risky"); // -10 spare
  });

  it("cannot judge a connection with an unknown buffer", () => {
    expect(whatIf({ ...base, bufferMinutes: null }, 30).verdict).toBe("unknown");
  });
});
