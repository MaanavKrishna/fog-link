import { describe, expect, it } from "vitest";
import { MAX_CODE_LENGTH, decodeTrip, encodeTrip, exampleTrip, tripFromHash, withScheduledFlight } from "./trip";

describe("share code is hostile input", () => {
  const enc = (o: unknown) => Buffer.from(JSON.stringify(o)).toString("base64url");
  const leg = ["train", "12230", "LKO", "NDLS", "2026-12-18T22:00:00+05:30", "2026-12-19T07:05:00+05:30", 0];

  it("accepts a well-formed code", () => {
    expect(decodeTrip(enc({ v: 1, l: [leg] }))?.legs[0].number).toBe("12230");
  });

  it("rejects oversize, odd characters, bad fields and markup", () => {
    expect(decodeTrip("A".repeat(MAX_CODE_LENGTH + 1))).toBeNull();
    expect(decodeTrip("abc<script>")).toBeNull();
    expect(decodeTrip(enc({ v: 1, l: [[...leg.slice(0, 1), "<img src=x>", ...leg.slice(2)]] }))).toBeNull();
    expect(decodeTrip(enc({ v: 1, l: [[...leg.slice(0, 2), "javascript:", ...leg.slice(3)]] }))).toBeNull();
    expect(decodeTrip(enc({ v: 1, l: [[...leg.slice(0, 4), "tomorrow", ...leg.slice(5)]] }))).toBeNull();
    expect(decodeTrip(enc({ v: 1, l: Array(7).fill(leg) }))).toBeNull();
    expect(decodeTrip(enc({ v: 1, l: [leg], t: 99999 }))).toBeNull();
    expect(decodeTrip(enc({ v: 1, l: [leg], e: "Bad id!" }))).toBeNull();
    expect(decodeTrip(enc({ v: 1, l: [leg], x: [5] }))).toBeNull();
    expect(decodeTrip(enc({ v: 1, l: [[...leg.slice(0, 4), leg[5], leg[4], 0]] }))).toBeNull();
  });

  it("keeps illustrative-leg marks through the link", () => {
    const t = exampleTrip("two-trains", Date.parse("2026-12-17T18:00:00+05:30"));
    expect(decodeTrip(encodeTrip(t))!.illustrative).toHaveLength(2);
  });
});

describe("example flight from the schedule", () => {
  it("swaps in the first scheduled flight three or more hours after the train", () => {
    const t = exampleTrip("train-flight", Date.parse("2026-12-17T18:00:00+05:30"));
    const opt = (dep: string, no: string) => ({
      flight: { flightNo: no, airline: "AI", airlineName: "Air India", origin: "DEL", destination: "BLR", depIST: dep, arrIST: "15:00", days: [1], effectiveFrom: "", effectiveTo: "" },
      date: "2026-12-18",
      exposure: { score: 0, depHourPctBelow550: null, arrHourPctBelow550: null, forecastBandAtDep: null, forecastBandAtArr: null, reasons: [] },
      airlineOnTimePct: null,
      rank: 1,
    });
    const out = withScheduledFlight(t, [opt("09:00", "AI 1"), opt("12:30", "AI 3"), opt("10:30", "AI 2")]);
    expect(out.legs[1].number).toBe("AI 2");
    expect(out.illustrative).toEqual(["ex1-train"]);
  });
});

describe("share link", () => {
  it("round-trips a trip through the URL fragment", () => {
    const t = exampleTrip("train-flight", Date.parse("2026-12-17T18:00:00+05:30"));
    const back = decodeTrip(encodeTrip(t))!;
    expect(back.legs.map((l) => [l.mode, l.number, l.from, l.to, l.scheduledDep, l.scheduledArr])).toEqual(
      t.legs.map((l) => [l.mode, l.number, l.from, l.to, l.scheduledDep, l.scheduledArr]),
    );
    expect(back.example).toBe("train-flight");
  });

  it("rejects garbage instead of throwing", () => {
    expect(decodeTrip("not-a-trip")).toBeNull();
    expect(tripFromHash("#other=1")).toBeNull();
  });

  it("starts examples tomorrow night after 20:00 IST", () => {
    const t = exampleTrip("two-trains", Date.parse("2026-12-17T21:00:00+05:30"));
    expect(t.legs[0].scheduledDep.startsWith("2026-12-18T22:00")).toBe(true);
  });
});
