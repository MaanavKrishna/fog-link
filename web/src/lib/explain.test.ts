import { describe, expect, it } from "vitest";
import { shorten } from "./explain";

describe("short plain-words explanation", () => {
  it("keeps a lead and three lines, folds the rest", () => {
    const text = "Tight: 30 min to spare.\nConnections:\n- A to B: tight\nFog at departure:\n- A: clear\n- B: fog\n- C: mist\n- D: clear";
    const s = shorten({ text, generatedBy: "template" });
    expect(s.lead).toBe("Tight: 30 min to spare.");
    expect(s.lines).toEqual(["A to B: tight", "A: clear", "B: fog"]);
    expect(s.rest).toEqual(["C: mist", "D: clear"]);
  });

  it("prefers the API's own lead and lines", () => {
    const s = shorten({ text: "x", generatedBy: "template", lead: "Lead.", lines: ["1", "2", "3", "4"] });
    expect(s).toEqual({ lead: "Lead.", lines: ["1", "2", "3"], rest: ["4"] });
  });
});
