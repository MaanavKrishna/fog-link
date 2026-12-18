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


export type Headline =
  | { state: "unknown" }
  | { state: "wait"; at: string; by?: string }
  | { state: "by"; at: string }
  | { state: "now" };

/**
 * The headline is the recommended move, so the two can never say different things. The API decides the move
 * (plain code, from the clock when it answered): wait at home until T, leave by T, or leave now. Other moves keep the
 * leave-home time as the headline when there is one.
 */
export function headlineAndMove(a: JourneyAssessment): { headline: Headline; move: Move } {
  const m = a.recommendedMove;
  if (m.kind === "wait-at-home" && m.until) return { headline: { state: "wait", at: m.until, by: m.deadline ?? undefined }, move: m };
  if (m.kind === "leave-by" && m.deadline) return { headline: { state: "by", at: m.deadline }, move: m };
  if (m.kind === "leave-now") return { headline: { state: "now" }, move: m };
  if (a.leaveHome) return { headline: { state: "wait", at: a.leaveHome.range.likely }, move: m };
  return { headline: { state: "unknown" }, move: m };
}
