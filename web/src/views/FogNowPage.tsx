import { memo, useCallback, useEffect, useMemo, useState } from "react";
import type { AirportFog, FogBand, FogPoint, Freshness, Lang, Origin, Pulse, SourceRef } from "../api/types";
import { api } from "../api/client";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { fogCityHi, fogStrings } from "../i18n/pages/fog";
import { Lamps } from "../components/Lamps";
import { Empty, Failed, Loading } from "../components/State";
import { bandWord, vis, when } from "../lib/answer";
import { BAND_HEIGHT, fogRuns, variations } from "../lib/fog";
import { HOUR_MS, IST_OFFSET_MS, MIN_MS, formatIST, istHour, toMs } from "../lib/time";
import type { PageProps } from "./types";

/** Delhi first, then the North India airports the API has fog data for (checked against /api/fog; at most 10 a call). */
export const FOG_AIRPORTS = ["DEL", "LKO", "ATQ", "JAI", "VNS", "PAT", "IXC", "AYJ", "GAY", "GWL"] as const;
const SPAN_MS = 30 * HOUR_MS;
const REFRESH_MS = 5 * 60_000;

// ---------- pure helpers (tested in fog.test.ts) ----------

/** Only http(s) links are followed; anything else is shown as text. */
export function safeUrl(url: string | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.toString() : null;
  } catch {
    return null;
  }
}

/** Airports with something to show: a current reading or at least one forecast hour. */
export function withData(list: AirportFog[]): AirportFog[] {
  return list.filter((f) => f.visibilityM !== null || f.timeline.some((p) => p.visibilityM !== null));
}

/** The lowest forecast visibility in hours that start after `now` and within the span, earliest on a tie. */
export function lowestAhead(timeline: FogPoint[], now: number, span = SPAN_MS): FogPoint | null {
  let best: FogPoint | null = null;
  for (const p of [...timeline].sort((a, b) => toMs(a.time) - toMs(b.time))) {
    const t = toMs(p.time);
    if (t <= now || t > now + span || p.visibilityM === null) continue;
    if (!best || p.visibilityM < (best.visibilityM as number)) best = p;
  }
  return best;
}

/** End of the forecast: the end of its last hour. */
export function timelineEnd(timeline: FogPoint[]): number | null {
  if (timeline.length === 0) return null;
  return Math.max(...timeline.map((p) => toMs(p.time))) + HOUR_MS;
}

type Baseline = NonNullable<Pulse["baseline"]>;
/** The API's usual level for a bucket: one carried by the bucket (older answers), else the top-level one for the same
 *  IST hour. Never invented. */
export function bucketBaseline(p: Pulse, b: Pulse["buckets"][number]): Baseline | null {
  const own = (b as typeof b & { baseline?: Baseline | null }).baseline;
  if (own) return own;
  const top = p.baseline;
  return top && top.hourIST === istHour(b.start) ? top : null;
}

/** True when the counter has nothing real to show: no buckets, or every bucket empty (the logger is off). */
export function pulsePaused(p: Pulse): boolean {
  return p.buckets.length === 0 || p.buckets.every((b) => b.landings === 0 && b.takeoffs === 0);
}

// ---------- data ----------

type Load<T> = { s: "loading" } | { s: "ok"; data: T; origin: Origin } | { s: "error"; busy: boolean };

