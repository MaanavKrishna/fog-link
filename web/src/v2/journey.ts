import type { Handover, JourneyAssessment, JourneyLeg, LegEstimate, Move } from "./types";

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
  | { state: "now" }
  | { state: "planned"; at: string | null };

/**
 * The headline is the recommended move, so the two can never say different things. The API decides the move
 * (plain code, from the clock when it answered): wait at home until T, leave by T, or leave now. Other moves keep the
 * leave-home time as the headline when there is one.
 */
export function headlineAndMove(a: JourneyAssessment): { headline: Headline; move: Move } {
  const m = a.recommendedMove;
  if (m.kind === "cannot-assess") return { headline: { state: "unknown" }, move: m };
  if (m.kind === "wait-at-home" && m.until)
    return { headline: { state: "wait", at: m.until, by: m.deadline && m.deadline !== m.until ? m.deadline : undefined }, move: m };
  if (m.kind === "leave-by" && m.deadline) return { headline: { state: "by", at: m.deadline }, move: m };
  if (m.kind === "leave-now") return { headline: { state: "now" }, move: m };
  // Leave as planned (and every other move): a calm "leave at", never "not yet".
  if (a.leaveHome || m.kind === "leave-as-planned") return { headline: { state: "planned", at: a.leaveHome?.range.likely ?? null }, move: m };
  return { headline: { state: "unknown" }, move: m };
}

/** A range whose ends are the same time is one time, never "from 12:25 to 12:25". */
export function isPoint(r: { earliest: string; latest: string }): boolean {
  return Date.parse(r.earliest) === Date.parse(r.latest);
}


/**
 * Why a leg is timed from the timetable, from the API's own codes only: a run that has not begun, a real failure to
 * read live data, or (when the API does not say which) simply no live position yet. Null when the leg is live.
 */
export function timetableCause(est: LegEstimate | undefined): "notStarted" | "limit" | "readFailed" | "noLive" | null {
  if (!est) return null;
  const has = (c: string) => est.inputs.some((i) => i.reasonCode === c);
  if (est.state === "not-started" || has("not-started-yet")) return "notStarted";
  if (has("train-data-limit")) return "limit";
  if (has("source-down")) return "readFailed";
  return has("timetable-not-live") ? "noLive" : null;
}

/** A handover into a fixed time is "reach X by T"; between trains and flights it is a change. */
export function handoverKind(h: Handover, legs: JourneyLeg[]): { kind: "reach"; place: string; by: string } | { kind: "change" } {
  const to = legs.find((l) => l.id === h.toLegId);
  return to?.kind === "appointment" ? { kind: "reach", place: to.place, by: to.by } : { kind: "change" };
}

/** Receiver codes are short and plain; anything else never reaches the API. */
export const RECEIVER_CODE = /^[A-Za-z0-9_-]{4,32}$/;

/**
 * The receiver code from the page address: /t/<code> or /t/<code>/ (the form the app creates), or ?c=<code> and
 * #<code> as fallbacks. Null when there is none or it is not a valid code.
 */
export function receiverCodeFrom(loc: { pathname: string; search: string; hash: string }): string | null {
  const fromPath = /^\/t\/([^/]+)\/?$/.exec(loc.pathname)?.[1];
  const raw = fromPath ?? new URLSearchParams(loc.search).get("c") ?? (loc.hash.length > 1 ? loc.hash.slice(1) : null);
  if (!raw) return null;
  let code: string;
  try {
    code = decodeURIComponent(raw);
  } catch {
    return null;
  }
  return RECEIVER_CODE.test(code) ? code : null;
}
