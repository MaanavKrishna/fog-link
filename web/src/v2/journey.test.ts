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

import { headlineAndMove, isPoint } from "./journey";
import { sampleAnswer } from "./sample";
import recorded from "./recorded/assess_en.json";
import type { JourneyAssessment } from "./types";

describe("headline and best move never disagree", () => {
  const base = recorded as unknown as JourneyAssessment;
  const withMove = (m: Partial<JourneyAssessment["recommendedMove"]>): JourneyAssessment => ({
    ...base,
    recommendedMove: { ...base.recommendedMove, until: undefined, deadline: undefined, ...m } as JourneyAssessment["recommendedMove"],
  });
  it("wait at home: the headline is the move's until time", () => {
    const a = withMove({ kind: "wait-at-home", until: "2026-12-19T01:12:00+05:30", deadline: "2026-12-19T01:20:00+05:30" });
    expect(headlineAndMove(a).headline).toEqual({ state: "wait", at: "2026-12-19T01:12:00+05:30", by: "2026-12-19T01:20:00+05:30" });
  });
  it("leave by: the headline says leave now, by the move's deadline", () => {
    const a = withMove({ kind: "leave-by", deadline: "2026-12-19T01:20:00+05:30" });
    expect(headlineAndMove(a).headline).toEqual({ state: "by", at: "2026-12-19T01:20:00+05:30" });
  });
  it("leave as planned: a calm leave time, never not yet", () => {
    const { headline } = headlineAndMove(withMove({ kind: "leave-as-planned" }));
    expect(headline.state).toBe("planned");
  });
  it("a range with equal ends is one time", () => {
    expect(isPoint({ earliest: "2026-12-19T00:25:00+05:30", latest: "2026-12-19T00:25:00+05:30" })).toBe(true);
    expect(isPoint({ earliest: "2026-12-19T00:25:00+05:30", latest: "2026-12-19T01:12:00+05:30" })).toBe(false);
  });
  it("leave now: the headline says leave now", () => {
    expect(headlineAndMove(withMove({ kind: "leave-now" })).headline).toEqual({ state: "now" });
  });
  it("never says leave now while the move says wait (the reported case)", () => {
    for (const a of [base, sampleAnswer(Date.parse("2026-12-19T22:00:00+05:30"))]) {
      const { headline, move } = headlineAndMove(a);
      if (move.kind === "wait-at-home") expect(headline).toMatchObject({ state: "wait", at: move.until });
      if (headline.state === "now") expect(move.kind).toBe("leave-now");
    }
  });
  it("takes the time from the move, not from the clock", () => {
    const a = withMove({ kind: "wait-at-home", until: "2026-12-19T01:12:00+05:30" });
    expect(headlineAndMove(a)).toEqual(headlineAndMove(structuredClone(a)));
  });
});

import { place } from "../i18n/i18n";
describe("Hindi station names", () => {
  it("names a junction by its town in Hindi", () => {
    expect(place("Moradabad Junction", "hi")).toBe("मुरादाबाद जंक्शन");
    expect(place("Lucknow Charbagh", "hi")).toBe("लखनऊ चारबाग");
    expect(place("Nowhere Junction", "hi")).toBe("Nowhere Junction");
    expect(place("Bareilly (NR)", "hi")).toBe("बरेली (NR)");
    expect(place("Shahjahanpur Jn", "hi")).toBe("शाहजहाँपुर जं.");
  });
});

import { readFileSync } from "node:fs";
import { v2Strings } from "../i18n/pages/v2";
describe("every reason code in the contract has wording", () => {
  it("in English and Hindi", () => {
    const src = readFileSync(new URL("../../../contracts/types.ts", import.meta.url), "utf8");
    const union = /export type ReasonCode =([\s\S]*?);/.exec(src)![1];
    const codes = [...union.matchAll(/"([a-z0-9-]+)"/g)].map((m) => m[1]);
    expect(codes.length).toBeGreaterThan(20);
    for (const c of codes) {
      expect(v2Strings.en, c).toHaveProperty(`rc_${c}`);
      expect(v2Strings.hi, c).toHaveProperty(`rc_${c}`);
    }
  });
});

