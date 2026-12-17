// The signature element: one time axis, the fog band for each airport, the traveller's legs, the gap
// between them, deadlines, and "now". Everything is drawn from one time-to-pixel scale.
import { useId, useLayoutEffect, useMemo, useRef } from "react";
import type { AirportFog, Connection, FogBand, FogExposure, FogPoint, Leg, LegStatus, Origin, TripAssessment, Verdict } from "../api/types";
import { dayLabel, place, useI18n } from "../i18n/i18n";
import type { StringKey } from "../i18n/strings";
import { BAND_HEIGHT, fogRuns, observedUntil, variations } from "../lib/fog";
import { useElementWidth, useReducedMotion } from "../lib/hooks";
import {
  HOUR_MS,
  createTimeScale,
  formatIST,
  hourTicks,
  istHour,
  tickStepHours,
  timelineWidth,
  toMs,
  type TimeScale,
} from "../lib/time";
import { FreshnessBadge, shownFreshness } from "./ui";
import { legNumber } from "./TripParts";

export interface Deadline {
  id: string;
  time: string;
  label: string;
}

interface Props {
  title: string;
  window: { start: number; end: number };
  now: number;
  fog: AirportFog[];
  origin: Origin;
  legs?: Leg[];
  statuses?: LegStatus[];
  connections?: Connection[];
  deadlines?: Deadline[];
  /** Leg ids whose times are examples, not from a timetable. */
  illustrative?: string[];
  /** Forecast band at each leg's departure and arrival, to mark where a leg meets fog. */
  exposures?: TripAssessment["exposures"];
  /** Fit the whole window to the container (trip view); otherwise keep a readable hour width and scroll. */
  fit?: boolean;
  headExtra?: React.ReactNode;
}

const FOG_H = 52;
const LEG_H = 40;

