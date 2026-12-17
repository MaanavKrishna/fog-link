import { describe, expect, it } from "vitest";
import { exposureClass, monthsLabel } from "./OtherStages";

describe("plan labels", () => {
  it("names the months of the on-time figure", () => {
    expect(monthsLabel("2026-01/2026-02", "en")).toBe("Jan and Feb 2026");
    expect(monthsLabel("2025-12", "en")).toBe("Dec 2025");
    expect(monthsLabel("2025-12/2026-01", "en")).toBe("Dec 2025 and Jan 2026");
  });

  it("classes exposure for colour", () => {
    expect([0, 9, 10, 24, 25, 80].map(exposureClass)).toEqual(["low", "low", "medium", "medium", "high", "high"]);
  });
});
