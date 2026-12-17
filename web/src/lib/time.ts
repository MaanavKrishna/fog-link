// Time helpers. All display is in India Standard Time (UTC+05:30, no daylight saving).

export const IST_OFFSET_MS = 5.5 * 3600_000;
export const HOUR_MS = 3600_000;
export const MIN_MS = 60_000;

export function toMs(t: string | number | Date): number {
  if (typeof t === "number") return t;
  if (t instanceof Date) return t.getTime();
  return Date.parse(t);
}

/** "07:10" in IST for any instant. */
export function formatIST(t: string | number | Date): string {
  const d = new Date(toMs(t) + IST_OFFSET_MS);
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

/** IST calendar date as YYYY-MM-DD. */
export function istDate(t: string | number | Date): string {
  return new Date(toMs(t) + IST_OFFSET_MS).toISOString().slice(0, 10);
}

/** IST hour of day 0-23. */
export function istHour(t: string | number | Date): number {
  return new Date(toMs(t) + IST_OFFSET_MS).getUTCHours();
}

/** Build an ISO string with +05:30 offset from an IST date and "HH:MM". */
export function istIso(date: string, hhmm: string): string {
  return `${date}T${hhmm}:00+05:30`;
}

export function addDays(date: string, n: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

// ---------- time to pixel ----------

export interface TimeScale {
  start: number;
  end: number;
  width: number;
  /** Pixel position of an instant. Not clamped: callers clip. */
  x(t: string | number): number;
  /** Instant at a pixel position. */
  t(x: number): number;
  /** Width in pixels of a duration in milliseconds. */
  w(ms: number): number;
}

export function createTimeScale(start: number, end: number, width: number): TimeScale {
  if (!(end > start)) throw new Error("time scale needs end after start");
  if (!(width > 0)) throw new Error("time scale needs a positive width");
  const k = width / (end - start);
  return {
    start,
    end,
    width,
    x: (t) => (toMs(t) - start) * k,
    t: (x) => start + x / k,
    w: (ms) => ms * k,
  };
}

export function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

/** Instants on IST hour boundaries that are multiples of stepHours, within [start, end]. */
export function hourTicks(start: number, end: number, stepHours = 1): number[] {
  const step = stepHours * HOUR_MS;
  const first = Math.ceil((start + IST_OFFSET_MS) / step) * step - IST_OFFSET_MS;
  const out: number[] = [];
  for (let t = first; t <= end; t += step) out.push(t);
  return out;
}

/** Total drawing width: fill the container, but never squeeze an hour below minPxPerHour. */
export function timelineWidth(containerPx: number, start: number, end: number, minPxPerHour = 30): number {
  const hours = (end - start) / HOUR_MS;
  return Math.max(containerPx, Math.ceil(hours * minPxPerHour));
}

/** Tick step that keeps labels at least minLabelPx apart. */
export function tickStepHours(pxPerHour: number, minLabelPx = 44): number {
  for (const s of [1, 2, 3, 4, 6, 12]) if (s * pxPerHour >= minLabelPx) return s;
  return 24;
}

/**
 * Window to draw for a trip: an hour before the first departure to an hour after the last arrival,
 * stretched to include "now" when now is within 12 hours before the trip, and at least minHours long.
 */
export function tripWindow(
  spans: { start: number; end: number }[],
  now: number,
  padHours = 1.5,
  minHours = 10,
  /** Stretch the window to include "now" only when now is at most this many hours before the trip. */
  pullNowHours = 12,
): { start: number; end: number } {
  if (spans.length === 0) return { start: now - HOUR_MS, end: now + 29 * HOUR_MS };
  let start = Math.min(...spans.map((s) => s.start)) - padHours * HOUR_MS;
  let end = Math.max(...spans.map((s) => s.end)) + padHours * HOUR_MS;
  if (now < start && start - now < pullNowHours * HOUR_MS) start = now - HOUR_MS / 2;
  if (now > end && now - end < 6 * HOUR_MS) end = now + HOUR_MS / 2;
  if (end - start < minHours * HOUR_MS) {
    const extra = minHours * HOUR_MS - (end - start);
    start -= extra / 2;
    end += extra / 2;
  }
  return { start, end };
}

// ---------- countdowns ----------

export type CountdownUrgency = "over" | "critical" | "soon" | "later";

export interface CountdownParts {
  past: boolean;
  totalMs: number;
  days: number;
  hours: number;
  minutes: number;
  seconds: number;
  urgency: CountdownUrgency;
}

export function countdown(deadline: string | number, now: number): CountdownParts {
  const totalMs = toMs(deadline) - now;
  const past = totalMs <= 0;
  const abs = Math.abs(totalMs);
  const days = Math.floor(abs / (24 * HOUR_MS));
  const hours = Math.floor((abs % (24 * HOUR_MS)) / HOUR_MS);
  const minutes = Math.floor((abs % HOUR_MS) / MIN_MS);
  const seconds = Math.floor((abs % MIN_MS) / 1000);
  const urgency: CountdownUrgency = past
    ? "over"
    : totalMs < 15 * MIN_MS
      ? "critical"
      : totalMs < 2 * HOUR_MS
        ? "soon"
        : "later";
  return { past, totalMs, days, hours, minutes, seconds, urgency };
}

/** Compact clock text: "1d 04h", "4h 05m", "12m 09s", "0s". Units are passed in so Hindi can use its own. */
export function formatCountdown(
  c: CountdownParts,
  u: { d: string; h: string; m: string; s: string } = { d: "d", h: "h", m: "m", s: "s" },
): string {
  const p2 = (n: number) => String(n).padStart(2, "0");
  if (c.days > 0) return `${c.days}${u.d} ${p2(c.hours)}${u.h}`;
  if (c.hours > 0) return `${c.hours}${u.h} ${p2(c.minutes)}${u.m}`;
  if (c.minutes > 0) return `${c.minutes}${u.m} ${p2(c.seconds)}${u.s}`;
  return `${c.seconds}${u.s}`;
}

/** Minutes-before-deadline marks at which a screen reader is told how long is left. */
export const ANNOUNCE_AT_MINUTES = [120, 60, 30, 15, 5, 1, 0];

/**
 * Returns the threshold (in minutes) crossed between two readings of remaining time, or null.
 * Announcing only on crossings keeps a ticking countdown from flooding a screen reader.
 */
export function crossedThreshold(prevMs: number, curMs: number, marks = ANNOUNCE_AT_MINUTES): number | null {
  if (curMs >= prevMs) return null;
  let hit: number | null = null;
  for (const m of marks) {
    const at = m * MIN_MS;
    if (prevMs > at && curMs <= at) hit = hit === null ? m : Math.min(hit, m);
  }
  return hit;
}
