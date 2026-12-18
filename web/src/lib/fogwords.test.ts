import { describe, expect, it } from "vitest";
import { bandWord, vis } from "./fogwords";

describe("fog words", () => {
  it("rounds distances the way people say them", () => {
    expect(vis(2240, "en")).toBe("2.2 km");
    expect(vis(320, "en")).toBe("300 m");
    expect(vis(45, "en")).toBe("50 m");
  });
  it("names the band in both languages", () => {
    expect(bandWord("dense", "en")).not.toBe(bandWord("dense", "hi"));
  });
});