import { withStation } from "./CannotAssess";
describe("one-tap station fix", () => {
  it("swaps only the named end of the named leg", () => {
    const legs: JourneyLeg[] = [{ kind: "train", id: "l1", number: "12003", from: "LKO", to: "NDLS", date: "2026-12-20", fromName: "Lucknow Charbagh", toName: "New Delhi" }];
    const out = withStation(legs, "l1", { code: "LJN", name: "Lucknow Junction", role: "from" });
    expect(out[0]).toMatchObject({ from: "LJN", fromName: "Lucknow Junction", to: "NDLS", toName: "New Delhi" });
    expect(withStation(legs, "other", { code: "LJN", name: "x", role: "from" })).toEqual(legs);
  });
});

import { boardTime } from "./ui";
describe("board times", () => {
  it("reads timetable HH:MM and ISO, never NaN", () => {
    expect(boardTime("23:35", "en")).toBe("11:35 pm");
    expect(boardTime("2026-12-19T00:02:00+05:30", "en")).toBe("12:02 am");
    expect(boardTime(null, "en")).toBe("");
    expect(boardTime("bad", "en")).toBe("");
  });
});

import { handoverKind, timetableCause } from "./journey";
import type { LegEstimate } from "./types";
describe("why a leg is timed from the timetable", () => {
  const est = (state: LegEstimate["state"], codes: string[]): LegEstimate =>
    ({ legId: "l1", kind: "train", state, depart: null, arrive: null, inputs: codes.map((reasonCode) => ({ kind: "schedule", minutes: null, reasonCode, text: "", label: "schedule", source: null })), source: null }) as unknown as LegEstimate;
  it("live legs say nothing", () => expect(timetableCause(est("delayed", ["running-late"]))).toBeNull());
  it("a run that has not begun is not a failure", () => {
    expect(timetableCause(est("not-started", ["timetable-not-live"]))).toBe("notStarted");
    expect(timetableCause(est("unknown", ["timetable-not-live", "not-started-yet"]))).toBe("notStarted");
  });
  it("a not-started run says so even without the timetable code (as the live API sends it)", () => {
    expect(timetableCause(est("not-started", ["not-started-yet", "on-time-so-far"]))).toBe("notStarted");
  });
  it("a spent allowance is named as such", () => expect(timetableCause(est("unknown", ["train-data-limit"]))).toBe("limit"));
  it("only a stated failure reads as could not be read", () => {
    expect(timetableCause(est("unknown", ["timetable-not-live", "source-down"]))).toBe("readFailed");
    expect(timetableCause(est("unknown", ["timetable-not-live", "no-live-data"]))).toBe("noLive");
  });
});

describe("handover wording", () => {
  const legs: JourneyLeg[] = [
    { kind: "train", id: "l1", number: "12230", from: "MB", to: "LKO", date: "2026-12-20" },
    { kind: "appointment", id: "a", place: "Exam centre, Lucknow", by: "2026-12-20T10:00:00+05:30" },
    { kind: "flight", id: "f", number: "6E 2135", from: "LKO", to: "BLR", date: "2026-12-20" },
  ];
  const h = (to: string) => ({ fromLegId: "l1", toLegId: to, verdict: "safe", bufferMinutes: null, neededMinutes: 0, reasonCode: "handover-safe", text: "" }) as never;
  it("into a fixed time is reach by", () => expect(handoverKind(h("a"), legs)).toEqual({ kind: "reach", place: "Exam centre, Lucknow", by: "2026-12-20T10:00:00+05:30" }));
  it("between a train and a flight is a change", () => expect(handoverKind(h("f"), legs)).toEqual({ kind: "change" }));
});

import { receiverCodeFrom, splitTrips, watchOpensAt } from "./journey";
describe("receiver code from the address", () => {
  const loc = (pathname: string, search = "", hash = "") => ({ pathname, search, hash });
  it("reads /t/<code> with or without the trailing slash", () => {
    expect(receiverCodeFrom(loc("/t/6w3cuk7f"))).toBe("6w3cuk7f");
    expect(receiverCodeFrom(loc("/t/6w3cuk7f/"))).toBe("6w3cuk7f");
  });
  it("falls back to ?c= and #", () => {
    expect(receiverCodeFrom(loc("/t/", "?c=abcd1234"))).toBe("abcd1234");
    expect(receiverCodeFrom(loc("/t/", "", "#abcd1234"))).toBe("abcd1234");
  });
  it("rejects anything that is not a plain short code", () => {
    expect(receiverCodeFrom(loc("/t/"))).toBeNull();
    expect(receiverCodeFrom(loc("/t/%3Cscript%3E/"))).toBeNull();
    expect(receiverCodeFrom(loc("/t/" + "a".repeat(40)))).toBeNull();
    expect(receiverCodeFrom(loc("/t/ab"))).toBeNull();
  });
});

