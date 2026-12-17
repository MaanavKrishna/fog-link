import type { FogBand, FogPoint } from "../api/types";
import { HOUR_MS, toMs } from "./time";

export const BAND_ORDER: FogBand[] = ["clear", "mist", "fog", "dense"];

/** Share of the row height a band fills. Height carries density, so colour is never the only cue. */
export const BAND_HEIGHT: Record<FogBand, number> = { clear: 0.06, mist: 0.34, fog: 0.66, dense: 1 };

export interface FogRun {
  band: FogBand;
  start: number;
  end: number;
  freshness: FogPoint["freshness"];
}

/** Each point stands for the hour starting at its time (or until the next point). */
export function fogRuns(points: FogPoint[]): FogRun[] {
  const pts = [...points].sort((a, b) => toMs(a.time) - toMs(b.time));
  const runs: FogRun[] = [];
  pts.forEach((p, i) => {
    const start = toMs(p.time);
    const end = i + 1 < pts.length ? toMs(pts[i + 1].time) : start + HOUR_MS;
    const last = runs[runs.length - 1];
    if (last && last.band === p.band && last.freshness === p.freshness && last.end === start) last.end = end;
    else runs.push({ band: p.band, start, end, freshness: p.freshness });
  });
  return runs;
}

/** Instant where observation stops and forecast begins: end of the last observed ("live") point. */
export function observedUntil(points: FogPoint[]): number | null {
  const live = points.filter((p) => p.freshness === "live").map((p) => toMs(p.time));
  if (live.length === 0) return null;
  const last = Math.max(...live);
  const next = points.map((p) => toMs(p.time)).filter((t) => t > last).sort((a, b) => a - b)[0];
  return next ?? last + HOUR_MS;
}

/** Band at an instant, or null if the timeline does not cover it. */
export function bandAt(points: FogPoint[], t: number): FogBand | null {
  const r = fogRuns(points).find((x) => t >= x.start && t < x.end);
  return r ? r.band : null;
}

/** Hours where a TEMPO or PROB group is worse than the prevailing forecast. */
export function variations(points: FogPoint[]) {
  const sorted = [...points].sort((a, b) => toMs(a.time) - toMs(b.time));
  return sorted.flatMap((p, i) => {
    const v = p.variation;
    if (!v || BAND_HEIGHT[v.band] <= BAND_HEIGHT[p.band]) return [];
    const start = toMs(p.time);
    const end = i + 1 < sorted.length ? toMs(sorted[i + 1].time) : start + HOUR_MS;
    return [{ start, end, band: v.band, kind: v.kind }];
  });
}

