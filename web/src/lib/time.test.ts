import { describe, expect, it } from "vitest";
import { addDays, formatIST, istDate, istHour, istIso } from "./time";

describe("India Standard Time", () => {
  it("formats any instant in IST", () => {
    expect(formatIST("2026-12-18T01:40:00Z")).toBe("07:10");
    expect(istHour("2026-12-17T20:00:00Z")).toBe(1);
    expect(istDate("2026-12-17T20:00:00Z")).toBe("2026-12-18");
  });
  it("builds +05:30 times and moves across month ends", () => {
    expect(istIso("2026-12-18", "07:10")).toBe("2026-12-18T07:10:00+05:30");
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
  });
});