export function Timeline({ title, window: win, now, fog, origin, legs = [], statuses = [], connections = [], deadlines = [], illustrative = [], exposures = [], fit = false, headExtra }: Props) {
  const { t, lang } = useI18n();
  const scrollRef = useRef<HTMLDivElement>(null);
  const container = useElementWidth(scrollRef);
  const reduced = useReducedMotion();
  const uid = useId().replace(/:/g, "");

  const hours = (win.end - win.start) / HOUR_MS;
  const width = container > 0 ? timelineWidth(container, win.start, win.end, fit ? (hours <= 36 ? 0 : 12) : 30) : 0;
  const scale = useMemo(() => (width > 0 ? createTimeScale(win.start, win.end, width) : null), [win.start, win.end, width]);
  const pxPerHour = scale ? scale.w(HOUR_MS) : 0;
  const step = tickStepHours(pxPerHour);

  // Bring the interesting part into view on narrow screens: just before now, or the first leg.
  const scrolledFor = useRef("");
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el || !scale || width <= container) return;
    const key = `${legs.map((l) => l.id).join(",")}-${width}`;
    if (scrolledFor.current === key) return;
    scrolledFor.current = key;
    const firstLeg = legs.length ? Math.min(...legs.map((l) => toMs(l.scheduledDep))) : now;
    if (legs.length) {
      // Open on the start of the trip, so the first leg is readable and the rest scrolls into view.
      el.scrollLeft = Math.max(0, scale.x(firstLeg) - Math.max(16, container * 0.05));
      return;
    }
    const focus = now > win.start && now < win.end && now < firstLeg + 2 * HOUR_MS ? now : firstLeg;
    el.scrollLeft = Math.max(0, scale.x(focus) - container * 0.12);
  }, [scale, width, container, win.start, legs, now]);

  const statusOf = (id: string) => statuses.find((s) => s.legId === id);
  const nowX = scale ? scale.x(now) : -1;
  const showNow = scale && now >= win.start && now <= win.end;

  return (
    <section className="timeline-wrap" aria-labelledby={`${uid}-h`}>
      <div className="timeline-head">
        <h2 id={`${uid}-h`}>{title}</h2>
        {headExtra}
      </div>

      <div
        className="tl-scroll"
        ref={scrollRef}
        tabIndex={0}
        role="group"
        aria-label={t("timelineLabel", { start: formatIST(win.start), end: formatIST(win.end) })}
        aria-describedby={`${uid}-sum`}
      >
        {scale && (
          <div className="tl-content" style={{ width }}>
            <Grid scale={scale} step={step} lang={lang} now={now} marks={legs.flatMap((l) => [statusOf(l.id)?.expectedDep ?? l.scheduledDep, statusOf(l.id)?.expectedArr ?? l.scheduledArr])} />

            {fog.map((f) => (
              <FogRow key={f.airport.iata} f={f} scale={scale} origin={origin} reduced={reduced} uid={`${uid}-${f.airport.iata}`} now={now} />
            ))}
            {fog.length === 0 && (
              <div className="tl-row">
                <span className="tl-label">{t("noFogData")}</span>
              </div>
            )}

            {legs.length > 0 && (
              <div className="tl-row">
                <span className="tl-label">{t("legsRow")}</span>
                <svg width={width} height={LEG_H + (connections.length ? 74 : 30)} aria-hidden="true">
                  {legs.map((l) => (
                    <LegBlock
                      key={l.id}
                      leg={l}
                      status={statusOf(l.id)}
                      scale={scale}
                      example={illustrative.includes(l.id)}
                      exposure={exposures.find((e) => e.legId === l.id)?.exposure}
                    />
                  ))}
                  {connections.map((c) => (
                    <GapBracket key={`${c.fromLegId}-${c.toLegId}`} c={c} legs={legs} statuses={statuses} scale={scale} />
                  ))}
                </svg>
              </div>
            )}

            {deadlines.length > 0 && <DeadlineRow deadlines={deadlines} scale={scale} now={now} />}

            {!showNow && legs.length > 0 && (
              <div className={`now-edge ${now < win.start ? "left" : "right"}`} aria-hidden="true">
                {now < win.start
                  ? t("nowBefore", { time: formatIST(now), h: Math.round((win.start - now) / HOUR_MS) })
                  : t("nowAfter", { time: formatIST(now) })}
              </div>
            )}
            {showNow && (
              <div className="now-line" style={{ transform: `translateX(${nowX}px)` }} aria-hidden="true">
                <span>
                  {t("now")} {formatIST(now)}
                </span>
              </div>
            )}
          </div>
        )}
        {!scale && <div className="skel" style={{ height: 160, margin: "0 16px" }} />}
      </div>

      <Legend />
      <Summary id={`${uid}-sum`} fog={fog} origin={origin} legs={legs} connections={connections} deadlines={deadlines} />
    </section>
  );
}

// ---------- axis and grid ----------

function Grid({ scale, step, lang, marks = [], now }: { scale: TimeScale; step: number; lang: "en" | "hi"; marks?: string[]; now?: number }) {
  const ticks = hourTicks(scale.start, scale.end, step);
  const midnights = hourTicks(scale.start, scale.end, 24);
  return (
    <>
      <svg className="tl-grid" width={scale.width} height="100%" style={{ position: "absolute", inset: 0, height: "100%" }} aria-hidden="true">
        {ticks.map((tk) => (
          // A rule within a few pixels of the now line reads as a duplicate of it, so it is left out.
          now !== undefined && Math.abs(scale.x(tk) - scale.x(now)) < 8 ? null : (
            <line key={tk} x1={scale.x(tk)} x2={scale.x(tk)} y1={40} y2="100%" className={istHour(tk) === 0 ? "midnight" : undefined} />
          )
        ))}
        {/* Each leg's departure and arrival run up through the fog rows, so the eye can read the band there. */}
        {marks.map((m, i) => (
          <line key={`m${i}`} x1={scale.x(m)} x2={scale.x(m)} y1={40} y2="100%" className="leg-mark" />
        ))}
      </svg>
      <div className="tl-row">
        <svg className="tl-axis" width={scale.width} height={40} aria-hidden="true">
          {midnights.map((m) => {
            const x = scale.x(m);
            if (x > scale.width - 70) return null;
            return (
              <text key={`d${m}`} x={Math.max(4, x)} y={12} className="day" textAnchor="start">
                {dayLabel(m, lang)}
              </text>
            );
          })}
          {midnights.length === 0 || scale.x(midnights[0]) > 90 ? (
            <text x={4} y={12} className="day" textAnchor="start">
              {dayLabel(scale.start, lang)}
            </text>
          ) : null}
          {ticks.map((tk) => {
            const x = scale.x(tk);
            if (x < 14 || x > scale.width - 14) return null;
            return (
              <text key={tk} x={x} y={32} textAnchor="middle">
                {formatIST(tk)}
              </text>
            );
          })}
        </svg>
      </div>
    </>
  );
}

