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

import { headlineAndMove } from "./journey";
import { sampleAnswer } from "./sample";
import recorded from "./recorded/assess_en.json";
import type { JourneyAssessment } from "./types";

describe("headline and best move never disagree", () => {
  const cases: [string, JourneyAssessment][] = [
    ["recorded 12230", recorded as unknown as JourneyAssessment],
    ["sample", sampleAnswer(Date.parse("2026-12-19T22:00:00+05:30"))],
  ];
  for (const [name, a] of cases) {
    it(`agrees at every minute around the leave time (${name})`, () => {
      const lh = a.leaveHome!;
      const from = Date.parse(lh.range.earliest) - 3 * 3600_000;
      const to = Date.parse(lh.range.latest) + 3600_000;
      for (let now = from; now <= to; now += 60_000) {
        const { headline, move } = headlineAndMove(a, now);
        if (move.kind === "wait-at-home") {
          expect(headline.state).toBe("wait");
          expect(headline.state === "wait" && headline.at).toBe(move.until);
          expect(Date.parse(move.until!)).toBeGreaterThan(now);
        }
        if (headline.state === "now" || headline.state === "late") expect(move.kind).not.toBe("wait-at-home");
      }
    });
  }
  it("turns a wait that has run out into leave as planned", () => {
    const a = recorded as unknown as JourneyAssessment;
    const { headline, move } = headlineAndMove(a, Date.parse(a.recommendedMove.until!) + 60_000);
    expect(move.kind).toBe("leave-as-planned");
    expect(headline.state).not.toBe("wait");
  });
  it("reproduces the reported case: leave-home range already open, best move still waiting", () => {
    const a = recorded as unknown as JourneyAssessment;
    const now = Date.parse(a.leaveHome!.range.earliest) + 5 * 60_000; // inside the range, before "until"
    const { headline, move } = headlineAndMove(a, now);
    expect(headline).toEqual({ state: "wait", at: a.recommendedMove.until });
    expect(move.kind).toBe("wait-at-home");
  });
});

import { place } from "../i18n/i18n";
describe("Hindi station names", () => {
  it("names a junction by its town in Hindi", () => {
    expect(place("Moradabad Junction", "hi")).toBe("मुरादाबाद जंक्शन");
    expect(place("Lucknow Charbagh", "hi")).toBe("लखनऊ चारबाग");
    expect(place("Nowhere Junction", "hi")).toBe("Nowhere Junction");
  });
});
