import type { JourneyAssessment, JourneyLeg, Move } from "./types";

/**
 * The "be there by" time is on the day the travelling ends: the first such time after the last train or flight
 * arrives (or leaves, when its arrival is not known). An overnight train arriving at 07:00 and an exam at 10:00
 * put the exam on the arrival day.
 */
export function appointmentTime(legs: JourneyLeg[], hhmm: string): string {
  const last = [...legs].reverse().find((l) => l.kind === "train" || l.kind === "flight");
  const base = last && (last.kind === "train" || last.kind === "flight") ? (last.scheduledArr ?? last.scheduledDep ?? `${last.date}T00:00:00+05:30`) : null;
  const day = (base ?? new Date(Date.now() + 5.5 * 3600_000).toISOString()).slice(0, 10);
  const at = `${day}T${hhmm}:00+05:30`;
  if (base && Date.parse(at) < Date.parse(base)) {
    const next = new Date(Date.parse(`${day}T12:00:00+05:30`) + 86_400_000).toISOString().slice(0, 10);
    return `${next}T${hhmm}:00+05:30`;
  }
  return at;
}


export type Headline = { state: "unknown" } | { state: "wait"; at: string } | { state: "now" } | { state: "late" };

/**
 * The headline and the best move come from this one rule, so they can never say different things:
 * - a "stay home until T" move with T still ahead makes the headline "Not yet. Leave at T";
 * - otherwise the leave-home range decides: before it, "leave at" its likely time; inside it, "leave now"; after its
 *   latest time, "past the leave time";
 * - a "stay home until T" move whose T has passed is shown as "leave as planned", never as a wait into the past.
 */
export function headlineAndMove(a: JourneyAssessment, now: number): { headline: Headline; move: Move } {
  const lh = a.leaveHome;
  const m = a.recommendedMove;
  const waitUntil = m.kind === "wait-at-home" && m.until ? Date.parse(m.until) : null;
  if (waitUntil !== null && now < waitUntil) return { headline: { state: "wait", at: m.until! }, move: m };
  const move: Move = waitUntil !== null ? { ...m, kind: "leave-as-planned", until: undefined } : m;
  if (!lh) return { headline: { state: "unknown" }, move };
  if (now > Date.parse(lh.range.latest)) return { headline: { state: "late" }, move };
  if (now >= Date.parse(lh.range.earliest) || waitUntil !== null) return { headline: { state: "now" }, move };
  return { headline: { state: "wait", at: lh.range.likely }, move };
}
