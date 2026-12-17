import { describe, expect, it } from "vitest";
import type { FogPoint } from "../api/types";
import { bandAt, fogRuns, observedUntil, variations } from "./fog";

const T = Date.parse("2026-12-18T00:00:00+05:30");
const p = (h: number, band: FogPoint["band"], freshness: FogPoint["freshness"] = "forecast"): FogPoint => ({
  time: new Date(T + h * 3600_000).toISOString(),
  visibilityM: null,
  band,
  freshness,
});

describe("fog runs", () => {
  const pts = [p(0, "mist", "live"), p(1, "fog", "live"), p(2, "fog"), p(3, "fog"), p(4, "dense"), p(5, "clear")];

  it("merges consecutive hours with the same band and freshness", () => {
    const runs = fogRuns(pts);
    expect(runs.map((r) => [r.band, (r.end - r.start) / 3600_000])).toEqual([
      ["mist", 1],
      ["fog", 1],
      ["fog", 2],
      ["dense", 1],
      ["clear", 1],
    ]);
  });

  it("finds where observation ends", () => {
    expect(observedUntil(pts)).toBe(T + 2 * 3600_000);
    expect(observedUntil(pts.filter((x) => x.freshness !== "live"))).toBeNull();
  });

  it("reads the band at an instant", () => {
    expect(bandAt(pts, T + 4.5 * 3600_000)).toBe("dense");
    expect(bandAt(pts, T + 9 * 3600_000)).toBeNull();
  });
});

describe("forecast variations", () => {
  it("keeps only groups worse than the prevailing band, for that hour", () => {
    const pts: FogPoint[] = [
      { ...p(0, "mist"), variation: { kind: "TEMPO", visibilityM: 300, band: "fog" } },
      { ...p(1, "fog"), variation: { kind: "PROB30", visibilityM: 800, band: "mist" } },
      p(2, "fog"),
    ];
    const v = variations(pts);
    expect(v).toHaveLength(1);
    expect(v[0]).toMatchObject({ band: "fog", kind: "TEMPO", start: T, end: T + 3600_000 });
  });
});
