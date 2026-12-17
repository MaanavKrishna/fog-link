import { describe, expect, it } from "vitest";
import { LAMP_DISTANCES_M, fogDensity, fogLayer, lampOpacity, lampRow, project, transmission, visibleLampCount } from "./lamps";

describe("metres to lamps", () => {
  it("shows the whole line at 5,000 m, three lamps at 300 m and one at 50 m", () => {
    expect(visibleLampCount(5000)).toBe(LAMP_DISTANCES_M.length);
    expect(visibleLampCount(300)).toBe(3);
    expect(visibleLampCount(50)).toBe(1);
  });

  it("shows no lamps when visibility is unknown or below the nearest lamp", () => {
    expect(visibleLampCount(null)).toBe(0);
    expect(visibleLampCount(Number.NaN)).toBe(0);
    expect(visibleLampCount(20)).toBe(0);
    expect(visibleLampCount(-5)).toBe(0);
  });

  it("never shows fewer lamps as visibility improves", () => {
    let last = 0;
    for (let v = 0; v <= 10000; v += 25) {
      const n = visibleLampCount(v);
      expect(n).toBeGreaterThanOrEqual(last);
      last = n;
    }
  });

  it("keeps every counted lamp visible and hides lamps well beyond the visibility", () => {
    for (const v of [50, 200, 300, 600, 1500, 5000]) {
      for (const d of LAMP_DISTANCES_M) {
        const o = lampOpacity(d, v);
        if (d <= v) expect(o).toBeGreaterThanOrEqual(0.28);
        if (d >= v * 1.25) expect(o).toBe(0);
        expect(o).toBeLessThanOrEqual(1);
      }
    }
  });

  it("fades lamps with distance", () => {
    const row = lampRow(1500, -1);
    for (let i = 1; i < row.length; i++) expect(row[i].opacity).toBeLessThanOrEqual(row[i - 1].opacity);
  });

  it("makes fog thicker as visibility falls, from 0 when clear to 1 at its thickest", () => {
    expect(fogDensity(5000)).toBe(0);
    expect(fogDensity(9999)).toBe(0);
    expect(fogDensity(50)).toBe(1);
    expect(fogDensity(10)).toBe(1);
    expect(fogDensity(300)).toBeGreaterThan(fogDensity(600));
    expect(fogDensity(600)).toBeGreaterThan(fogDensity(2000));
  });

  it("draws far lamps closer to the horizon and smaller", () => {
    const a = project(30, -1);
    const b = project(4500, -1);
    expect(a.s).toBeCloseTo(1);
    expect(b.s).toBeLessThan(0.05);
    expect(b.y).toBeLessThan(a.y);
  });
});

describe("layered fog", () => {
  it("adds up: layers over a path hide as much as one layer over the whole path", () => {
    const v = 400;
    const whole = fogLayer(600, 0, v);
    const a = fogLayer(600, 240, v);
    const b = fogLayer(240, 0, v);
    expect(1 - (1 - a) * (1 - b)).toBeCloseTo(whole, 10);
  });

  it("hides far things in thick fog and barely touches them in clear air", () => {
    expect(fogLayer(600, 0, 100)).toBeGreaterThan(0.99);
    expect(fogLayer(600, 0, 10000)).toBeLessThan(0.15);
    expect(transmission(0, 50)).toBe(1);
    expect(transmission(300, 300)).toBeCloseTo(Math.exp(-2.4), 6);
  });
});
