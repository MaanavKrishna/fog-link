// Typed API client. Calls the backend; if it does not answer, serves a saved fixture from
// backend/fixtures/*.json when one exists, otherwise contract-shaped sample data. The origin of
// every response is returned so the interface can label it.
import type {
  Airport,
  AirportFog,
  ExampleTrip,
  LookupResult,
  WatchCreated,
  WatchView,
  AssessRequest,
  ExplainResult,
  FogClimatology,
  Health,
  Lang,
  Leg,
  Origin,
  PlanOption,
  Pulse,
  Rule,
  Sourced,
  SourceRef,
  TicketParseResult,
  TripAssessment,
} from "./types";
import {
  SAMPLE_RULES,
  SAMPLE_SOURCES,
  sampleAssess,
  sampleClimatology,
  sampleExplain,
  sampleFog,
  samplePlan,
  samplePulse,
  sampleParseTicket,
} from "../mocks/sample";
import { SAMPLE_AIRPORTS } from "../mocks/places";
import { exampleTrip } from "../lib/trip";

/** Offline examples: every leg's time is illustrative. */
function sampleExamples(): ExampleTrip[] {
  return (["train-flight", "two-trains"] as const).map((k) => {
    const t = exampleTrip(k);
    return { id: k, title: "", legs: t.legs, notes: [], illustrativeLegIds: t.illustrative ?? [] };
  });
}

const BASE = `${process.env.NEXT_PUBLIC_API_BASE ?? ""}/api`;
const TIMEOUT_MS = 12_000;

// Saved responses the backend captured, copied to public/fixtures by scripts/copy-fixtures.mjs.
let manifest: Promise<string[]> | null = null;
function fixtureNames(): Promise<string[]> {
  manifest ??= fetch("/fixtures/manifest.json")
    .then((r) => (r.ok ? (r.json() as Promise<string[]>) : []))
    .catch(() => []);
  return manifest;
}

async function loadFixture<T>(candidates: string[], accept?: (x: unknown) => boolean): Promise<T | null> {
  const names = await fixtureNames();
  for (const c of candidates) {
    const hits = names.filter((n) => n === c || n.startsWith(c));
    for (const h of hits) {
      try {
        const res = await fetch(`/fixtures/${encodeURIComponent(h)}.json`);
        if (!res.ok) continue;
        const data: unknown = await res.json();
        if (!accept || accept(data)) return data as T;
      } catch {
        /* unreadable fixture: skip */
      }
    }
  }
  return null;
}

/** The API refuses unknown fields, so legs are sent with contract fields only. */
const LEG_KEYS = ["id", "mode", "number", "name", "from", "to", "fromName", "toName", "scheduledDep", "scheduledArr", "classOrFare", "farePaid", "linkedToPrevious"] as const;
export function contractLeg(l: Leg): Leg {
  const out: Record<string, unknown> = {};
  for (const k of LEG_KEYS) if (l[k] !== undefined) out[k] = l[k];
  return out as unknown as Leg;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    /** The API's machine-readable detail, e.g. "bad-address" or "address-daily-limit". */
    public detail?: string,
  ) {
    super(message);
  }
}

type Listener = () => void;
const listeners = new Set<Listener>();
/** Per-endpoint origin of the latest response, for the "what is not known" line. */
export const endpointOrigins: Record<string, Origin> = {};
export function onOriginsChange(l: Listener) {
  listeners.add(l);
  return () => listeners.delete(l);
}
/** Forget earlier fallbacks, e.g. once the live service answers again. */
export function resetOrigins() {
  for (const k of Object.keys(endpointOrigins)) delete endpointOrigins[k];
  listeners.forEach((l) => l());
}
function note(endpoint: string, origin: Origin) {
  if (endpointOrigins[endpoint] === origin) return;
  endpointOrigins[endpoint] = origin;
  listeners.forEach((l) => l());
}

// ---------- a short-lived answer cache ----------
// The API has per-client rate limits, and the same question is often asked twice within a minute (a page load, a
// language flip, moving between pages). Successful answers to read-only questions are reused for a short while,
// in memory and in this tab's session storage (so they survive moving between pages). Never health, never watch.
const CACHE_MS: [RegExp, number][] = [
  [/^\/(rules|sources|airports|climatology\/)/, 30 * 60_000],
  [/^\/(examples|plan|lookup)/, 5 * 60_000],
  [/^\/(fog|pulse|trip\/assess)/, 60_000],
  // v2: station search and the record change slowly. Ticket reading is never cached: the pasted text can hold
  // names and PNR, and nothing personal may be kept in the browser.
  [/^\/v2\/(search\/|track-record|model)/, 10 * 60_000],
  [/^\/v2\/(assess|stations\/|share\/)/, 60_000],
];
/** POSTs whose answer depends only on the body, so an identical body may reuse it. */
const CACHEABLE_POST = /^\/(trip\/assess|v2\/assess)$/;
const inflight = new Map<string, Promise<unknown>>();
function ttlFor(path: string): number {
  return CACHE_MS.find(([re]) => re.test(path))?.[1] ?? 0;
}
function cacheGet(key: string, ttl: number): unknown {
  try {
    const raw = sessionStorage.getItem(key);
    if (!raw) return undefined;
    const { at, v } = JSON.parse(raw) as { at: number; v: unknown };
    return Date.now() - at < ttl ? v : undefined;
  } catch {
    return undefined;
  }
}
function cachePut(key: string, v: unknown) {
  try {
    sessionStorage.setItem(key, JSON.stringify({ at: Date.now(), v }));
  } catch {
    /* storage full or blocked: no cache, still correct */
  }
}

