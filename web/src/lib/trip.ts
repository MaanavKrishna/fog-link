import type { Leg } from "../api/types";
import { HOUR_MS, addDays, istDate, istHour, istIso } from "./time";
import { PLACE_NAMES, placeName } from "../mocks/places";

export interface SavedTrip {
  legs: Leg[];
  transferMinutes?: number;
  /** Set for the built-in examples, so the interface can say the timings are illustrative. */
  example?: "train-flight" | "two-trains";
}

/**
 * Example trips for first-time visitors. Times are illustrative, not taken from a timetable, and are
 * labelled as such on screen. They start tonight (or tomorrow night after 20:00) so countdowns run.
 */
export function exampleTrip(kind: "train-flight" | "two-trains", now = Date.now()): SavedTrip {
  const today = istDate(now);
  const d0 = istHour(now) >= 20 ? addDays(today, 1) : today;
  const d1 = addDays(d0, 1);
  const leg = (id: string, mode: Leg["mode"], number: string, from: string, to: string, dep: string, arr: string, extra: Partial<Leg> = {}): Leg => ({
    id,
    mode,
    number,
    from,
    to,
    fromName: PLACE_NAMES[from],
    toName: PLACE_NAMES[to],
    scheduledDep: dep,
    scheduledArr: arr,
    ...extra,
  });
  if (kind === "train-flight") {
    return {
      example: kind,
      legs: [
        leg("ex1-train", "train", "12230", "LKO", "NDLS", istIso(d0, "22:00"), istIso(d1, "07:05"), { classOrFare: "3A" }),
        leg("ex1-flight", "flight", "6E 2135", "DEL", "BLR", istIso(d1, "10:20"), istIso(d1, "13:10")),
      ],
    };
  }
  return {
    example: kind,
    legs: [
      leg("ex2-train-a", "train", "12230", "LKO", "NDLS", istIso(d0, "22:00"), istIso(d1, "07:05"), { classOrFare: "3A" }),
      leg("ex2-train-b", "train", "12013", "NDLS", "ASR", istIso(d1, "08:30"), istIso(d1, "14:35"), { classOrFare: "CC", linkedToPrevious: false }),
    ],
  };
}

// ---------- share link: the trip is encoded in the URL fragment, never sent to a server ----------

function b64urlEncode(s: string): string {
  const bytes = new TextEncoder().encode(s);
  let bin = "";
  bytes.forEach((b) => (bin += String.fromCharCode(b)));
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function b64urlDecode(s: string): string {
  const pad = s.length % 4 ? "=".repeat(4 - (s.length % 4)) : "";
  const bin = atob(s.replace(/-/g, "+").replace(/_/g, "/") + pad);
  return new TextDecoder().decode(Uint8Array.from(bin, (c) => c.charCodeAt(0)));
}

/** Compact form: only the fields needed to re-run the assessment. No fares or names of people. */
type Packed = [Leg["mode"], string, string, string, string, string, 0 | 1][];

export function encodeTrip(trip: SavedTrip): string {
  const packed: Packed = trip.legs.map((l) => [l.mode, l.number, l.from, l.to, l.scheduledDep, l.scheduledArr, l.linkedToPrevious ? 1 : 0]);
  return b64urlEncode(JSON.stringify({ v: 1, l: packed, t: trip.transferMinutes, e: trip.example }));
}

export function decodeTrip(s: string): SavedTrip | null {
  try {
    const o = JSON.parse(b64urlDecode(s));
    if (o?.v !== 1 || !Array.isArray(o.l)) return null;
    const legs: Leg[] = (o.l as Packed).map(([mode, number, from, to, dep, arr, linked], i) => {
      if ((mode !== "train" && mode !== "flight") || [number, from, to, dep, arr].some((x) => typeof x !== "string")) throw new Error("bad leg");
      if (Number.isNaN(Date.parse(dep)) || Number.isNaN(Date.parse(arr))) throw new Error("bad time");
      const f = from.slice(0, 5).toUpperCase();
      const tt = to.slice(0, 5).toUpperCase();
      return {
        id: `s${i + 1}-${number.replace(/\W/g, "")}`,
        mode,
        number: number.slice(0, 12),
        from: f,
        to: tt,
        fromName: placeName(f),
        toName: placeName(tt),
        scheduledDep: dep,
        scheduledArr: arr,
        linkedToPrevious: linked === 1 || undefined,
      };
    });
    if (legs.length === 0 || legs.length > 6) return null;
    return { legs, transferMinutes: typeof o.t === "number" ? o.t : undefined, example: o.e };
  } catch {
    return null;
  }
}

/** Read-only link. The trip sits in the path so the server can describe it in the link preview. */
export function shareUrl(trip: SavedTrip, origin = window.location.origin): string {
  return `${origin}/t/${encodeTrip(trip)}`;
}

export function tripFromHash(hash: string): SavedTrip | null {
  const m = hash.match(/trip=([A-Za-z0-9_-]+)/);
  return m ? decodeTrip(m[1]) : null;
}

// ---------- local storage ----------

const KEY = "foglink.trip.v1";

export function loadSavedTrip(): SavedTrip | null {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? decodeTrip(raw) : null;
  } catch {
    return null;
  }
}

export function saveTrip(trip: SavedTrip | null) {
  try {
    if (trip) localStorage.setItem(KEY, encodeTrip(trip));
    else localStorage.removeItem(KEY);
  } catch {
    /* storage full or blocked: the trip still works for this visit */
  }
}

export function legSpan(l: Leg) {
  return { start: Date.parse(l.scheduledDep), end: Date.parse(l.scheduledArr) };
}

export const HOURS = HOUR_MS;
