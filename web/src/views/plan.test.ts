import { describe, expect, it } from "vitest";
import type { PlanOption } from "../api/types";
import { fogOdds, monthsLabel, namedFlights, planLeg, stackLevels } from "./PlanPage";

describe("fogOdds", () => {
  it("says times in ten from 10 %", () => {
    expect(fogOdds(40.6)).toEqual({ kind: "in", n: 4, of: 10 });
    expect(fogOdds(12.5)).toEqual({ kind: "in", n: 1, of: 10 });
    expect(fogOdds(37.7)).toEqual({ kind: "in", n: 4, of: 10 });
    expect(fogOdds(15)).toEqual({ kind: "in", n: 2, of: 10 });
  });
  it("never says ten in ten unless it always was", () => {
    expect(fogOdds(94)).toEqual({ kind: "in", n: 9, of: 10 });
    expect(fogOdds(97)).toEqual({ kind: "almost" });
    expect(fogOdds(100)).toEqual({ kind: "always" });
  });
  it("says once in N for small shares, never rounding them to zero", () => {
    expect(fogOdds(9.8)).toEqual({ kind: "in", n: 1, of: 10 });
    expect(fogOdds(4.3)).toEqual({ kind: "in", n: 1, of: 20 });
    expect(fogOdds(2.4)).toEqual({ kind: "in", n: 1, of: 50 });
    expect(fogOdds(1.3)).toEqual({ kind: "in", n: 1, of: 100 });
    expect(fogOdds(1.1)).toEqual({ kind: "in", n: 1, of: 100 });
    expect(fogOdds(0.5)).toEqual({ kind: "in", n: 1, of: 200 });
  });
  it("says rarely only under 0.5 %, and never only at zero", () => {
    expect(fogOdds(0.49)).toEqual({ kind: "rare" });
    expect(fogOdds(0.1)).toEqual({ kind: "rare" });
    expect(fogOdds(0)).toEqual({ kind: "never" });
  });
});

const opt = (flightNo: string, dep: string, arr: string, rank: number, tag?: PlanOption["tag"]): PlanOption => ({
  flight: {
    flightNo,
    airline: flightNo.slice(0, 2),
    airlineName: "IndiGo",
    origin: "DEL",
    destination: "BLR",
    depIST: dep,
    arrIST: arr,
    days: [1, 2, 3, 4, 5, 6, 7],
    effectiveFrom: "2026-10-25",
    effectiveTo: "2027-03-27",
  },
  date: "2026-12-19",
  exposure: { score: 0, depHourPctBelow550: 1, arrHourPctBelow550: 0, forecastBandAtDep: null, forecastBandAtArr: null, reasons: [] },
  airlineOnTimePct: null,
  rank,
  tag,
});

describe("planLeg", () => {
  it("builds a contract leg with IST offsets", () => {
    const l = planLeg(opt("6E 2329", "14:20", "17:20", 1), { from: "Delhi", to: "Bengaluru" });
    expect(l).toEqual({
      id: "plan-6E2329",
      mode: "flight",
      number: "6E 2329",
      name: "IndiGo",
      from: "DEL",
      to: "BLR",
      fromName: "Delhi",
      toName: "Bengaluru",
      scheduledDep: "2026-12-19T14:20:00+05:30",
      scheduledArr: "2026-12-19T17:20:00+05:30",
    });
  });
  it("arrives the next day when the arrival clock is earlier", () => {
    const l = planLeg(opt("IX 1071", "21:10", "00:10", 1));
    expect(l.scheduledArr).toBe("2026-12-20T00:10:00+05:30");
    expect(l.fromName).toBeUndefined();
  });
});

describe("namedFlights", () => {
  it("takes the API's first three and its last as the worst", () => {
    const os = [opt("A", "08:00", "11:00", 5), opt("B", "14:00", "17:00", 1), opt("C", "15:00", "18:00", 2), opt("D", "16:00", "19:00", 3), opt("E", "12:00", "15:00", 4)];
    const { safest, worst } = namedFlights(os);
    expect(safest.map((o) => o.flight.flightNo)).toEqual(["B", "C", "D"]);
    expect(worst?.flight.flightNo).toBe("A");
  });
  it("prefers the API's own avoid tag", () => {
    const os = [opt("A", "08:00", "11:00", 4, "avoid"), opt("B", "14:00", "17:00", 1), opt("C", "15:00", "18:00", 2), opt("D", "16:00", "19:00", 3), opt("E", "12:00", "15:00", 5)];
    expect(namedFlights(os).worst?.flight.flightNo).toBe("A");
  });
  it("names no worst among three or fewer", () => {
    expect(namedFlights([opt("A", "08:00", "11:00", 1), opt("B", "09:00", "12:00", 2)]).worst).toBeNull();
  });
});

describe("stackLevels", () => {
  it("lifts dots that would overlap", () => {
    expect(stackLevels([0, 5, 8, 30, 31], 14)).toEqual([0, 1, 2, 0, 1]);
  });
});

describe("monthsLabel", () => {
  it("names a fog-season pair", () => {
    expect(monthsLabel("2026-01/2026-02", "en")).toBe("Jan and Feb 2026");
  });
});