/** Ask the API, reusing a recent answer to the identical question when it is safe to. */
function http<T>(method: "GET" | "POST" | "DELETE", path: string, body?: unknown, headers?: Record<string, string>): Promise<T> {
  const ttl = method === "DELETE" || headers ? 0 : ttlFor(path);
  if (!ttl || (method === "POST" && !CACHEABLE_POST.test(path))) return send<T>(method, path, body, headers);
  const key = `foglink.api:${method} ${path} ${body ? JSON.stringify(body) : ""}`;
  const hit = cacheGet(key, ttl);
  if (hit !== undefined) return Promise.resolve(hit as T);
  const running = inflight.get(key);
  if (running) return running as Promise<T>;
  const p = send<T>(method, path, body, headers).then(
    (v) => {
      cachePut(key, v);
      inflight.delete(key);
      return v;
    },
    (e) => {
      inflight.delete(key);
      throw e;
    },
  );
  inflight.set(key, p);
  return p;
}

async function send<T>(method: "GET" | "POST" | "DELETE", path: string, body?: unknown, headers?: Record<string, string>): Promise<T> {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`${BASE}${path}`, {
      method,
      headers: { ...(body ? { "content-type": "application/json" } : {}), ...headers },
      // Watch tokens travel in a header or body, never in a URL that could be logged or sent as a referrer.
      referrerPolicy: "no-referrer",
      body: body ? JSON.stringify(body) : undefined,
      signal: ctl.signal,
    });
    if (res.status === 204) return undefined as T;
    const ct = res.headers.get("content-type") ?? "";
    // A success that is not JSON means something other than the API answered (a proxy page): treat as down.
    if (!ct.includes("json")) throw new ApiError(`Not JSON from ${path}`, res.ok ? 503 : res.status);
    const json = await res.json();
    if (!res.ok) throw new ApiError(json?.error ?? `HTTP ${res.status}`, res.status, typeof json?.detail === "string" ? json.detail : undefined);
    return json as T;
  } finally {
    clearTimeout(timer);
  }
}

/** True when the failure means "service not there", so a fallback is honest. A 400 is a real answer. */
function isUnavailable(e: unknown): boolean {
  if (e instanceof ApiError) return e.status === 0 || e.status === 404 || e.status >= 500;
  return true; // network error, timeout
}

async function withFallback<T>(
  endpoint: string,
  call: () => Promise<T>,
  fixture: () => Promise<T | null>,
  sample: () => T,
): Promise<Sourced<T>> {
  try {
    const data = await call();
    note(endpoint, "api");
    return { data, origin: "api" };
  } catch (e) {
    if (!isUnavailable(e)) throw e;
    const f = await fixture();
    if (f !== null) {
      note(endpoint, "fixture");
      return { data: f, origin: "fixture" };
    }
    note(endpoint, "sample");
    return { data: sample(), origin: "sample" };
  }
}

const isArray = (x: unknown) => Array.isArray(x);