// ---------- fog band ----------

function fogPath(points: FogPoint[], scale: TimeScale, h: number): string {
  const runs = fogRuns(points).filter((r) => r.end > scale.start && r.start < scale.end);
  if (runs.length === 0) return "";
  const y = (b: FogPoint["band"]) => h - BAND_HEIGHT[b] * h;
  const x0 = Math.max(0, scale.x(runs[0].start));
  let d = `M${x0},${h} L${x0},${y(runs[0].band)}`;
  runs.forEach((r, i) => {
    const xs = Math.max(0, scale.x(r.start));
    const xe = Math.min(scale.width, scale.x(r.end));
    const yy = y(r.band);
    if (i > 0) {
      // Ease between densities over a short span either side of the boundary.
      const ease = Math.min(18, (xe - xs) / 3);
      d += ` C${xs},${y(runs[i - 1].band)} ${xs},${yy} ${xs + ease},${yy}`;
    }
    d += ` L${xe},${yy}`;
  });
  const xl = Math.min(scale.width, scale.x(runs[runs.length - 1].end));
  d += ` L${xl},${h} Z`;
  return d;
}

function FogRow({ f, scale, origin, reduced, uid, now }: { f: AirportFog; scale: TimeScale; origin: Origin; reduced: boolean; uid: string; now: number }) {
  const { t, lang } = useI18n();
  const d = fogPath(f.timeline, scale, FOG_H);
  const split = observedUntil(f.timeline);
  const splitX = split !== null ? scale.x(split) : null;
  const runs = fogRuns(f.timeline);
  const anyForecast = f.timeline.some((p) => p.freshness === "forecast");
  const mainFresh = f.timeline.find((p) => p.freshness !== "live")?.freshness ?? f.source.freshness;
  const isSample = origin !== "api" || mainFresh === "sample";
  const curBand = f.band;

  // No data inside this window: one quiet line instead of an empty strip that looks broken.
  if (!runs.some((r) => r.end > scale.start && r.start < scale.end)) {
    return (
      <div className="tl-row">
        <span className="tl-label">
          {t("fogRowLabel", { airport: place(f.airport.city, lang) })}
          <span className="weight-medium">{t("noForecastWindow")}</span>
        </span>
      </div>
    );
  }

  return (
    <div className="tl-row">
      <span className="tl-label">
        {t("fogRowLabel", { airport: place(f.airport.city, lang) })}
        <span className="weight-medium">
          {t("bandNow", { band: t(`band_${curBand}` as StringKey) })}
          {f.visibilityM !== null && f.observedAt && origin === "api" ? `, ${f.visibilityM} m` : ""}
        </span>
        <FreshnessBadge freshness={split !== null && now < (split ?? 0) ? "live" : mainFresh} source={f.source} origin={origin} />
      </span>
      <svg width={scale.width} height={FOG_H + 4} aria-hidden="true">
        <defs>
          <clipPath id={`${uid}-clip`}>
            <path d={d} />
          </clipPath>
          <pattern id={`${uid}-hatch`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="6" height="6" className="fog-fill" opacity="0.35" />
            <line x1="0" y1="0" x2="0" y2="6" stroke="var(--fog)" strokeWidth="3" />
          </pattern>
        </defs>
        <line x1={0} x2={scale.width} y1={FOG_H} y2={FOG_H} className="fog-ground" />
        <g className={reduced ? undefined : "fog-reveal"}>
          {isSample ? (
            <path d={d} fill={`url(#${uid}-hatch)`} />
          ) : (
            <>
              <g clipPath={`url(#${uid}-clip)`}>
                {/* Each run takes its band's colour as well as its height; forecast hours are a shade lighter. */}
                {runs.map((r) => {
                  const xs = Math.max(0, scale.x(r.start));
                  const xe = Math.min(scale.width, scale.x(r.end));
                  if (xe <= xs) return null;
                  const fc = splitX === null || scale.x(r.start) >= splitX;
                  return <rect key={`b${r.start}`} x={xs} y={0} width={xe - xs + 0.5} height={FOG_H} className={`band-${r.band}${fc ? " band-fc" : ""}`} />;
                })}
                {/* Slow drifting wisps inside the fog: the band reads as weather, not a bar chart. */}
                <g className={reduced ? undefined : "fog-drift"} opacity="0.5">
                  {[8, 18, 30].map((yy, i) => (
                    <path
                      key={yy}
                      d={wisps(scale.width + 240, yy, i)}
                      stroke="var(--fog-hi)"
                      strokeWidth={i === 1 ? 3 : 2}
                      fill="none"
                      strokeLinecap="round"
                    />
                  ))}
                </g>
              </g>
            </>
          )}
          {runs
            .filter((r) => (r.band === "fog" || r.band === "dense") && scale.w(r.end - r.start) > 70)
            .map((r) => {
              const xs = Math.max(0, scale.x(r.start));
              const xe = Math.min(scale.width, scale.x(r.end));
              if (xe - xs < 70) return null;
              return (
                <text key={r.start} x={(xs + xe) / 2} y={FOG_H - 8} textAnchor="middle" className="fog-text">
                  {t(`band_${r.band}` as StringKey)}
                </text>
              );
            })}
        </g>
        {/* A TEMPO or PROB group: the forecast says it may briefly get worse in this hour. Drawn as a dashed
            outline at the worse band's height over the prevailing band, so it reads as "possible", not "expected". */}
        {origin === "api" &&
          variations(f.timeline).map((v) => {
            const xs = Math.max(0, scale.x(v.start));
            const xe = Math.min(scale.width, scale.x(v.end));
            if (xe <= xs) return null;
            const top = FOG_H - BAND_HEIGHT[v.band] * FOG_H;
            return (
              <g key={`v${v.start}`} className="fog-var">
                <rect x={xs + 1} y={top} width={xe - xs - 2} height={FOG_H - top} />
                <title>{t("variationTitle", { band: t(`band_${v.band}` as StringKey) })}</title>
              </g>
            );
          })}
        {(() => {
          // Say where the data stops, so an empty stretch is not read as clear weather.
          const last = runs[runs.length - 1];
          if (!last) return null;
          const ex = scale.x(last.end);
          if (ex <= 0 || ex >= scale.width - 20) return null;
          return (
            <g>
              <line x1={ex} x2={ex} y1={4} y2={FOG_H} className="fog-divider" />
              <text x={ex + 4} y={FOG_H - 6} className="fog-divider-label">
                {t("forecastEnds")}
              </text>
            </g>
          );
        })()}
        {origin === "api" && splitX !== null && splitX > 0 && splitX < scale.width && anyForecast && Math.abs(splitX - scale.x(now)) > 70 && (
          <g>
            <line x1={splitX} x2={splitX} y1={0} y2={FOG_H} className="fog-divider" />
            {splitX > 200 && (
              <text x={splitX - 4} y={9} textAnchor="end" className="fog-divider-label">
                {t("observed")}
              </text>
            )}
            <text x={splitX + 4} y={splitX > 200 ? 9 : FOG_H - 4} className="fog-divider-label">
              {t("forecast")}
            </text>
          </g>
        )}
      </svg>
    </div>
  );
}

function wisps(w: number, y: number, phase: number): string {
  let d = `M${-40 + phase * 23},${y}`;
  for (let x = -40 + phase * 23; x < w; x += 60) d += ` q15,-4 30,0 t30,0`;
  return d;
}

// ---------- legs ----------

function LegBlock({ leg, status, scale, example, exposure }: { leg: Leg; status?: LegStatus; scale: TimeScale; example?: boolean; exposure?: FogExposure }) {
  const { t } = useI18n();
  const sDep = scale.x(leg.scheduledDep);
  const sArr = scale.x(leg.scheduledArr);
  const eDep = status?.expectedDep ? scale.x(status.expectedDep) : sDep;
  const eArr = status?.expectedArr ? scale.x(status.expectedArr) : sArr;
  const moved = Math.abs(eDep - sDep) > 1 || Math.abs(eArr - sArr) > 1;
  const cls = status?.state === "cancelled" ? "cancelled" : status?.state === "delayed" || (status?.delayMinutes ?? 0) > 0 ? "delayed" : "";
  const w = Math.max(4, eArr - eDep);
  const label = legNumber(leg.number, t);
  const route = `${leg.from} ${formatIST(status?.expectedDep ?? leg.scheduledDep)} → ${leg.to} ${formatIST(status?.expectedArr ?? leg.scheduledArr)}`;
  const routeShort = `${formatIST(status?.expectedDep ?? leg.scheduledDep)}–${formatIST(status?.expectedArr ?? leg.scheduledArr)}`;
  return (
    <g className={`leg-block ${cls}${example ? " example" : ""}`}>
      {moved && <rect className="ghost" x={sDep} y={2} width={Math.max(4, sArr - sDep)} height={LEG_H - 4} rx={8} />}
      <rect className="body" x={eDep} y={0} width={w} height={LEG_H} rx={9} />
      {w > 96 ? (
        <>
          <ModeGlyph mode={leg.mode} x={eDep + 8} y={10} />
          <text x={eDep + 30} y={17}>
            {label}
            {w > 190 ? `  ${leg.from} → ${leg.to}` : ""}
          </text>
          <text x={eDep + 30} y={32} className="sub">
            {w > 230 ? route : routeShort}
            {example ? `  (${t("exampleTime")})` : ""}
          </text>
        </>
      ) : w > 40 ? (
        // Short legs (a flight on a fitted phone timeline): number and departure time, no icon.
        <>
          <text x={eDep + w / 2} y={17} textAnchor="middle" className="narrow">
            {label}
          </text>
          <text x={eDep + w / 2} y={32} textAnchor="middle" className="sub">
            {formatIST(status?.expectedDep ?? leg.scheduledDep)}
          </text>
        </>
      ) : (
        <text x={eDep} y={-4} className="outside">
          {label}
        </text>
      )}
      <FogChips dep={exposure?.forecastBandAtDep ?? null} arr={exposure?.forecastBandAtArr ?? null} x1={eDep} x2={eDep + w} />
      <title>{`${leg.mode === "train" ? t("train") : t("flight")} ${leg.number}, ${route}${example ? `, ${t("exampleTime")}` : ""}`}</title>
    </g>
  );
}

/** Where a leg meets fog: a chip under each end naming the forecast band, filled with that band's colour. */
function FogChips({ dep, arr, x1, x2 }: { dep: FogBand | null; arr: FogBand | null; x1: number; x2: number }) {
  const { t } = useI18n();
  const show = (b: FogBand | null): b is FogBand => !!b && b !== "clear";
  const chip = (b: FogBand, x: number, anchor: "start" | "end", key: string) => {
    const label = t(`band_${b}` as StringKey);
    const w = label.length * 6.6 + 24;
    const left = anchor === "start" ? x : x - w;
    return (
      <g key={key} className="fog-chip">
        <rect x={left} y={LEG_H + 3} width={w} height={18} rx={9} className="fog-chip-bg" />
        <rect x={left + 4} y={LEG_H + 7} width={10} height={10} rx={2} className={`band-${b}`} />
        <text x={left + 18} y={LEG_H + 16}>
          {label}
        </text>
      </g>
    );
  };
  const both = show(dep) && show(arr);
  const room = x2 - x1 > 150;
  if (both && !room) {
    const worse = BAND_HEIGHT[dep] >= BAND_HEIGHT[arr] ? dep : arr;
    return chip(worse, worse === arr ? x2 : x1, worse === arr ? "end" : "start", "w");
  }
  return (
    <>
      {show(dep) && chip(dep, x1, "start", "d")}
      {show(arr) && chip(arr, x2, "end", "a")}
    </>
  );
}

function ModeGlyph({ mode, x, y }: { mode: Leg["mode"]; x: number; y: number }) {
  return (
    <g transform={`translate(${x},${y}) scale(0.8)`} fill="none" stroke="var(--bg)" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
      {mode === "train" ? (
        <>
          <rect x="3" y="1" width="18" height="16" rx="3" />
          <path d="M3 9h18M7 21l2-4M17 21l-2-4" />
        </>
      ) : (
        <path d="M21 15.5 13.5 11V5.2a1.5 1.5 0 0 0-3 0V11L3 15.5v2l7.5-2.2V19l-2 1.5V22l3.5-1 3.5 1v-1.5l-2-1.5v-3.7l7.5 2.2z" />
      )}
    </g>
  );
}

function GapBracket({ c, legs, statuses, scale }: { c: Connection; legs: Leg[]; statuses: LegStatus[]; scale: TimeScale }) {
  const { t } = useI18n();
  const a = legs.find((l) => l.id === c.fromLegId);
  const b = legs.find((l) => l.id === c.toLegId);
  if (!a || !b) return null;
  const sa = statuses.find((s) => s.legId === a.id);
  const x1 = scale.x(sa?.expectedArr ?? a.scheduledArr);
  const x2 = scale.x(b.scheduledDep);
  const lo = Math.min(x1, x2);
  const hi = Math.max(x1, x2);
  const y = LEG_H + 28;
  const v: Verdict = c.verdict;
  const text = c.bufferMinutes === null ? t("bufferUnknown") : t("minutesShort", { n: c.bufferMinutes });
  const word = t(`verdict_${v}` as StringKey);
  const mid = (lo + hi) / 2;
  return (
    <g>
      <path className="gap-bracket" data-v={v} d={`M${lo},${y} v6 H${hi} v-6`} strokeDasharray={x2 < x1 ? "4 3" : undefined} />
      <g transform={`translate(${mid - 36},${y + 10})`}>
        <rect x={0} y={0} width={12} height={30} rx={6} fill="var(--housing)" />
        {(["risky", "tight", "safe"] as const).map((l, i) => (
          <circle key={l} cx={6} cy={6 + i * 9} r={3.4} fill={v === l ? (l === "risky" ? "#ff4b3e" : l === "tight" ? "#ffb020" : "#29d391") : "#3a4955"} />
        ))}
        <text x={18} y={19} className="gap-text">
          {word}, {text}
        </text>
      </g>
    </g>
  );
}

// ---------- deadlines ----------

function DeadlineRow({ deadlines, scale, now }: { deadlines: Deadline[]; scale: TimeScale; now: number }) {
  const items = [...deadlines]
    .filter((d) => {
      const x = scale.x(d.time);
      return x >= 0 && x <= scale.width;
    })
    .sort((a, b) => toMs(a.time) - toMs(b.time));
  // Two label lanes; a label goes in the first lane where it does not overlap the previous one.
  const laneEnd = [-Infinity, -Infinity];
  const placed = items.map((d) => {
    const x = scale.x(d.time);
    const textW = Math.min(220, d.label.length * 6.4 + 22);
    const flip = x + textW > scale.width;
    const left = flip ? x - textW : x;
    let lane = laneEnd.findIndex((e) => left > e + 8);
    if (lane < 0) lane = 1;
    laneEnd[lane] = left + textW;
    return { d, x, lane, flip };
  });
  if (placed.length === 0) return null;
  return (
    <div className="tl-row">
      <svg width={scale.width} height={58} aria-hidden="true">
        {placed.map(({ d, x, lane, flip }) => {
          const y = 14 + lane * 22;
          return (
            <g key={d.id} className={`dl-mark${toMs(d.time) < now ? " past" : ""}`}>
              <line x1={x} x2={x} y1={0} y2={y} />
              <path d={`M${x},${y - 6} l6,6 l-6,6 l-6,-6 z`} />
              <text x={flip ? x - 10 : x + 10} y={y + 4} textAnchor={flip ? "end" : "start"}>
                {d.label.includes(formatIST(d.time)) ? d.label : `${formatIST(d.time)} ${d.label}`}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

// ---------- legend and screen-reader summary ----------

function Legend() {
  const { t } = useI18n();
  const bands = ["mist", "fog", "dense"] as const;
  return (
    <div className="legend">
      <span>{t("legendHeight")}</span>
      <span className="sw">
        <i className="sw-var" style={{ height: 14 }} />
        {t("variationLegend")}
      </span>
      {bands.map((b) => (
        <span className="sw" key={b}>
          <i className={`sw-${b}`} style={{ height: Math.round(BAND_HEIGHT[b] * 16) + 2 }} />
          {t(`band_${b}` as StringKey)} <span className="num">({t(`bandRange_${b}` as StringKey)})</span>
        </span>
      ))}
    </div>
  );
}

function Summary({ id, fog, origin, legs, connections, deadlines }: { id: string; fog: AirportFog[]; origin: Origin; legs: Leg[]; connections: Connection[]; deadlines: Deadline[] }) {
  const { t, lang } = useI18n();
  return (
    <div id={id} className="sr-only">
      <ul>
        {fog.map((f) => (
          <li key={f.airport.iata}>
            {t("fogRowLabel", { airport: place(f.airport.city, lang) })}:{" "}
            {fogRuns(f.timeline)
              .filter((r) => r.band !== "clear")
              .map((r) => `${t(`band_${r.band}` as StringKey)} ${formatIST(r.start)}–${formatIST(r.end)} (${t(`fresh_${shownFreshness(r.freshness, origin)}` as StringKey)})`)
              .join("; ") || t("band_clear")}
            {origin === "api" &&
              variations(f.timeline).map((v) => ` ${formatIST(v.start)}: ${t("variationTitle", { band: t(`band_${v.band}` as StringKey) })}.`)}
          </li>
        ))}
        {legs.map((l) => (
          <li key={l.id}>
            {l.mode === "train" ? t("train") : t("flight")} {l.number}: {l.from} {formatIST(l.scheduledDep)}, {l.to} {formatIST(l.scheduledArr)}
          </li>
        ))}
        {connections.map((c) => (
          <li key={c.fromLegId}>
            {t("verdictLabel", { verdict: t(`verdict_${c.verdict}` as StringKey) })}. {t("buffer")}{" "}
            {c.bufferMinutes ?? t("bufferUnknown")}, {t("needed")} {c.neededMinutes}.
          </li>
        ))}
        {deadlines.map((d) => (
          <li key={d.id}>
            {formatIST(d.time)} {d.label}
          </li>
        ))}
      </ul>
    </div>
  );
}
