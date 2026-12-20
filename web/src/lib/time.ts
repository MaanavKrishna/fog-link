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