export const api = {
  async health(): Promise<Health | null> {
    try {
      return await http<Health>("GET", "/health");
    } catch {
      return null;
    }
  },

  airports: () =>
    withFallback<Airport[]>("airports", () => http("GET", "/airports"), () => loadFixture(["airports"], isArray), () => SAMPLE_AIRPORTS),

  fog: (airports: string[]) =>
    withFallback<AirportFog[]>(
      "fog",
      () => http("GET", `/fog?airports=${encodeURIComponent(airports.join(","))}`),
      async () => {
        const f = await loadFixture<AirportFog[]>(["fog"], isArray);
        return f && f.some((x) => airports.includes(x.airport.iata)) ? f.filter((x) => airports.includes(x.airport.iata)) : null;
      },
      () => airports.map((a) => sampleFog(a, Date.now())),
    ),

  climatology: (icao: string) =>
    withFallback<FogClimatology>(
      "climatology",
      () => http("GET", `/climatology/${encodeURIComponent(icao)}`),
      async () => {
        const f = await loadFixture<FogClimatology | Record<string, FogClimatology>>(["climatology", "fog_climatology"]);
        if (!f) return null;
        if ("byHour" in f) return (f as FogClimatology).icao === icao ? (f as FogClimatology) : null;
        return (f as Record<string, FogClimatology>)[icao] ?? null;
      },
      () => sampleClimatology(icao),
    ),

  plan: (from: string, to: string, date: string, lang: Lang = "en") =>
    withFallback<PlanOption[]>(
      "plan",
      () => http("GET", `/plan?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}&date=${encodeURIComponent(date)}&lang=${lang}`),
      async () => {
        const f = await loadFixture<PlanOption[]>(["plan"], isArray);
        return f && f[0]?.flight.origin === from && f[0]?.flight.destination === to && f[0]?.date === date ? f : null;
      },
      () => samplePlan(from, to, date),
    ),

  assess: (req: AssessRequest, lang: Lang = "en") =>
    withFallback<TripAssessment>(
      "assess",
      () =>
        http("POST", "/trip/assess", {
          legs: req.legs.map(contractLeg),
          ...(req.transferMinutes !== undefined ? { transferMinutes: req.transferMinutes } : {}),
          ...(req.assumeDelayMinutes ? { assumeDelayMinutes: req.assumeDelayMinutes } : {}),
          lang,
        }),
      async () => {
        const f = await loadFixture<TripAssessment>(
          ["trip-assess", "trip_assess", "assess"],
          (x) => !!x && typeof x === "object" && "headline" in (x as object) && "statuses" in (x as object),
        );
        // A saved assessment only stands in for exactly the same legs.
        const same =
          f &&
          f.legs.length === req.legs.length &&
          f.legs.every((l, i) => l.number === req.legs[i]?.number && l.scheduledDep === req.legs[i]?.scheduledDep);
        return same ? f : null;
      },
      () => sampleAssess(req.legs, req.transferMinutes, Date.now()),
    ),

  parseTicket: (text: string, lang: Lang = "en") =>
    withFallback<TicketParseResult>(
      "ticket",
      () => http("POST", "/ticket/parse", { text, lang }),
      async () => null,
      () => sampleParseTicket(text, Date.now()),
    ),

  /** The server assesses the trip itself before explaining it; the local assessment only feeds the offline sample. */
  explain: (trip: { legs: Leg[]; transferMinutes?: number }, assessment: TripAssessment, lang: Lang) =>
    withFallback<ExplainResult>(
      "explain",
      () =>
        http("POST", "/explain", {
          trip: { legs: trip.legs.map(contractLeg), ...(trip.transferMinutes !== undefined ? { transferMinutes: trip.transferMinutes } : {}) },
          lang,
        }),
      async () => null,
      () => sampleExplain(assessment, lang),
    ),

  pulse: (airport: string, lang: Lang = "en") =>
    withFallback<Pulse>(
      "pulse",
      () => http("GET", `/pulse?airport=${encodeURIComponent(airport)}&lang=${lang}`),
      () => loadFixture(["pulse"], (x) => !!x && typeof x === "object" && "buckets" in (x as object)),
      () => samplePulse(airport, Date.now()),
    ),

  rules: (lang: Lang = "en") =>
    withFallback<Rule[]>("rules", () => http("GET", `/rules?lang=${lang}`), () => loadFixture(["rules"], isArray), () => SAMPLE_RULES),

  /** Ask to be emailed about this trip. Never falls back to sample data: a watch either exists or it does not. */
  watch: (body: { email: string; trip: { legs: Leg[]; transferMinutes?: number }; lang: Lang }) =>
    http<WatchCreated>("POST", "/watch", {
      email: body.email,
      trip: { legs: body.trip.legs.map(contractLeg), ...(body.trip.transferMinutes !== undefined ? { transferMinutes: body.trip.transferMinutes } : {}) },
      lang: body.lang,
    }),

  /** Double opt-in: the token from the confirmation email activates the watch. */
  watchConfirm: (id: string, token: string) => http<WatchView>("POST", `/watch/${encodeURIComponent(id)}/confirm`, { token }),
  watchStatus: (id: string, token: string) => http<WatchView>("GET", `/watch/${encodeURIComponent(id)}`, undefined, { "X-Watch-Token": token }),
  watchStop: (id: string, token: string) => http<void>("DELETE", `/watch/${encodeURIComponent(id)}`, undefined, { "X-Watch-Token": token }),

  /** Fill a leg from the published schedule (flights) or timetable (trains) for that date. */
  lookup: (q: { mode: Leg["mode"]; number: string; date: string; from?: string; to?: string }, lang: Lang = "en") => {
    const p = new URLSearchParams({ mode: q.mode, number: q.number, date: q.date, lang });
    if (q.from) p.set("from", q.from);
    if (q.to) p.set("to", q.to);
    return withFallback<LookupResult>(
      "lookup",
      () => http("GET", `/lookup?${p.toString()}`),
      async () => null,
      () => ({ found: false, legs: [], source: null, note: "Lookup is not available offline; enter the times yourself." }),
    );
  },

  /** Example trips with real scheduled flights; train legs flagged as illustrative. */
  examples: (lang: Lang = "en") =>
    withFallback<ExampleTrip[]>("examples", () => http("GET", `/examples?lang=${lang}`), () => loadFixture(["examples"], isArray), () => sampleExamples()),

  sources: () =>
    withFallback<SourceRef[]>("sources", () => http("GET", "/sources"), () => loadFixture(["sources"], isArray), () => SAMPLE_SOURCES),
};

export type { Leg };

/** The cached JSON caller, for the whole-trip endpoints in src/v2/api.ts. */
export { http as apiHttp, BASE as API_BASE };