// The six legs the live reader returns for a pasted nine-day North India itinerary (two flights, a night train, a
// train six days later, two flights two days after that).
const NORTH: JourneyLeg[] = [
  { id: "l1", kind: "flight", number: "6E 6815", from: "MAA", to: "BLR", date: "2027-01-09", scheduledDep: "2027-01-09T08:55:00+05:30", scheduledArr: "2027-01-09T10:05:00+05:30" },
  { id: "l2", kind: "flight", number: "6E 941", from: "BLR", to: "AGR", date: "2027-01-09", scheduledDep: "2027-01-09T11:05:00+05:30", scheduledArr: "2027-01-09T13:45:00+05:30" },
  { id: "l3", kind: "train", number: "11905", from: "AGC", to: "CDG", date: "2027-01-09", scheduledDep: "2027-01-09T19:10:00+05:30", scheduledArr: "2027-01-10T03:13:00+05:30" },
  { id: "l4", kind: "train", number: "12013", from: "UMB", to: "ASR", date: "2027-01-15", scheduledDep: "2027-01-15T18:53:00+05:30", scheduledArr: "2027-01-15T23:05:00+05:30" },
  { id: "l5", kind: "flight", number: "6E 584", from: "ATQ", to: "DEL", date: "2027-01-17", scheduledDep: "2027-01-17T08:50:00+05:30", scheduledArr: "2027-01-17T10:05:00+05:30" },
  { id: "l6", kind: "flight", number: "6E 6115", from: "DEL", to: "MAA", date: "2027-01-17", scheduledDep: "2027-01-17T13:00:00+05:30", scheduledArr: "2027-01-17T15:50:00+05:30" },
];

describe("splitTrips", () => {
  it("cuts the nine-day plan into the same three trips the API assesses", () => {
    expect(splitTrips(NORTH).map((t) => t.map((l) => l.id))).toEqual([["l1", "l2", "l3"], ["l4"], ["l5", "l6"]]);
  });
  it("keeps a handover under 12 hours in one trip and cuts at 12 hours", () => {
    const a = NORTH[0];
    const b = (dep: string): JourneyLeg => ({ ...(NORTH[1] as Extract<JourneyLeg, { kind: "flight" }>), scheduledDep: dep, scheduledArr: undefined });
    expect(splitTrips([a, b("2027-01-09T22:04:00+05:30")])).toHaveLength(1);
    expect(splitTrips([a, b("2027-01-09T22:05:00+05:30")])).toHaveLength(2);
  });
  it("without times, cuts only at two days or more", () => {
    const d = (id: string, date: string): JourneyLeg => ({ id, kind: "train", number: "12013", from: "UMB", to: "ASR", date });
    expect(splitTrips([d("a", "2027-01-09"), d("b", "2027-01-10")])).toHaveLength(1);
    expect(splitTrips([d("a", "2027-01-09"), d("b", "2027-01-11")])).toHaveLength(2);
  });
  it("a ground leg goes with the leg after it", () => {
    const g: JourneyLeg = { id: "g", kind: "ground", minutes: 40 };
    expect(splitTrips([NORTH[2], g, NORTH[3]]).map((t) => t.map((l) => l.id))).toEqual([["l3"], ["g", "l4"]]);
  });
  it("a night watch opens seven days before a trip starts", () => {
    expect(watchOpensAt("2027-01-15T18:53:00+05:30")).toBe(new Date(Date.parse("2027-01-08T18:53:00+05:30")).toISOString());
    expect(watchOpensAt(null)).toBeNull();
  });
});

import { spareAfterAllowance } from "./journey";
describe("spareAfterAllowance", () => {
  it("takes the allowance off the gap, as in the API's sentence for a flight change at Bengaluru", () => {
    const h = { fromLegId: "l1", toLegId: "l2", verdict: "tight" as const, bufferMinutes: { min: 50, likely: 60, max: 70 }, neededMinutes: 45, reasonCode: "handover-tight" as const, text: "" };
    expect(spareAfterAllowance(h)).toEqual({ min: 5, likely: 15, max: 25 });
    expect(spareAfterAllowance({ ...h, bufferMinutes: null })).toBeNull();
  });
});
