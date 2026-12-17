import { describe, expect, it } from "vitest";
import type { Leg } from "./types";
import { contractLeg } from "./client";

describe("request bodies are strict", () => {
  it("sends only contract fields on a leg", () => {
    const leg = {
      id: "a", mode: "train", number: "12230", from: "LKO", to: "NDLS",
      scheduledDep: "2026-12-18T22:00:00+05:30", scheduledArr: "2026-12-19T07:05:00+05:30",
      linkedToPrevious: undefined, extra: "x", illustrative: true,
    } as unknown as Leg;
    expect(Object.keys(contractLeg(leg)).sort()).toEqual(["from", "id", "mode", "number", "scheduledArr", "scheduledDep", "to"]);
  });
});