function useRefreshing<T>(load: () => Promise<{ data: T; origin: Origin }>, deps: unknown[]) {
  const [state, setState] = useState<Load<T>>({ s: "loading" });
  const [k, setK] = useState(0);
  useEffect(() => {
    let live = true;
    const run = () =>
      load().then(
        (r) => live && setState({ s: "ok", data: r.data, origin: r.origin }),
        (e) =>
          live &&
          // Keep the last good answer on screen when a refresh fails.
          setState((prev) => (prev.s === "ok" ? prev : { s: "error", busy: (e as { status?: number })?.status === 429 })),
      );
    run();
    const id = setInterval(run, REFRESH_MS);
    return () => {
      live = false;
      clearInterval(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, k]);
  const retry = useCallback(() => {
    setState({ s: "loading" });
    setK((x) => x + 1);
  }, []);
  return [state, retry] as const;
}

function cityName(f: AirportFog, lang: Lang): string {
  const c = f.airport.city;
  return lang === "hi" ? (place(c, lang) !== c ? place(c, lang) : fogCityHi[c] ?? c) : c;
}

// ---------- page ----------

export function FogNowPage({ now }: PageProps) {
  const { t: gt } = useI18n();
  const t = usePageT(fogStrings);
  const minute = Math.floor(now / MIN_MS) * MIN_MS;
  const [fog, retryFog] = useRefreshing<AirportFog[]>(() => api.fog([...FOG_AIRPORTS]), []);
  const [pulse, retryPulse] = useRefreshing<Pulse>(() => api.pulse("DEL"), []);

  const shown = useMemo(() => {
    if (fog.s !== "ok") return null;
    const list = withData(fog.data);
    const order = (f: AirportFog) => FOG_AIRPORTS.indexOf(f.airport.iata as (typeof FOG_AIRPORTS)[number]);
    list.sort((a, b) => order(a) - order(b));
    return { del: list.find((f) => f.airport.iata === "DEL") ?? null, rest: list.filter((f) => f.airport.iata !== "DEL") };
  }, [fog]);
  const credits = useMemo(() => {
    if (!shown) return [];
    const all = [shown.del, ...shown.rest].filter(Boolean) as AirportFog[];
    const seen = new Map<string, SourceRef>();
    for (const f of all) if (!seen.has(f.source.label)) seen.set(f.source.label, f.source);
    return [...seen.values()];
  }, [shown]);

  const origin = fog.s === "ok" ? fog.origin : "api";

  return (
    <main id="main" className="page fog-page" tabIndex={-1}>
      {fog.s === "loading" && (
        <>
          <h1 className="fog-title">{t("title")}</h1>
          <Loading text={t("loading")} />
        </>
      )}
      {fog.s === "error" && (
        <>
          <h1 className="fog-title">{t("title")}</h1>
          <Failed text={fog.busy ? t("busy") : t("failed")} onRetry={retryFog} />
        </>
      )}
      {shown && !shown.del && shown.rest.length === 0 && (
        <>
          <h1 className="fog-title">{t("title")}</h1>
          <Empty text={t("empty")} />
        </>
      )}
      {shown && (shown.del || shown.rest.length > 0) && (
        <>
          {shown.del ? (
            <Hero f={shown.del} at={minute} others={shown.rest.length} origin={origin} />
          ) : (
            <header className="fog-head">
              <h1 className="fog-title">{t("title")}</h1>
              {/* Delhi had no reading in this answer: say so in one line instead of leaving a gap. */}
              <p className="fog-lead">{t("noDelhi")}</p>
            </header>
          )}
          {origin !== "api" && <p className="notice">{origin === "sample" ? gt("sampleData") : gt("fixtureData")}</p>}

          {shown.del && <PulseSection state={pulse} onRetry={retryPulse} />}

          {shown.rest.length > 0 && (
            <section className="fog-others" aria-labelledby="fog-others-h">
              <h2 id="fog-others-h" className="fog-h2">
                {t("others")}
              </h2>
              <p className="fog-sub">{t("othersLead")}</p>
              <ul className="fog-list">
                {shown.rest.map((f) => (
                  <AirportRow key={f.airport.iata} f={f} at={minute} origin={origin} />
                ))}
              </ul>
            </section>
          )}

          <footer className="fog-credits">
            {credits.map((s) => {
              const url = safeUrl(s.url);
              return (
                <p key={s.label} className="meta">
                  {url ? (
                    <a href={url} target="_blank" rel="noopener noreferrer">
                      {t("credit", { label: s.label })}
                    </a>
                  ) : (
                    t("credit", { label: s.label })
                  )}
                </p>
              );
            })}
          </footer>
        </>
      )}
    </main>
  );
}

// ---------- freshness: a word, a time, a tap to the source ----------

function freshWord(fr: Freshness, origin: Origin, t: ReturnType<typeof usePageT<typeof fogStrings.en>>) {
  if (origin === "sample" || fr === "sample") return t("sample");
  if (origin === "fixture") return t("saved");
  return fr === "live" ? t("live") : t("forecast");
}

function Fresh({ f, origin }: { f: AirportFog; origin: Origin }) {
  const t = usePageT(fogStrings);
  const isLive = f.source.freshness === "live" && f.observedAt;
  const cur = f.timeline[0];
  const time = isLive ? t("measuredAt", { time: formatIST(f.observedAt as string) }) : cur ? t("forTime", { time: formatIST(cur.time) }) : "";
  const word = freshWord(isLive ? "live" : f.source.freshness, origin, t);
  const url = safeUrl(f.source.url);
  const body = (
    <>
      {isLive && origin === "api" && <span className="fog-dot" aria-hidden="true" />}
      <span className="fog-fresh-text">
        {word}
        {time ? ", " : ""}
        <span className="time">{time}</span>
      </span>
    </>
  );
  return url ? (
    <a className="fog-fresh" href={url} target="_blank" rel="noopener noreferrer" aria-label={t("sourceAria", { fresh: word, time, label: f.source.label })}>
      {body}
    </a>
  ) : (
    <span className="fog-fresh">{body}</span>
  );
}

// ---------- Delhi ----------

const Hero = memo(function Hero({ f, at, others, origin }: { f: AirportFog; at: number; others: number; origin: Origin }) {
  const { lang } = useI18n();
  const t = usePageT(fogStrings);
  const v = f.visibilityM;
  return (
    <section className="fog-hero" aria-labelledby="fog-title">
      <div className="fog-hero-scene">
        <Lamps visibilityM={v} variant="airport" at={at} className="fog-stage" />
      </div>
      <div className="fog-hero-words">
        <h1 id="fog-title" className="fog-title">
          {t("title")}
        </h1>
        <p className="fog-lead">{others === 0 ? t("lead0") : others === 1 ? t("lead1") : t("lead", { n: others })}</p>
        <p className="fog-place">{cityName(f, lang)}</p>
        <p className="fog-num">{v === null ? <span className="fog-none">{t("noReading")}</span> : vis(v, lang)}</p>
        <p className="fog-band">
          {v !== null && <span className="fog-bandword">{bandWord(f.band, lang)}</span>}
          <Fresh f={f} origin={origin} />
        </p>
        <Ribbon f={f} now={at} big />
        <p className="fog-key">{t("ribbonKey")}</p>
      </div>
    </section>
  );
});

// ---------- every other airport ----------

const AirportRow = memo(function AirportRow({ f, at, origin }: { f: AirportFog; at: number; origin: Origin }) {
  const { lang } = useI18n();
  const t = usePageT(fogStrings);
  const v = f.visibilityM;
  return (
    <li className="fog-row">
      <div className="fog-row-top">
        <Lamps visibilityM={v} variant="airport" at={at} still className="fog-mini" />
        <div className="fog-row-words">
          <h3 className="fog-row-place">{cityName(f, lang)}</h3>
          <p className="fog-row-band">
            {v !== null && <span className="fog-bandword">{bandWord(f.band, lang)}</span>}
            <Fresh f={f} origin={origin} />
          </p>
        </div>
        <p className="fog-row-num">{v === null ? <span className="fog-none">{t("noReading")}</span> : vis(v, lang)}</p>
      </div>
      <Ribbon f={f} now={at} />
    </li>
  );
});

// ---------- the next 30 hours ----------

function Ribbon({ f, now, big = false }: { f: AirportFog; now: number; big?: boolean }) {
  const { lang } = useI18n();
  const t = usePageT(fogStrings);
  const last = timelineEnd(f.timeline);
  // Draw only as far as the forecast reaches (at least 6 hours, at most 30), so the band is never mostly empty.
  const span = Math.max(6 * HOUR_MS, Math.min(SPAN_MS, last !== null && last !== undefined ? last - now : SPAN_MS));
  const end = now + span;
  const x = (ms: number) => `${(Math.max(0, Math.min(1, (ms - now) / span)) * 100).toFixed(3)}%`;
  const runs = fogRuns(f.timeline).filter((r) => r.end > now && r.start < end);
  const vars = variations(f.timeline).filter((r) => r.end > now && r.start < end);
  const low = lowestAhead(f.timeline, now);
  const firstVar = vars[0];
  // Ticks at 00, 06, 12 and 18 o'clock in India.
  const ticks: number[] = [];
  const firstHour = Math.ceil((now + IST_OFFSET_MS) / HOUR_MS) * HOUR_MS - IST_OFFSET_MS;
  for (let h = firstHour; h < end - 2 * HOUR_MS; h += HOUR_MS) if (istHour(h) % 6 === 0 && h - now > 2 * HOUR_MS) ticks.push(h);
  const word = (b: FogBand) => bandWord(b, lang);
  // Spoken runs: neighbours with the same band read as one stretch, whether observed or forecast.
  const merged = runs.reduce<{ band: FogBand; start: number; end: number }[]>((acc, r) => {
    const prev = acc[acc.length - 1];
    if (prev && prev.band === r.band && prev.end === r.start) prev.end = r.end;
    else acc.push({ band: r.band, start: r.start, end: r.end });
    return acc;
  }, []);
  const spoken = merged.map((r) => {
    const v = vars.find((w) => w.start < r.end && w.end > r.start);
    const from = formatIST(Math.max(r.start, now));
    const to = formatIST(Math.min(r.end, end));
    return v ? t("runVar", { from, to, band: word(r.band), worse: word(v.band) }) : t("runText", { from, to, band: word(r.band) });
  });

  return (
    <div className={`fog-ribbon${big ? " is-big" : ""}`}>
      <p className="sr-only">
        {t("ribbonLabel")}: {spoken.join("; ")}.
      </p>
      <div className="fog-track" aria-hidden="true">
        {last !== null && last < end && <span className="fog-gap" style={{ left: x(last), right: 0 }} />}
        {runs.map((r) => (
          <span
            key={r.start}
            className="fog-run"
            data-band={r.band}
            style={{ left: x(r.start), width: `calc(${x(r.end)} - ${x(r.start)})`, transform: `scaleY(${BAND_HEIGHT[r.band]})` }}
          />
        ))}
        {vars.map((v) => (
          <span
            key={`v${v.start}`}
            className="fog-var"
            style={{ left: x(v.start), width: `calc(${x(v.end)} - ${x(v.start)})`, height: `${BAND_HEIGHT[v.band] * 100}%` }}
          />
        ))}
        <span className="fog-now" />
        {big && last !== null && last < end - 3 * HOUR_MS && (
          <span className="fog-gap-word" style={{ left: x(last) }}>
            {t("noForecast")}
          </span>
        )}
      </div>
      <div className="fog-ticks" aria-hidden="true">
        <span className="fog-tick is-now">{t("now")}</span>
        {ticks.map((h) => (
          <span key={h} className="fog-tick time" style={{ left: x(h) }}>
            {formatIST(h)}
          </span>
        ))}
      </div>
      <p className="fog-ahead">
        {low && low.visibilityM !== null && <span>{t("lowestAhead", { vis: vis(low.visibilityM, lang), time: when(toMs(low.time), now, lang) })} </span>}
        {firstVar && <span>{t("worseAtTimes", { band: word(firstVar.band), time: when(firstVar.start, now, lang) })} </span>}
        {last !== null && last < end && <span>{t("forecastUntil", { time: when(last, now, lang) })}</span>}
      </p>
    </div>
  );
}

// ---------- landings at Delhi ----------

/** The pulse source as the API labels it (GET /api/pulse, source), for when the counter itself does not answer. */
const ADSB = { label: "Aircraft positions: adsb.fi (https://adsb.fi)", url: "https://adsb.fi" };

function PulseSection({ state, onRetry }: { state: Load<Pulse>; onRetry: () => void }) {
  const { t: gt } = useI18n();
  const t = usePageT(fogStrings);
  const p = state.s === "ok" ? state.data : null;
  const paused = p ? pulsePaused(p) : false;
  const url = p ? safeUrl(p.source.url) : null;
  const max = p ? Math.max(1, ...p.buckets.map((b) => Math.max(b.landings, bucketBaseline(p, b)?.landingsPer15 ?? 0))) : 1;
  const total = p ? p.buckets.reduce((s, b) => s + b.landings, 0) : 0;
  const lastB = p?.buckets[p.buckets.length - 1];
  const lastBase = p && lastB ? bucketBaseline(p, lastB) : null;
  const asOf = p?.source.asOf ? formatIST(p.source.asOf) : null;
  // Counts mean little without "usual" to compare against, so they show only once the API has a baseline.
  const anyBase = p ? p.buckets.some((b) => bucketBaseline(p, b) !== null) : false;
  const credit = (
    <p className="meta fog-pulse-credit">
      {url && p ? (
        <a href={url} target="_blank" rel="noopener noreferrer">
          {p.source.label}
        </a>
      ) : (
        // Shown even when the counter failed: the API's own credit line for where the counts come from.
        <a href={ADSB.url} target="_blank" rel="noopener noreferrer">
          {ADSB.label}
        </a>
      )}
    </p>
  );

  return (
    <section className="fog-pulse" aria-labelledby="fog-pulse-h">
      <h2 id="fog-pulse-h" className="fog-h2">
        {t("pulseTitle")}
      </h2>
      {state.s === "loading" && <Loading text={t("pulseLoading")} />}
      {state.s === "error" && (
        <>
          <Failed text={state.busy ? t("busy") : t("pulseFailed")} onRetry={onRetry} />
          {credit}
        </>
      )}
      {p && paused && (
        <>
          <Empty text={t("pulsePaused")} />
          <p className="note">{t("pulsePausedMore")}</p>
          {credit}
        </>
      )}
      {p && !paused && !anyBase && (
        <>
          <Empty text={t("pulseNoBase")} />
          {credit}
        </>
      )}
      {p && !paused && anyBase && lastB && (
        <>
          {state.s === "ok" && state.origin !== "api" && <p className="notice">{state.origin === "sample" ? gt("sampleData") : gt("fixtureData")}</p>}
          <p className="fog-pulse-total">
            {total === 1 ? t("pulseTotal1") : t("pulseTotal", { n: total })} {t("pulseLast", { n: lastB.landings })}
          </p>
          <ol className="fog-bars">
            {p.buckets.map((b) => {
              const base = bucketBaseline(p, b);
              return (
                <li key={b.start} className="fog-bar">
                  <span className="sr-only">
                    {base
                      ? t("pulseBarUsual", { time: formatIST(b.start), n: b.landings, u: base.landingsPer15 })
                      : t("pulseBar", { time: formatIST(b.start), n: b.landings })}
                  </span>
                  <span className="fog-bar-n time" aria-hidden="true">
                    {b.landings}
                  </span>
                  <span className="fog-bar-col" aria-hidden="true">
                    <span className="fog-bar-fill" style={{ transform: `scaleY(${b.landings / max})` }} />
                    {base && <span className="fog-bar-usual" style={{ bottom: `${(base.landingsPer15 / max) * 100}%` }} />}
                  </span>
                  <span className="fog-bar-t time" aria-hidden="true">
                    {formatIST(b.start)}
                  </span>
                </li>
              );
            })}
          </ol>
          <p className="note">
            {lastBase ? `${t("pulseUsual", { n: lastBase.landingsPer15 })} ${t("usualKey")}.` : t("pulseNoUsual")}
            {p.holding > 0 ? ` ${p.holding === 1 ? t("pulseHolding1") : t("pulseHolding", { n: p.holding })}` : ""}
          </p>
          {p.note && <p className="note">{p.note}</p>}
          <p className="meta fog-pulse-credit">
            {url ? (
              <a href={url} target="_blank" rel="noopener noreferrer" aria-label={t("sourceAria", { fresh: freshWord(p.freshness, state.s === "ok" ? state.origin : "api", t), time: asOf ?? "", label: p.source.label })}>
                {freshWord(p.freshness, state.s === "ok" ? state.origin : "api", t)} {asOf && <span className="time">{asOf}</span>} · {p.source.label}
              </a>
            ) : (
              p.source.label
            )}
          </p>
        </>
      )}
    </section>
  );
}
