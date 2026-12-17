import { describe, expect, it } from "vitest";
import {
  HOUR_MS,
  MIN_MS,
  countdown,
  createTimeScale,
  crossedThreshold,
  formatCountdown,
  formatIST,
  hourTicks,
  istHour,
  tickStepHours,
  timelineWidth,
  tripWindow,
} from "./time";

const T0 = Date.parse("2026-12-18T00:00:00+05:30");

describe("time to pixel", () => {
  const s = createTimeScale(T0, T0 + 10 * HOUR_MS, 500);

  it("maps the ends of the window to 0 and the width", () => {
    expect(s.x(T0)).toBe(0);
    expect(s.x(T0 + 10 * HOUR_MS)).toBe(500);
  });

  it("is linear: one hour is a tenth of the width", () => {
    expect(s.x(T0 + HOUR_MS)).toBeCloseTo(50);
    expect(s.w(HOUR_MS)).toBeCloseTo(50);
  });

  it("accepts ISO strings with the IST offset", () => {
    expect(s.x("2026-12-18T05:30:00+05:30")).toBeCloseTo(275);
    expect(s.x("2026-12-18T00:00:00Z")).toBeCloseTo(275); // 00:00Z is 05:30 IST
  });

  it("does not clamp, so callers can tell off-screen instants", () => {
    expect(s.x(T0 - HOUR_MS)).toBeCloseTo(-50);
  });

  it("inverts back to the instant", () => {
    expect(s.t(s.x(T0 + 3.25 * HOUR_MS))).toBeCloseTo(T0 + 3.25 * HOUR_MS);
  });

  it("rejects an empty window or zero width", () => {
    expect(() => createTimeScale(T0, T0, 100)).toThrow();
    expect(() => createTimeScale(T0, T0 + HOUR_MS, 0)).toThrow();
  });
});

describe("ticks and widths", () => {
  it("puts ticks on IST hour boundaries", () => {
    const ticks = hourTicks(T0 + 20 * MIN_MS, T0 + 4 * HOUR_MS, 2);
    expect(ticks.map(formatIST)).toEqual(["02:00", "04:00"]);
  });

  it("formats in IST regardless of offset given", () => {
    expect(formatIST("2026-12-18T01:40:00Z")).toBe("07:10");
    expect(istHour("2026-12-17T20:00:00Z")).toBe(1);
  });

  it("keeps at least the minimum pixels per hour on a phone", () => {
    expect(timelineWidth(358, T0, T0 + 20 * HOUR_MS, 30)).toBe(600);
    expect(timelineWidth(1200, T0, T0 + 20 * HOUR_MS, 30)).toBe(1200);
  });

  it("chooses a tick step that keeps labels apart", () => {
    expect(tickStepHours(60)).toBe(1);
    expect(tickStepHours(30)).toBe(2);
    expect(tickStepHours(12)).toBe(4);
  });

  it("windows a trip with padding and pulls in a near 'now'", () => {
    const span = { start: T0 + 5 * HOUR_MS, end: T0 + 12 * HOUR_MS };
    const w = tripWindow([span], T0, 1, 4);
    expect(w.start).toBe(T0 - HOUR_MS / 2);
    expect(w.end).toBe(T0 + 13 * HOUR_MS);
  });

  it("stretches a short trip to the minimum length around its centre", () => {
    const span = { start: T0 + 10 * HOUR_MS, end: T0 + 11 * HOUR_MS };
    const w = tripWindow([span], T0 - 48 * HOUR_MS, 0, 10);
    expect(w.end - w.start).toBe(10 * HOUR_MS);
    expect((w.start + w.end) / 2).toBe(T0 + 10.5 * HOUR_MS);
  });
});

describe("countdown", () => {
  it("splits the remaining time", () => {
    const c = countdown(T0 + 2 * HOUR_MS + 5 * MIN_MS + 9000, T0);
    expect(c).toMatchObject({ past: false, days: 0, hours: 2, minutes: 5, seconds: 9, urgency: "later" });
    expect(formatCountdown(c)).toBe("2h 05m");
  });

  it("grades urgency", () => {
    expect(countdown(T0 + 90 * MIN_MS, T0).urgency).toBe("soon");
    expect(countdown(T0 + 14 * MIN_MS, T0).urgency).toBe("critical");
    expect(countdown(T0, T0).urgency).toBe("over");
    expect(countdown(T0 - MIN_MS, T0).past).toBe(true);
  });

  it("formats days, minutes and seconds", () => {
    expect(formatCountdown(countdown(T0 + 28 * HOUR_MS, T0))).toBe("1d 04h");
    expect(formatCountdown(countdown(T0 + 12 * MIN_MS + 9000, T0))).toBe("12m 09s");
    expect(formatCountdown(countdown(T0 + 4000, T0))).toBe("4s");
    expect(formatCountdown(countdown(T0 + 65 * MIN_MS, T0), { d: "दि", h: "घं", m: "मि", s: "से" })).toBe("1घं 05मि");
  });

  it("announces only when a mark is crossed", () => {
    expect(crossedThreshold(31 * MIN_MS, 29 * MIN_MS)).toBe(30);
    expect(crossedThreshold(29 * MIN_MS, 28 * MIN_MS)).toBeNull();
    expect(crossedThreshold(1000, 0)).toBe(0);
    expect(crossedThreshold(10 * MIN_MS, 20 * MIN_MS)).toBeNull();
  });

  it("reports the nearest mark when a long gap skips several", () => {
    expect(crossedThreshold(70 * MIN_MS, 10 * MIN_MS)).toBe(15);
  });
});
