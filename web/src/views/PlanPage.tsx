import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Airport, FogClimatology, Lang, Leg, Origin, PlanOption } from "../api/types";
import { ApiError, api } from "../api/client";
import { useI18n, place } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { planPlacesHi, planStrings } from "../i18n/pages/plan";
import { Lamps } from "../components/Lamps";
import { Failed, Loading } from "../components/State";
import { bandWord } from "../lib/answer";
import { useElementWidth } from "../lib/hooks";
import { addDays, istDate, istIso, toMs } from "../lib/time";
import type { PageProps } from "./types";

// ---------- pure helpers (unit-tested in plan.test.ts) ----------

/** How often, said the way people say it. Built only from the API's own percentage; never rounds a non-zero
 *  share down to "never", and says "rarely" only under 0.5 %. */
export type Odds =
  | { kind: "never" }
  | { kind: "rare" }
  | { kind: "in"; n: number; of: number }
  | { kind: "almost" }
  | { kind: "always" };

const ONE_IN = [10, 20, 50, 100, 200];

export function fogOdds(pct: number): Odds {
  if (!(pct > 0)) return { kind: "never" };
  if (pct < 0.5) return { kind: "rare" };
  if (pct >= 100) return { kind: "always" };
  if (pct >= 95) return { kind: "almost" };
  if (pct >= 10) return { kind: "in", n: Math.min(9, Math.max(1, Math.round(pct / 10))), of: 10 };
  // Under one in ten: "once in N", N the nearest of 10, 20, 50, 100, 200 on a log scale.
  const target = 100 / pct;
  let best = ONE_IN[0];
  for (const d of ONE_IN) if (Math.abs(Math.log(d / target)) < Math.abs(Math.log(best / target))) best = d;
  return { kind: "in", n: 1, of: best };
}

/** "2026-01/2026-02" as "Jan and Feb 2026" (or Hindi month names). */
export function monthsLabel(m: string, lang: Lang): string {
  const ms = [...m.matchAll(/(\d{4})-(\d{2})/g)].map((x) => ({ y: x[1], mo: x[2] }));
  if (ms.length === 0) return m;
  const name = (mo: string, y: string) =>
    new Intl.DateTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", { month: "short", timeZone: "UTC" }).format(new Date(`${y}-${mo}-15T00:00:00Z`));
  const and = lang === "hi" ? " और " : " and ";
  if (ms.every((x) => x.y === ms[0].y)) return `${ms.map((x) => name(x.mo, x.y)).join(and)} ${ms[0].y}`;
  return ms.map((x) => `${name(x.mo, x.y)} ${x.y}`).join(and);
}

/** A plan option as a contract Leg for the trip. Arrives the next day when the arrival clock is before departure. */
export function planLeg(o: PlanOption, names?: { from?: string; to?: string }): Leg {
  const arrDate = o.flight.arrIST < o.flight.depIST ? addDays(o.date, 1) : o.date;
  const leg: Leg = {
    id: `plan-${o.flight.flightNo.replace(/\s+/g, "")}`,
    mode: "flight",
    number: o.flight.flightNo,
    name: o.flight.airlineName,
    from: o.flight.origin,
    to: o.flight.destination,
    scheduledDep: istIso(o.date, o.flight.depIST),
    scheduledArr: istIso(arrDate, o.flight.arrIST),
  };
  if (names?.from) leg.fromName = names.from;
  if (names?.to) leg.toName = names.to;
  return leg;
}

/** The API's ranking, read as it is: its first three, and its "avoid" (or, without one, its last) as the worst. */
export function namedFlights(options: PlanOption[]): { safest: PlanOption[]; worst: PlanOption | null } {
  const byRank = [...options].sort((a, b) => a.rank - b.rank);
  const safest = byRank.slice(0, 3);
  const avoid = byRank.find((o) => o.tag === "avoid");
  const last = byRank.length > 3 ? byRank[byRank.length - 1] : null;
  return { safest, worst: avoid && !safest.includes(avoid) ? avoid : last };
}

/** Lift dots that would overlap into rows above, so every flight at a busy hour stays visible and tappable. */
export function stackLevels(xs: number[], minGap: number): number[] {
  const lastX: number[] = [];
  return xs.map((x) => {
    let lvl = 0;
    while (lastX[lvl] !== undefined && x - lastX[lvl] < minGap) lvl++;
    lastX[lvl] = x;
    return lvl;
  });
}

