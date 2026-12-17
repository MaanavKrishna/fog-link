import type { Leg, PlanOption } from "../api/types";
import { HOUR_MS, addDays, istDate, istHour, istIso } from "./time";
import { PLACE_NAMES, placeName } from "../mocks/places";

export interface SavedTrip {
  legs: Leg[];
  transferMinutes?: number;
  /** Set for the built-in examples, so the interface labels the trip as an example. */
  example?: "train-flight" | "two-trains";
  /** Leg ids whose times are illustrative (not from a timetable or schedule), shown with an "example time" mark. */
  illustrative?: string[];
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
      illustrative: ["ex1-train", "ex1-flight"],
      legs: [
        leg("ex1-train", "train", "12230", "LKO", "NDLS", istIso(d0, "22:00"), istIso(d1, "07:05"), { classOrFare: "3A" }),
        leg("ex1-flight", "flight", "6E 2135", "DEL", "BLR", istIso(d1, "10:20"), istIso(d1, "13:10")),
      ],
    };
  }
  return {
    example: kind,
    illustrative: ["ex2-train-a", "ex2-train-b"],
    legs: [
      leg("ex2-train-a", "train", "12230", "LKO", "NDLS", istIso(d0, "22:00"), istIso(d1, "07:05"), { classOrFare: "3A" }),
      leg("ex2-train-b", "train", "12013", "NDLS", "ASR", istIso(d1, "08:30"), istIso(d1, "14:35"), { classOrFare: "CC", linkedToPrevious: false }),
    ],
  };
}

/**
 * Replace the example's flight with a real scheduled flight from the plan: the earliest one that leaves at
 * least three hours after the train's arrival, so the connection is plausible. Returns the trip unchanged if
 * no option fits.
 */
export function withScheduledFlight(trip: SavedTrip, options: PlanOption[]): SavedTrip {
  const train = trip.legs.find((l) => l.mode === "train");
  const flightLeg = trip.legs.find((l) => l.mode === "flight");
  if (!train || !flightLeg) return trip;
  const earliest = Date.parse(train.scheduledArr) + 3 * HOUR_MS;
  const pick = options
    .map((o) => ({ o, dep: Date.parse(istIso(o.date, o.flight.depIST)) }))
    .filter((x) => x.dep >= earliest && x.dep <= earliest + 4 * HOUR_MS)
    .sort((a, b) => a.dep - b.dep)[0]?.o;
  if (!pick) return trip;
  const arrDate = pick.flight.arrIST < pick.flight.depIST ? addDays(pick.date, 1) : pick.date;
  const real: Leg = {
    ...flightLeg,
    number: pick.flight.flightNo,
    name: pick.flight.airlineName,
    from: pick.flight.origin,
    to: pick.flight.destination,
    scheduledDep: istIso(pick.date, pick.flight.depIST),
    scheduledArr: istIso(arrDate, pick.flight.arrIST),
  };
  return {
    ...trip,
    legs: trip.legs.map((l) => (l.id === flightLeg.id ? real : l)),
    illustrative: (trip.illustrative ?? []).filter((id) => id !== flightLeg.id),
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
  const x = trip.illustrative?.length ? trip.legs.flatMap((l, i) => (trip.illustrative!.includes(l.id) ? [i] : [])) : undefined;
  return b64urlEncode(JSON.stringify({ v: 1, l: packed, t: trip.transferMinutes, e: trip.example, x }));
}

/** Longest share code accepted. Six legs pack to well under this; anything longer is not ours. */
export const MAX_CODE_LENGTH = 1500;
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:\d{2})$/;
const NUMBER = /^[A-Za-z0-9][A-Za-z0-9 -]{0,9}$/;
const CODE = /^[A-Za-z]{2,5}$/;
const EXAMPLES = ["train-flight", "two-trains"] as const;

/**
 * Decode a share code. The code is hostile input (it arrives in a URL), so every field is checked against a
 * strict shape and anything unexpected rejects the whole code.
 */
export function decodeTrip(s: string): SavedTrip | null {
  if (typeof s !== "string" || s.length === 0 || s.length > MAX_CODE_LENGTH || !/^[A-Za-z0-9_-]+$/.test(s)) return null;
  try {
    const o: unknown = JSON.parse(b64urlDecode(s));
    if (!o || typeof o !== "object") return null;
    const { v, l, t, e, x } = o as Record<string, unknown>;
    if (v !== 1 || !Array.isArray(l) || l.length === 0 || l.length > 6) return null;
    const legs: Leg[] = l.map((row, i) => {
      if (!Array.isArray(row) || row.length !== 7) throw new Error("bad leg");
      const [mode, number, from, to, dep, arr, linked] = row as unknown[];
      if (mode !== "train" && mode !== "flight") throw new Error("bad mode");
      if (typeof number !== "string" || !NUMBER.test(number)) throw new Error("bad number");
      if (typeof from !== "string" || !CODE.test(from) || typeof to !== "string" || !CODE.test(to)) throw new Error("bad code");
      if (typeof dep !== "string" || typeof arr !== "string" || !ISO.test(dep) || !ISO.test(arr)) throw new Error("bad time");
      if (Number.isNaN(Date.parse(dep)) || Number.isNaN(Date.parse(arr)) || Date.parse(arr) < Date.parse(dep)) throw new Error("bad time");
      if (linked !== 0 && linked !== 1) throw new Error("bad flag");
      const f = from.toUpperCase();
      const tt = to.toUpperCase();
      return {
        id: `s${i + 1}-${number.replace(/\W/g, "")}`,
        mode,
        number: number.toUpperCase(),
        from: f,
        to: tt,
        fromName: placeName(f),
        toName: placeName(tt),
        scheduledDep: dep,
        scheduledArr: arr,
        linkedToPrevious: linked === 1 || undefined,
      };
    });
    if (t !== undefined && (typeof t !== "number" || !Number.isInteger(t) || t < 0 || t > 720)) return null;
    if (e !== undefined && !EXAMPLES.includes(e as (typeof EXAMPLES)[number])) return null;
    if (x !== undefined && (!Array.isArray(x) || x.some((n) => !Number.isInteger(n) || n < 0 || n >= legs.length))) return null;
    return {
      legs,
      transferMinutes: t as number | undefined,
      example: e as SavedTrip["example"],
      illustrative: (x as number[] | undefined)?.map((n) => legs[n].id),
    };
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
