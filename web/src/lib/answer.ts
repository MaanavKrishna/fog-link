// The on-screen answer, composed from the API's structured fields (verdict, buffer, needed minutes, delay
// thresholds, forecast points). The API's own sentences stay in the "Why" sheet. Plain code decides nothing
// here: the verdict always comes from the API, or from the API's thresholds while the what-if slider moves.
import type { AirportFog, Connection, FogBand, FogPoint, Lang, Leg, TripAssessment, Verdict } from "../api/types";
import { makeT, place } from "../i18n/i18n";
import { airportFor, placeName } from "../mocks/places";
import { HOUR_MS, MIN_MS, formatIST, istDate, toMs } from "./time";
import { whatIf } from "./whatif";

// ---------- words for numbers ----------

/** "30 minutes", "1 hour 10 minutes" (long) or "30 min", "1 h 10 min" (short), in the active language. */
export function dur(minutes: number, lang: Lang, short = false): string {
  const t = makeT(lang);
  const m = Math.max(0, Math.round(Math.abs(minutes)));
  const h = Math.floor(m / 60);
  const r = m % 60;
  if (short) {
    if (h === 0) return t("durShortMin", { m: r });
    return r === 0 ? t("durShortH", { h }) : t("durShortHM", { h, m: r });
  }
  const mins = r === 1 ? t("durMin1") : t("durMin", { m: r });
  if (h === 0) return mins;
  const hours = h === 1 ? t("durHour", { h }) : t("durHours", { h });
  return r === 0 ? hours : `${hours} ${mins}`;
}

/** "600 m", "2.2 km", rounded the way people say distances. */
export function vis(metres: number, lang: Lang): string {
  const t = makeT(lang);
  if (metres >= 1000) {
    const km = Math.round(metres / 100) / 10;
    return t("km", { n: km.toLocaleString("en-IN", { maximumFractionDigits: 1 }) });
  }
  const r = metres < 100 ? Math.round(metres / 10) * 10 : Math.round(metres / 50) * 50;
  return t("m", { n: r.toLocaleString("en-IN") });
}

export function bandWord(b: FogBand, lang: Lang): string {
  const t = makeT(lang);
  return t(b === "clear" ? "bandClear" : b === "mist" ? "bandMist" : b === "fog" ? "bandFog" : "bandDense");
}

/** Display name of a station or airport code in the active language. */
export function stopName(code: string, given: string | undefined, lang: Lang): string {
  return place(given ?? placeName(code) ?? code, lang);
}

/** "07:30" when it is today in India, otherwise "Sat 07:30", so a deadline a day away is never misread. */
export function when(at: number, now: number, lang: Lang): string {
  const time = formatIST(at);
  if (istDate(at) === istDate(now)) return time;
  const day = new Intl.DateTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", { weekday: "short", timeZone: "Asia/Kolkata" }).format(new Date(at));
  return `${day} ${time}`;
}

// ---------- fog at a place and time ----------

export interface FogAt {
  airport: AirportFog;
  point: FogPoint;
}

/** The forecast or observation covering instant `t` at a station or airport (stations use the nearest airport). */
export function fogAt(fog: AirportFog[], code: string, t: number): FogAt | null {
  const ap = fog.find((f) => f.airport.iata === code) ?? fog.find((f) => f.airport.iata === airportFor(code));
  if (!ap) return null;
  const pts = [...ap.timeline].sort((a, b) => toMs(a.time) - toMs(b.time));
  for (let i = pts.length - 1; i >= 0; i--) {
    const start = toMs(pts[i].time);
    const end = i + 1 < pts.length ? toMs(pts[i + 1].time) : start + HOUR_MS;
    if (t >= start && t < end) return { airport: ap, point: pts[i] };
  }
  return null;
}

// ---------- what-if ----------

/** The connection the slider moves: the first one in the trip. */
export function mainConnection(a: TripAssessment): Connection | undefined {
  return a.connections[0];
}

/** Minutes the leg into the first change is already expected late against its schedule (0 when on time or unknown). */
export function liveLateMinutes(a: TripAssessment): number {
  const main = mainConnection(a);
  const leg = main && a.legs.find((l) => l.id === main.fromLegId);
  const s = leg && a.statuses.find((x) => x.legId === leg.id);
  if (!leg || !s?.expectedArr) return 0;
  return Math.max(0, Math.round((toMs(s.expectedArr) - toMs(leg.scheduledArr)) / MIN_MS));
}

/** Connections and the delayed leg's arrival as they would be with `delay` minutes on the main connection. */
export function applyWhatIf(a: TripAssessment, delay: number) {
  const main = mainConnection(a);
  const liveLate = liveLateMinutes(a);
  const connections = a.connections.map((c) => {
    if (c !== main || delay === 0) return c;
    // The slider counts minutes late against the SCHEDULE (as the API's thresholds do), but the API's buffer is
    // measured from the expected arrival: put back any live delay first so it is not counted twice.
    const onSchedule = c.bufferMinutes === null ? c : { ...c, bufferMinutes: c.bufferMinutes + liveLate };
    const w = whatIf(onSchedule, delay, a.assumptions);
    return { ...c, verdict: w.verdict, bufferMinutes: w.bufferMinutes };
  });
  const arrivalOf = (leg: Leg) => {
    const s = a.statuses.find((x) => x.legId === leg.id);
    if (main && leg.id === main.fromLegId && delay > 0) return toMs(leg.scheduledArr) + delay * MIN_MS;
    return toMs(s?.expectedArr ?? leg.scheduledArr);
  };
  const departureOf = (leg: Leg) => toMs(a.statuses.find((x) => x.legId === leg.id)?.expectedDep ?? leg.scheduledDep);
  return { connections, arrivalOf, departureOf };
}

