import type { JourneyLeg } from "./types";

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
