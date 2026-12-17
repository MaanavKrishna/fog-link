import { describe, expect, it } from "vitest";
import { decodeTrip, encodeTrip, exampleTrip, tripFromHash } from "./trip";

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
