// What the board shows, worked out from the API's answer: each leg's level and the one fact that matters most, each
// change's level and spare-time line, and the announcement broken into short lines. Every level and count is the
// API's; this file only picks and arranges them.
import type { Handover, JourneyAssessment, JourneyLeg, LegEstimate, Risk } from "../v2/types";
import { risksOf, splitCaveat, topLevel, type RiskLevel } from "../v2/risk";
import { spareAfterAllowance } from "../v2/journey";

export type Level = RiskLevel;

/** The most serious level the API gives this leg (its own risks only); null when it gives none. */
export function legLevel(risks: Risk[], legId: string): Level | null {
  return topLevel(risks.filter((r) => r.legId === legId));
}

/** A change's level from its verdict: safe low, tight medium, likely missed high. */
export function changeLevel(h: Handover): Level | null {
  return h.verdict === "safe" ? "low" : h.verdict === "tight" ? "medium" : h.verdict === "miss" ? "high" : null;
}

/** The one fact under a board row, as a key and its numbers; the page words it. */
export type LegFactKey =
  | { k: "cancelled"; n: number; of: number }
  | { k: "diverted"; n: number; of: number }
  | { k: "late"; n: number; of: number }
  | { k: "fog"; n: number }
  | { k: "lateNow"; min: number }
  | { k: "onTimeNow" }
  | { k: "stateCancelled" }
  | { k: "stateDiverted" }
  | { k: "notStarted" }
  | { k: "schedule" }
  | { k: "timetable" };

export function legFact(risks: Risk[], leg: JourneyLeg, est: LegEstimate | undefined): LegFactKey | null {
  if (est?.state === "cancelled") return { k: "stateCancelled" };
  if (est?.state === "diverted") return { k: "stateDiverted" };
  const live = est?.inputs.find((i) => i.kind === "live-delay" && i.label === "live" && typeof i.minutes === "number");
  if (live && typeof live.minutes === "number" && (est?.state === "delayed" || est?.state === "on-time" || est?.state === "departed"))
    return live.minutes > 0 ? { k: "lateNow", min: live.minutes } : { k: "onTimeNow" };
  const own = risks.filter((r) => r.legId === leg.id && r.level !== "low" && r.count);
  const top = own[0] ?? risks.find((r) => r.legId === leg.id && r.count && r.count.n > 0 && (r.kind === "fog" || r.kind === "flight-fog"));
  if (top?.count) {
    const { n, of } = top.count;
    if (top.kind === "cancellation") return { k: "cancelled", n, of };
    if (top.kind === "diverted") return { k: "diverted", n, of };
    if (top.kind === "long-delay") return { k: "late", n, of };
    if ((top.kind === "fog" || top.kind === "flight-fog") && of === 10 && n > 0) return { k: "fog", n };
  }
  if (leg.kind === "flight") return { k: "schedule" };
  if (est?.state === "not-started") return { k: "notStarted" };
  return leg.kind === "train" ? { k: "timetable" } : null;
}

/** Spare minutes after the allowance and how late the arriving leg may be, for a change row. */
export function changeFigures(h: Handover): { spare: number | null; absorb: number | null } {
  const s = spareAfterAllowance(h);
  return { spare: s ? s.likely : null, absorb: typeof h.absorbMinutes === "number" ? h.absorbMinutes : null };
}

/** The announcement in at most three short lines: sentences kept whole, later ones joined when there are more. */
export function announceLines(text: string, max = 3): string[] {
  const parts = text
    .split(/(?<=[.।])\s+/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (parts.length <= max) return parts;
  const head = parts.slice(0, max - 1);
  return [...head, parts.slice(max - 1).join(" ")];
}

/** Risks for the trip on show: the answered trip's own list, or a later trip's from history. */
export function tripRisks(a: JourneyAssessment, tripIndex: number | null): Risk[] {
  if (tripIndex === null) return risksOf(a);
  const t = a.trips?.find((x) => x.index === tripIndex);
  return t && t.state !== "now" ? risksOf(t) : risksOf(a);
}

/** The one caveat line, shown once at the foot of a risk list. */
export function caveatOf(risks: Risk[]): string | null {
  for (const r of risks) {
    const c = splitCaveat(r).caveat;
    if (c) return c;
  }
  return null;
}

/** Is anything medium or high? Otherwise the list becomes one calm line. */
export function anythingSerious(risks: Risk[]): boolean {
  return risks.some((r) => r.level !== "low");
}
