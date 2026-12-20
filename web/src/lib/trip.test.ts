import { describe, expect, it } from "vitest";
import { exampleTrip } from "./trip";

describe("example trips", () => {
  it("starts examples tomorrow night after 20:00 IST", () => {
    const t = exampleTrip("two-trains", Date.parse("2026-12-17T21:00:00+05:30"));
    expect(t.legs[0].scheduledDep.startsWith("2026-12-18T22:00")).toBe(true);
  });
});