const ORDER: Verdict[] = ["risky", "tight", "unknown", "safe"];
export const worst = (vs: Verdict[]): Verdict => [...vs].sort((x, y) => ORDER.indexOf(x) - ORDER.indexOf(y))[0] ?? "unknown";

// ---------- the answer ----------

export interface Focus {
  /** Station or airport code shown in the scene. */
  code: string;
  name: string;
  at: number;
  fog: FogAt | null;
  variant: "station" | "airport";
}

export interface Answer {
  verdict: Verdict;
  title: string;
  detail: string;
  focus: Focus;
}

export function composeAnswer(a: TripAssessment, delay: number, lang: Lang): Answer {
  const t = makeT(lang);
  const { connections, arrivalOf, departureOf } = applyWhatIf(a, delay);
  const leg = (id: string) => a.legs.find((l) => l.id === id);
  const modeWord = (l?: Leg) => t(l?.mode === "flight" ? "wordFlight" : "wordTrain");

  if (connections.length === 0) {
    const first = [...a.legs].sort((x, y) => toMs(x.scheduledDep) - toMs(y.scheduledDep))[0];
    const at = departureOf(first);
    const name = stopName(first.from, first.fromName, lang);
    const f = fogAt(a.fog, first.from, at);
    const focus: Focus = { code: first.from, name, at, fog: f, variant: first.mode === "flight" ? "airport" : "station" };
    if (!f || f.point.visibilityM === null) {
      return { verdict: a.headline.verdict, title: t("ansOneNone"), detail: t("ansOneDetailNone", { place: name, time: formatIST(at) }), focus };
    }
    const b = f.point.band;
    const title = t(b === "clear" ? "ansOneClear" : b === "mist" ? "ansOneMist" : b === "fog" ? "ansOneFog" : "ansOneDense");
    return { verdict: a.headline.verdict, title, detail: t("ansOneDetail", { place: name, time: formatIST(at), vis: vis(f.point.visibilityM, lang) }), focus };
  }

  // The connection that decides the answer: the worst one once the what-if delay is applied.
  const c = [...connections].sort((x, y) => ORDER.indexOf(x.verdict) - ORDER.indexOf(y.verdict))[0];
  const from = leg(c.fromLegId);
  const to = leg(c.toLegId);
  const arrAt = from ? arrivalOf(from) : Date.now();
  const code = from?.to ?? to?.from ?? "";
  const name = stopName(code, from?.toName, lang);
  const focus: Focus = {
    code,
    name,
    at: arrAt,
    fog: fogAt(a.fog, code, arrAt),
    // The scene is the place you arrive at: a platform when the train brings you in, a runway when a flight does.
    variant: from?.mode === "train" ? "station" : "airport",
  };
  const isMain = c === connections[0];
  const th = isMain ? a.connections[0].delayThresholds : c.delayThresholds;
  const spare = c.bufferMinutes === null ? null : c.bufferMinutes - c.neededMinutes;
  const vars = { place: name, first: modeWord(from), next: modeWord(to) };

  switch (c.verdict) {
    case "safe": {
      const slack = th && isMain ? th.tightAtMinutes - Math.max(delay, liveLateMinutes(a)) : null;
      return {
        verdict: "safe",
        title: t("ansSafe"),
        detail:
          spare === null
            ? ""
            : slack !== null && slack > 0
              ? t("ansSafeDetail", { ...vars, spare: dur(spare, lang), slack: dur(slack, lang) })
              : t("ansSafeDetailNoSlack", { ...vars, spare: dur(spare, lang) }),
        focus,
      };
    }
    case "tight":
      return {
        verdict: "tight",
        title: t("ansTight"),
        detail:
          spare === null
            ? ""
            : th && th.riskyAtMinutes > delay
              ? t("ansTightDetail", { ...vars, spare: dur(spare, lang), risky: dur(th.riskyAtMinutes, lang) })
              : t("ansTightDetailNoTh", { ...vars, spare: dur(spare, lang) }),
        focus,
      };
    case "risky":
      return {
        verdict: "risky",
        title: t("ansRisky", vars),
        detail:
          spare !== null && spare < 0
            ? t("ansRiskyDetail", { ...vars, arr: formatIST(arrAt), short: dur(-spare, lang), need: dur(c.neededMinutes, lang) })
            : t("ansRiskyDetailNoMath", vars),
        focus,
      };
    default:
      return { verdict: "unknown", title: t("ansUnknown"), detail: t("ansUnknownDetail", vars), focus };
  }
}