export const minutesOf = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));

// ---------- data ----------

const FROM = ["DEL", "LKO", "JAI", "ATQ", "VNS", "PAT", "CCU", "GAU"];
const TO = ["BLR", "BOM", "HYD", "MAA", "CCU", "PNQ", "GOI", "COK", "AMD", "DEL", "LKO", "GAU"];
const FALLBACK_ICAO: Record<string, string> = { DEL: "VIDP" };

// One request per route, day and language for five minutes: switching days back and forth, or a second render, does
// not spend the service's per-minute allowance again. A retry always asks afresh.
const planCache = new Map<string, { at: number; p: Promise<{ data: PlanOption[]; origin: Origin }> }>();
function cachedPlan(from: string, to: string, date: string, lang: Lang, fresh: boolean) {
  const key = `${from}|${to}|${date}|${lang}`;
  const hit = planCache.get(key);
  if (!fresh && hit && Date.now() - hit.at < 5 * 60_000) return hit.p;
  const p = api.plan(from, to, date, lang);
  planCache.set(key, { at: Date.now(), p });
  // Never keep a failure, or a stand-in answer, as the answer for later.
  p.then((r) => r.origin !== "api" && planCache.delete(key), () => planCache.delete(key));
  return p;
}

type Load<T> = { s: "loading" } | { s: "ok"; data: T; origin: Origin } | { s: "error"; busy: boolean };

function useLoad<T>(fn: ((fresh: boolean) => Promise<{ data: T; origin: Origin }>) | null, deps: unknown[]): [Load<T>, () => void] {
  const [state, setState] = useState<Load<T>>({ s: "loading" });
  const [tick, setTick] = useState(0);
  const seq = useRef(0);
  const lastTick = useRef(0);
  useEffect(() => {
    if (!fn) return;
    const id = ++seq.current;
    setState({ s: "loading" });
    const fresh = tick !== lastTick.current;
    lastTick.current = tick;
    fn(fresh).then(
      (r) => id === seq.current && setState({ s: "ok", data: r.data, origin: r.origin }),
      (e: unknown) => id === seq.current && setState({ s: "error", busy: e instanceof ApiError && e.status === 429 }),
    );
  }, [...deps, tick]); // eslint-disable-line react-hooks/exhaustive-deps
  return [state, useCallback(() => setTick((n) => n + 1), [])];
}

type Kind = "safe" | "worst" | "other";

// ---------- page ----------

