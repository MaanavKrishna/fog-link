import { describe, expect, it } from "vitest";
import { appointmentTime } from "./journey";
import type { JourneyLeg } from "./types";

const train = (dep: string, arr?: string): JourneyLeg => ({ kind: "train", id: "t", number: "12230", from: "LKO", to: "NDLS", date: dep.slice(0, 10), scheduledDep: dep, scheduledArr: arr });

describe("appointmentTime", () => {
  it("puts the time on the arrival day of an overnight train", () => {
    expect(appointmentTime([train("2026-12-20T22:30:00+05:30", "2026-12-21T07:00:00+05:30")], "10:00")).toBe("2026-12-21T10:00:00+05:30");
  });
  it("moves a time earlier than the arrival to the next day", () => {
    expect(appointmentTime([train("2026-12-20T05:00:00+05:30", "2026-12-20T11:00:00+05:30")], "09:00")).toBe("2026-12-21T09:00:00+05:30");
  });
  it("keeps a later time on the same day", () => {
    expect(appointmentTime([train("2026-12-20T05:00:00+05:30", "2026-12-20T11:00:00+05:30")], "14:00")).toBe("2026-12-20T14:00:00+05:30");
  });
  it("uses the departure when the arrival is not known", () => {
    expect(appointmentTime([train("2026-12-20T05:00:00+05:30")], "14:00")).toBe("2026-12-20T14:00:00+05:30");
  });
});
