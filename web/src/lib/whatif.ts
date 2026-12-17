import type { Assumption, Connection, Verdict } from "../api/types";

export interface WhatIf {
  verdict: Verdict;
  /** Minutes between the delayed arrival and the next departure. */
  bufferMinutes: number | null;
  /** Buffer minus the time needed to change. */
  spareMinutes: number | null;
}

/**
 * "If the first leg runs `delay` minutes late": the connection's verdict and spare time, computed instantly from
 * the thresholds the API returns with the assessment (no request per slider step). With no thresholds, the
 * verdict follows the API's stated tight margin. A delay of 0 returns the API's own verdict unchanged.
 */
export function whatIf(c: Connection, delay: number, assumptions: Assumption[] = []): WhatIf {
  if (c.bufferMinutes === null) return { verdict: delay === 0 ? c.verdict : "unknown", bufferMinutes: null, spareMinutes: null };
  const bufferMinutes = c.bufferMinutes - delay;
  const spareMinutes = bufferMinutes - c.neededMinutes;
  if (delay === 0) return { verdict: c.verdict, bufferMinutes, spareMinutes };
  const th = c.delayThresholds;
  let verdict: Verdict;
  if (th) verdict = delay >= th.riskyAtMinutes ? "risky" : delay >= th.tightAtMinutes ? "tight" : "safe";
  else {
    const margin = assumptions.find((a) => a.id === "tight-margin")?.minutes ?? 45;
    verdict = spareMinutes < 0 ? "risky" : spareMinutes < margin ? "tight" : "safe";
  }
  return { verdict, bufferMinutes, spareMinutes };
}

export const WHATIF_MAX = 180;
export const WHATIF_STEP = 5;