export function PlanPage({ now, onUseFlight }: PageProps) {
  const { t: tApp, lang } = useI18n();
  const t = usePageT(planStrings);
  const today = istDate(now);
  const [from, setFrom] = useState("DEL");
  const [to, setTo] = useState("BLR");
  const [offset, setOffset] = useState(1);
  const date = addDays(today, offset);
  const same = from === to;

  const [airports] = useLoad<Airport[]>(() => api.airports(), []);
  // Not re-asked on a language flip: the API's few sentences keep the language they were written in (marked below).
  const planLang = useRef(lang);
  const [plan, retryPlan] = useLoad<PlanOption[]>(same ? null : (fresh) => cachedPlan(from, to, date, planLang.current, fresh), [from, to, date, same]);
  const icao = airports.s === "ok" ? (airports.data.find((a) => a.iata === from)?.icao ?? null) : airports.s === "error" ? (FALLBACK_ICAO[from] ?? null) : null;
  const [clim] = useLoad<FogClimatology>(icao ? () => api.climatology(icao) : null, [icao]);

  const cityOf = useCallback(
    (code: string) => {
      const c = airports.s === "ok" ? airports.data.find((a) => a.iata === code)?.city : undefined;
      if (lang === "hi" && c && Object.hasOwn(planPlacesHi, c)) return planPlacesHi[c];
      return place(c ?? code, lang);
    },
    [airports, lang],
  );
  const fromCity = cityOf(from);
  const toCity = cityOf(to);

  // Draw a fog history only when it is this airport's real one; a stand-in history is never drawn as a band.
  const history = clim.s === "ok" && clim.origin !== "sample" && clim.data.icao === icao ? clim.data : null;

  const options = useMemo(() => (plan.s === "ok" ? [...plan.data].sort((a, b) => minutesOf(a.flight.depIST) - minutesOf(b.flight.depIST)) : []), [plan]);
  const { safest, worst } = useMemo(() => namedFlights(options), [options]);
  const kindOf = useCallback((o: PlanOption): Kind => (safest.includes(o) ? "safe" : o === worst ? "worst" : "other"), [safest, worst]);

  const [selKey, setSelKey] = useState<string | null>(null);
  const keyOf = (o: PlanOption) => `${o.flight.flightNo}@${o.flight.depIST}`;
  const departed = (o: PlanOption) => o.date === today && toMs(istIso(o.date, o.flight.depIST)) <= now;
  // Start on the API's safest flight that has not left yet.
  const selected =
    options.find((o) => keyOf(o) === selKey) ?? safest.find((o) => !departed(o)) ?? options.find((o) => !departed(o)) ?? safest[0] ?? options[0];
  useEffect(() => setSelKey(null), [from, to, date]);
  const [showAll, setShowAll] = useState(false);

  const oddsWords = (pct: number | null) => {
    if (pct === null) return null;
    const o = fogOdds(pct);
    if (o.kind === "in") return o.n === 1 ? t("oddsOnce", { of: o.of }) : t("oddsMany", { n: o.n, of: o.of });
    if (o.kind === "almost") return t("oddsAlmost");
    if (o.kind === "always") return t("oddsAlways");
    return null;
  };
  const sentence = (o: PlanOption) => {
    const pct = o.exposure.depHourPctBelow550;
    const time = o.flight.depIST;
    if (pct === null) return t("sentNull", { time });
    const k = fogOdds(pct).kind;
    if (k === "never") return t("sentNever", { time });
    if (k === "rare") return t("sentRare", { time });
    return t("sentIn", { time, odds: oddsWords(pct)! });
  };
  const shortOdds = (o: PlanOption) => {
    const pct = o.exposure.depHourPctBelow550;
    if (pct === null) return t("listNull");
    const k = fogOdds(pct).kind;
    if (k === "never") return t("listNever");
    if (k === "rare") return t("listRare");
    return t("listOdds", { odds: oddsWords(pct)! });
  };

  // The trip stores the English city; the trip screen puts it in the reader's language itself.
  const rawCity = (code: string) => (airports.s === "ok" ? airports.data.find((a) => a.iata === code)?.city : undefined);
  const use = (o: PlanOption) => onUseFlight(planLeg(o, { from: rawCity(o.flight.origin), to: rawCity(o.flight.destination) }));

  const dayLabel = new Intl.DateTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
  const fmtDay = (d: string) => dayLabel.format(new Date(`${d}T12:00:00Z`));

  const origins = [plan.s === "ok" ? plan.origin : null, clim.s === "ok" ? clim.origin : null];

  return (
    <main id="main" className="page plan-page" tabIndex={-1}>
      <header className="plan-head">
        <h1 className="page-title">{t("title")}</h1>
        <p className="page-lead">{history ? t("lead", { city: fromCity }) : t("leadPlain")}</p>
      </header>

      <form className="plan-controls" onSubmit={(e) => e.preventDefault()} aria-label={t("title")}>
        <div className="plan-field">
          <label htmlFor="plan-from">{t("from")}</label>
          <select id="plan-from" value={from} onChange={(e) => setFrom(e.target.value)}>
            {FROM.map((c) => (
              <option key={c} value={c}>
                {cityOf(c)} ({c})
              </option>
            ))}
          </select>
        </div>
        <div className="plan-field">
          <label htmlFor="plan-to">{t("to")}</label>
          <select id="plan-to" value={to} onChange={(e) => setTo(e.target.value)}>
            {TO.map((c) => (
              <option key={c} value={c}>
                {cityOf(c)} ({c})
              </option>
            ))}
          </select>
        </div>
        <fieldset className="plan-days">
          <legend>{t("day")}</legend>
          <div className="plan-seg">
            {(["today", "tomorrow", "dayAfter"] as const).map((k, i) => (
              <button key={k} type="button" aria-pressed={offset === i} onClick={() => setOffset(i)}>
                <span>{t(k)}</span>
                <span className="plan-seg-date">{fmtDay(addDays(today, i))}</span>
              </button>
            ))}
          </div>
        </fieldset>
      </form>

      {origins.includes("sample") && <p className="notice">{tApp("sampleData")}</p>}
      {!origins.includes("sample") && origins.includes("fixture") && <p className="notice">{tApp("fixtureData")}</p>}

      {same ? (
        <div className="state" data-kind="empty">
          <p>{t("same")}</p>
        </div>
      ) : plan.s === "loading" ? (
        <Loading text={t("loading", { from: fromCity, to: toCity })} />
      ) : plan.s === "error" ? (
        <Failed text={plan.busy ? tApp("busy") : t("failed")} onRetry={retryPlan} />
      ) : options.length === 0 || !selected ? (
        <div className="state" data-kind="empty">
          <p>{t("empty", { from: fromCity, to: toCity, date: fmtDay(date) })}</p>
          <p className="note">{t("emptyHint")}</p>
        </div>
      ) : (
        <>
          <div className="plan-readout" aria-live="polite">
            <p key={keyOf(selected)} className="plan-sentence">
              {sentence(selected)}
            </p>
          </div>
          <Ribbon
            options={options}
            selected={selected}
            onSelect={(o) => setSelKey(keyOf(o))}
            kindOf={kindOf}
            departed={departed}
            history={history}
            label={t("ribbonLabel", { n: options.length })}
            valueText={(o) => `${sentence(o)} ${o.flight.airlineName} ${o.flight.flightNo}.`}
          />
          <div className="plan-key" aria-hidden="true">
            <span>
              <Shape kind="safe" /> {t("keySafe")}
            </span>
            {worst && (
              <span>
                <Shape kind="worst" /> {t("keyWorst")}
              </span>
            )}
            <span>
              <Shape kind="other" /> {t("keyOther")}
            </span>
          </div>
          <p className="note plan-caption">{history ? t("ribbonCaption", { city: fromCity }) : t("noHistory", { city: fromCity })}</p>

          <div className="plan-body">
            <Picked
              key={keyOf(selected)}
              o={selected}
              kind={kindOf(selected)}
              isAvoid={selected.tag === "avoid"}
              odds={oddsWords(selected.exposure.depHourPctBelow550)}
              history={history}
              fromCity={fromCity}
              departed={departed(selected)}
              onUse={() => use(selected)}
            />

            <div className="plan-lists">
              <section aria-labelledby="plan-safest">
                <h2 id="plan-safest" className="section-title">
                  {t("safestTitle")}
                </h2>
                <ul className="plan-list">
                  {safest.map((o) => (
                    <Row key={keyOf(o)} o={o} kind="safe" odds={shortOdds(o)} sel={o === selected} departed={departed(o)} onSelect={() => setSelKey(keyOf(o))} />
                  ))}
                </ul>
                <p className="note plan-ranknote">{t("rankNote")}</p>
              </section>
              {worst && (
                <section aria-labelledby="plan-worst">
                  <h2 id="plan-worst" className="section-title">
                    {worst.tag === "avoid" ? t("avoidTitle") : t("worstTitle")}
                  </h2>
                  <ul className="plan-list">
                    <Row o={worst} kind="worst" odds={shortOdds(worst)} sel={worst === selected} departed={departed(worst)} onSelect={() => setSelKey(keyOf(worst))} />
                  </ul>
                </section>
              )}
              {options.length > 4 && (
                <section aria-labelledby="plan-all">
                  <h2 id="plan-all" className="section-title">
                    {t("allTitle")}
                  </h2>
                  {showAll && (
                    <ul className="plan-list" id="plan-all-list">
                      {options.map((o) => (
                        <Row key={keyOf(o)} o={o} kind={kindOf(o)} odds={shortOdds(o)} sel={o === selected} departed={departed(o)} onSelect={() => setSelKey(keyOf(o))} />
                      ))}
                    </ul>
                  )}
                  <button type="button" className="textbtn" aria-expanded={showAll} aria-controls="plan-all-list" onClick={() => setShowAll((v) => !v)}>
                    {showAll ? t("showFewer") : t("showAll", { n: options.length })}
                  </button>
                </section>
              )}
              {history && (
                <p className="meta plan-credit">
                  {t("credit", { label: history.source.label })}
                </p>
              )}
            </div>
          </div>
        </>
      )}
    </main>
  );
}

