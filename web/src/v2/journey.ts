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

// ---------- trips of a longer plan ----------

/** A handover this long or longer separates two trips (the API's rule, so the list matches what it assesses). */
export const TRIP_GAP_HOURS = 12;
/** Without times, legs this many days apart or more are separate trips. */
export const DATE_ONLY_GAP_DAYS = 2;
/** A night watch starts at most this many days before a trip's first departure. */
export const WATCH_MAX_DAYS_AHEAD = 7;

type Mark = { at: number | null; day: string | null };
const istDay = (ms: number) => new Date(ms + 5.5 * 3600_000).toISOString().slice(0, 10);
const ms = (iso?: string) => {
  if (!iso) return null;
  const v = Date.parse(iso);
  return Number.isNaN(v) ? null : v;
};
const dayGap = (a: string, b: string) => Math.round((Date.parse(`${b}T12:00:00Z`) - Date.parse(`${a}T12:00:00Z`)) / 86_400_000);

function legStart(l: JourneyLeg): Mark {
  if (l.kind === "train" || l.kind === "flight") return { at: ms(l.scheduledDep), day: l.date || null };
  if (l.kind === "appointment") {
    const at = ms(l.by);
    return { at, day: at === null ? null : istDay(at) };
  }
  return { at: null, day: null };
}

function legEnd(l: JourneyLeg): Mark {
  if (l.kind === "train" || l.kind === "flight") {
    // Without an arrival time only the day is known: a departure is not the end of an overnight run.
    const at = ms(l.scheduledArr);
    const dep = ms(l.scheduledDep);
    return { at, day: at !== null ? istDay(at) : dep !== null ? istDay(dep) : l.date || null };
  }
  return legStart(l);
}

function longGap(end: Mark, start: Mark): boolean {
  if (end.at !== null && start.at !== null) return start.at - end.at >= TRIP_GAP_HOURS * 3600_000;
  if (end.at !== null && start.day !== null) return dayGap(istDay(end.at), start.day) >= DATE_ONLY_GAP_DAYS;
  if (end.day !== null && start.day !== null) return dayGap(end.day, start.day) >= DATE_ONLY_GAP_DAYS;
  return false;
}

/**
 * The legs cut into trips where the gap between one leg's end and the next leg's start is long (a hotel night, days
 * in a city). A ground leg stays with the leg after it. Same rule as the API's, so the plan reads the same before
 * and after it is checked.
 */
export function splitTrips(legs: JourneyLeg[]): JourneyLeg[][] {
  const trips: JourneyLeg[][] = [];
  let current: JourneyLeg[] = [];
  let lastEnd: Mark = { at: null, day: null };
  for (const l of legs) {
    if (l.kind === "ground") {
      current.push(l);
      continue;
    }
    if (current.length && longGap(lastEnd, legStart(l))) {
      const tail: JourneyLeg[] = [];
      while (current.length && current[current.length - 1].kind === "ground") tail.unshift(current.pop()!);
      if (current.length) trips.push(current);
      current = tail;
    }
    current.push(l);
    const e = legEnd(l);
    if (e.at !== null || e.day !== null) lastEnd = e;
  }
  if (current.length) trips.push(current);
  return trips;
}

/** When a trip starts, for its heading: the first known departure, or noon of its first date. */
export function tripStartIso(trip: JourneyLeg[]): string | null {
  for (const l of trip) {
    const s = legStart(l);
    if (s.at !== null) return new Date(s.at).toISOString();
    if (s.day) return `${s.day}T12:00:00+05:30`;
  }
  return null;
}

/** The legs of the trip the API answered: every leg when the plan is one trip. */
export function answeredLegs(a: JourneyAssessment): JourneyLeg[] {
  const now = a.trips?.find((x) => x.state === "now");
  if (!now) return a.journey.legs;
  const ids = new Set(now.legIds);
  return a.journey.legs.filter((l) => ids.has(l.id));
}

/** The earliest a night watch can start for a trip that starts at `start`; null when unknown. */
export function watchOpensAt(start: string | null | undefined): string | null {
  const s = ms(start ?? undefined);
  return s === null ? null : new Date(s - WATCH_MAX_DAYS_AHEAD * 86_400_000).toISOString();
}

/**
 * Spare time at a handover after its allowance: the gap (which already has any transfer across a city taken off)
 * minus the minutes needed there (45 for a flight change at one airport). Matches the numbers in the API's sentence.
 */
export function spareAfterAllowance(h: Handover): { min: number; likely: number; max: number } | null {
  const b = h.bufferMinutes;
  if (!b) return null;
  return { min: b.min - h.neededMinutes, likely: b.likely - h.neededMinutes, max: b.max - h.neededMinutes };
}