// ---------- the ribbon ----------

function Shape({ kind }: { kind: Kind }) {
  return (
    <svg className={`plan-shape plan-k-${kind}`} viewBox="-8 -8 16 16" width="14" height="14" aria-hidden="true" focusable="false">
      {kind === "worst" ? <rect x="-5" y="-5" width="10" height="10" transform="rotate(45)" /> : <circle r="5.5" />}
    </svg>
  );
}

function fogAlpha(pct: number, full: number) {
  return Math.min(1, Math.pow(Math.max(0, pct) / full, 0.75));
}

function Ribbon({
  options,
  selected,
  onSelect,
  kindOf,
  departed,
  history,
  label,
  valueText,
}: {
  options: PlanOption[];
  selected: PlanOption;
  onSelect: (o: PlanOption) => void;
  kindOf: (o: PlanOption) => Kind;
  departed: (o: PlanOption) => boolean;
  history: FogClimatology | null;
  label: string;
  valueText: (o: PlanOption) => string;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const W = useElementWidth(wrap);
  const wide = W >= 700;
  const r = wide ? 7.5 : 6;
  const pad = r + 4;
  const step = 2 * r + 3;
  const xOf = (min: number) => pad + (min / 1440) * (W - 2 * pad);
  const xs = options.map((o) => xOf(minutesOf(o.flight.depIST)));
  const levels = stackLevels(xs, 2 * r + 2);
  const maxLevel = Math.max(2, ...levels);
  const top = 12;
  const dotsH = top + (maxLevel + 1) * step;
  const bandY = dotsH + 8;
  const bandH = wide ? 84 : 60;
  const H = bandY + bandH + 30;
  const idx = Math.max(0, options.indexOf(selected));
  const gid = "plan-band";

  const byHour = useMemo(() => {
    const m = new Map<number, { p550: number; p200: number }>();
    for (const h of history?.byHour ?? []) m.set(h.hourIST, { p550: h.pctBelow550, p200: h.pctBelow200 });
    return m;
  }, [history]);
  const stops = (key: "p550" | "p200", full: number) => {
    const out: { off: number; a: number }[] = [];
    const at = (h: number) => byHour.get(((h % 24) + 24) % 24)?.[key] ?? 0;
    out.push({ off: 0, a: fogAlpha((at(23) + at(0)) / 2, full) });
    for (let h = 0; h < 24; h++) out.push({ off: (h + 0.5) / 24, a: fogAlpha(at(h), full) });
    out.push({ off: 1, a: fogAlpha((at(23) + at(0)) / 2, full) });
    return out;
  };

  const yOf = (i: number) => dotsH - levels[i] * step - r - 1;

  const pick = (e: React.MouseEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - box.left;
    const y = e.clientY - box.top;
    let best = 0;
    let bestD = Infinity;
    options.forEach((_, i) => {
      const d = y < bandY ? Math.hypot(xs[i] - x, (yOf(i) - y) * 0.6) : Math.abs(xs[i] - x) + levels[i] * 0.01;
      if (d < bestD) {
        bestD = d;
        best = i;
      }
    });
    onSelect(options[best]);
  };

  const onKey = (e: React.KeyboardEvent) => {
    const n = options.length;
    let next = idx;
    if (e.key === "ArrowRight" || e.key === "ArrowUp") next = Math.min(n - 1, idx + 1);
    else if (e.key === "ArrowLeft" || e.key === "ArrowDown") next = Math.max(0, idx - 1);
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = n - 1;
    else if (e.key === "PageUp") next = Math.min(n - 1, idx + 5);
    else if (e.key === "PageDown") next = Math.max(0, idx - 5);
    else return;
    e.preventDefault();
    onSelect(options[next]);
  };

  const selX = xs[idx] ?? 0;
  const ticks = [0, 3, 6, 9, 12, 15, 18, 21, 24];

  return (
    <div
      ref={wrap}
      className="plan-ribbon"
      role="slider"
      tabIndex={0}
      aria-label={label}
      aria-valuemin={1}
      aria-valuemax={options.length}
      aria-valuenow={idx + 1}
      aria-valuetext={valueText(selected)}
      onKeyDown={onKey}
      style={{ minHeight: H || 200 }}
    >
      {W > 0 && (
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} onClick={pick} aria-hidden="true" focusable="false">
          <defs>
            <linearGradient id={`${gid}-550`} x1="0" x2="1" y1="0" y2="0">
              {stops("p550", 45).map((s, i) => (
                <stop key={i} offset={s.off} className="plan-fog-stop" stopOpacity={(0.06 + 0.7 * s.a).toFixed(3)} />
              ))}
            </linearGradient>
            <linearGradient id={`${gid}-200`} x1="0" x2="1" y1="0" y2="0">
              {stops("p200", 22).map((s, i) => (
                <stop key={i} offset={s.off} className="plan-fog-stop" stopOpacity={(0.75 * s.a).toFixed(3)} />
              ))}
            </linearGradient>
            {/* Soft top and bottom edges, so the band reads as haze, not as a bar. */}
            <linearGradient id={`${gid}-vf`} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" stopColor="#fff" stopOpacity="0.35" />
              <stop offset="0.5" stopColor="#fff" stopOpacity="1" />
              <stop offset="1" stopColor="#fff" stopOpacity="0.35" />
            </linearGradient>
            <linearGradient id={`${gid}-cf`} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0.15" stopColor="#fff" stopOpacity="0" />
              <stop offset="0.5" stopColor="#fff" stopOpacity="1" />
              <stop offset="0.85" stopColor="#fff" stopOpacity="0" />
            </linearGradient>
            <mask id={`${gid}-vm`} maskUnits="userSpaceOnUse" x="0" y={bandY} width={W} height={bandH}>
              <rect x="0" y={bandY} width={W} height={bandH} fill={`url(#${gid}-vf)`} />
            </mask>
            <mask id={`${gid}-cm`} maskUnits="userSpaceOnUse" x="0" y={bandY} width={W} height={bandH}>
              <rect x="0" y={bandY} width={W} height={bandH} fill={`url(#${gid}-cf)`} />
            </mask>
            <clipPath id={`${gid}-clip`}>
              <rect x={pad - r} y={bandY} width={W - 2 * (pad - r)} height={bandH} rx="10" />
            </clipPath>
          </defs>

          {/* The day, midnight to midnight: fog from past winters as density. */}
          <g clipPath={`url(#${gid}-clip)`}>
            <rect className="plan-band-base" x="0" y={bandY} width={W} height={bandH} />
            {history && (
              <>
                <rect x="0" y={bandY} width={W} height={bandH} fill={`url(#${gid}-550)`} mask={`url(#${gid}-vm)`} />
                <rect x="0" y={bandY} width={W} height={bandH} fill={`url(#${gid}-200)`} mask={`url(#${gid}-cm)`} />
              </>
            )}
          </g>
          {ticks.map((h) => (
            <g key={h}>
              <line className="plan-tick" x1={xOf(h * 60)} x2={xOf(h * 60)} y1={bandY + bandH} y2={bandY + bandH + 6} />
              {h % 6 === 0 && (
                <text className="plan-axis" x={xOf(h * 60)} y={bandY + bandH + 22} textAnchor={h === 0 ? "start" : h === 24 ? "end" : "middle"}>
                  {`${String(h).padStart(2, "0")}:00`}
                </text>
              )}
            </g>
          ))}

          {/* The selected flight: a line through the day, and its time. */}
          <g className="plan-sel" style={{ transform: `translateX(${selX}px)` }}>
            <line x1="0" x2="0" y1={yOf(idx)} y2={bandY + bandH} />
          </g>

          {options.map((o, i) => {
            const k = kindOf(o);
            const cy = yOf(i);
            const isSel = o === selected;
            return (
              <g key={`${o.flight.flightNo}@${o.flight.depIST}`} className={`plan-dot plan-k-${k}${departed(o) ? " is-gone" : ""}${isSel ? " is-sel" : ""}`} transform={`translate(${xs[i].toFixed(1)} ${cy.toFixed(1)})`}>
                {isSel && <circle className="plan-ring" r={r + 4} />}
                {k === "worst" ? <rect x={-r * 0.8} y={-r * 0.8} width={r * 1.6} height={r * 1.6} transform="rotate(45)" /> : <circle r={k === "other" ? r - 0.75 : r} />}
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}

// ---------- the chosen flight ----------

function Picked({
  o,
  kind,
  isAvoid,
  odds,
  history,
  fromCity,
  departed,
  onUse,
}: {
  o: PlanOption;
  kind: Kind;
  isAvoid: boolean;
  odds: string | null;
  history: FogClimatology | null;
  fromCity: string;
  departed: boolean;
  onUse: () => void;
}) {
  const { lang } = useI18n();
  const t = usePageT(planStrings);
  const pct = o.exposure.depHourPctBelow550;
  const hour = `${o.flight.depIST.slice(0, 2)}:00`;
  const nextDay = o.flight.arrIST < o.flight.depIST;
  const k = pct === null ? null : fogOdds(pct).kind;
  const capOdds = k === null ? null : k === "never" ? t("sceneNever") : k === "rare" ? t("sceneRare") : t("sceneOdds", { odds: odds! });
  const months = o.airlineOnTimeMonth;

  return (
    <section className="plan-picked" aria-labelledby="plan-flight">
      <h2 id="plan-flight" className="plan-flight">
        <span className="time plan-dep">{o.flight.depIST}</span>
        <span className="plan-flight-what">
          <span className="plan-who">
            {o.flight.airlineName} <span className="nowrap">{o.flight.flightNo}</span>
          </span>
          <span className="meta">
            {t("arrives", { time: o.flight.arrIST })}
            {nextDay ? `, ${t("nextDay")}` : ""}
          </span>
        </span>
      </h2>
      {pct !== null && (
        <p className="meta">
          {history
            ? t("sentWhat", { city: fromCity, hour, winters: history.winters.join(", "), window: history.window })
            : t("sentWhatPlain", { city: fromCity, hour })}
        </p>
      )}
      {(kind !== "other" || isAvoid) && (
        <p className={`plan-tag plan-k-${kind}`}>
          <Shape kind={kind} />
          {isAvoid ? t("avoidTitle") : kind === "safe" ? t("keySafe") : t("keyWorst")}
        </p>
      )}

      {pct !== null && (
        <div className="plan-scene-wrap">
          <Lamps visibilityM={null} fogShare={pct / 100} variant="airport" at={toMs(istIso(o.date, o.flight.depIST))} className="plan-scene" />
          <p className="plan-cap" aria-hidden="true">
            <span>{t("sceneCaption", { city: fromCity, hour })}</span>
            <strong>{capOdds}</strong>
          </p>
        </div>
      )}

      {o.exposure.forecastBandAtDep && <p className="plan-line">{t("forecast", { band: bandWord(o.exposure.forecastBandAtDep, lang) })}</p>}
      {o.airlineOnTimePct !== null && months && (
        <p className="plan-line">
          {t(months.includes("/") ? "onTimeAvg" : "onTime", {
            airline: o.flight.airlineName,
            city: fromCity,
            pct: o.airlineOnTimePct.toLocaleString("en-IN", { maximumFractionDigits: 1 }),
            months: monthsLabel(months, lang),
          })}
        </p>
      )}

      <div className="plan-bar">
        <button type="button" className="board" onClick={onUse} disabled={departed} aria-label={t("useLabel", { number: o.flight.flightNo, time: o.flight.depIST })}>
          <span className="label">{departed ? t("departed") : t("use")}</span>
          <span className="count time">{t("useCount", { time: o.flight.depIST, number: o.flight.flightNo })}</span>
        </button>
      </div>
      <p className="note">{t("planOnly")}</p>

      <details className="plan-how">
        <summary>{t("how")}</summary>
        <ul className="lines">
          {o.exposure.reasons.map((x, i) => (
            <li key={i}>{x}</li>
          ))}
          {o.airlineOnTimeNote && <li>{o.airlineOnTimeNote}</li>}
        </ul>
      </details>
    </section>
  );
}

function Row({ o, kind, odds, sel, departed, onSelect }: { o: PlanOption; kind: Kind; odds: string; sel: boolean; departed: boolean; onSelect: () => void }) {
  const t = usePageT(planStrings);
  return (
    <li>
      <button type="button" className={`plan-row${departed ? " is-gone" : ""}`} aria-pressed={sel} onClick={onSelect}>
        <span className="time plan-row-time">{o.flight.depIST}</span>
        <span className="plan-row-what">
          <span className="plan-who">
            {o.flight.airlineName} <span className="nowrap">{o.flight.flightNo}</span>
          </span>
          <span className={`plan-row-odds plan-k-${kind}`}>
            <Shape kind={kind} />
            {departed ? t("departed") : odds}
          </span>
        </span>
      </button>
    </li>
  );
}
