import { useEffect, useMemo, useRef, useState } from "react";
import { useElementWidth } from "../lib/hooks";
import type { Airport, FogClimatology, Leg, Origin, PlanOption, Pulse, Rule, Sourced } from "../api/types";
import { api } from "../api/client";
import { dateLabel, useI18n } from "../i18n/i18n";
import { addDays, formatIST, istDate, istIso, toMs } from "../lib/time";
import { Countdown, FreshnessBadge, Missing, Skeleton, SourceLink, safeUrl } from "../components/ui";
import { sentence } from "../components/TripParts";

type Load<T> = { s: "loading" } | { s: "ok"; v: Sourced<T> } | { s: "error" };

function useLoad<T>(fn: () => Promise<Sourced<T>>, deps: unknown[]): [Load<T>, () => void] {
  const [st, setSt] = useState<Load<T>>({ s: "loading" });
  const [k, setK] = useState(0);
  useEffect(() => {
    let live = true;
    setSt({ s: "loading" });
    fn()
      .then((v) => live && setSt({ s: "ok", v }))
      .catch(() => live && setSt({ s: "error" }));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, k]);
  return [st, () => setK((x) => x + 1)];
}

// ---------- Plan ----------

const PLAN_PLACES = ["DEL", "LKO", "ATQ", "JAI", "VNS", "PAT", "BLR", "BOM"];

export function PlanStage({ onAddFlight, now }: { onAddFlight?: (l: Leg) => void; now: number }) {
  const { t, lang } = useI18n();
  const [airports] = useLoad<Airport[]>(() => api.airports(), []);
  const [from, setFrom] = useState("DEL");
  const [to, setTo] = useState("BLR");
  const [date, setDate] = useState(() => istDate(now + 86_400_000));
  const [q, setQ] = useState({ from: "DEL", to: "BLR", date: istDate(now + 86_400_000) });
  const [plan, retryPlan] = useLoad<PlanOption[]>(() => api.plan(q.from, q.to, q.date, lang), [q.from, q.to, q.date, lang]);
  // Never draw Delhi's history under another airport's name: wait for the airport list.
  const icao = airports.s === "ok" ? airports.v.data.find((a) => a.iata === q.from)?.icao ?? null : null;
  const [climRaw, retryClim] = useLoad<FogClimatology>(() => (icao ? api.climatology(icao) : new Promise(() => {})), [icao]);
  const clim: Load<FogClimatology> = airports.s === "error" || (airports.s === "ok" && !icao) ? { s: "error" } : climRaw;
  const [selected, setSelected] = useState<string | null>(null);
  const [added, setAdded] = useState<Set<string>>(new Set());
  const [showAll, setShowAll] = useState(false);

  const list = airports.s === "ok" ? airports.v.data : [];
  const codes = list.length ? list.map((a) => a.iata) : PLAN_PLACES;
  const nameOf = (c: string) => list.find((a) => a.iata === c)?.city ?? c;
  const options = plan.s === "ok" ? [...plan.v.data].sort((a, b) => a.rank - b.rank) : [];
  const selOpt = options.find((o) => o.flight.flightNo === selected) ?? options[0];
  const selHour = selOpt ? Number(selOpt.flight.depIST.slice(0, 2)) : null;
  // The worst flight of the day is called out with its reason, if its exposure is at least "medium".
  const worst = options.length > 3 ? [...options].sort((a, b) => b.exposure.score - a.exposure.score)[0] : undefined;
  const worstOk = worst && exposureClass(worst.exposure.score) !== "low" ? worst : undefined;

  const add = (o: PlanOption) => {
    if (!onAddFlight) return;
    const arrDate = o.flight.arrIST < o.flight.depIST ? addDays(o.date, 1) : o.date;
    onAddFlight({
      id: `p-${o.flight.flightNo.replace(/\W/g, "")}`,
      mode: "flight",
      number: o.flight.flightNo,
      name: o.flight.airlineName,
      from: o.flight.origin,
      to: o.flight.destination,
      fromName: nameOf(o.flight.origin),
      toName: nameOf(o.flight.destination),
      scheduledDep: istIso(o.date, o.flight.depIST),
      scheduledArr: istIso(arrDate, o.flight.arrIST),
    });
    setAdded((s) => new Set(s).add(o.flight.flightNo));
  };

  return (
    <div className="stack">
      <section className="panel" aria-labelledby="plan-h">
        <div className="panel-head">
          <h2 id="plan-h">{t("planTitle")}</h2>
        </div>
        <form
          className="form-grid"
          onSubmit={(e) => {
            e.preventDefault();
            setQ({ from, to, date });
          }}
        >
          <div className="field">
            <label htmlFor="pf">{t("planFrom")}</label>
            <select id="pf" value={from} onChange={(e) => setFrom(e.target.value)}>
              {codes.map((c) => (
                <option key={c} value={c}>
                  {nameOf(c)} ({c})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pt">{t("planTo")}</label>
            <select id="pt" value={to} onChange={(e) => setTo(e.target.value)}>
              {codes.map((c) => (
                <option key={c} value={c}>
                  {nameOf(c)} ({c})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pd">{t("planDate")}</label>
            <input id="pd" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </div>
          <div className="field align-end">
            <button type="submit" className="btn btn-primary">
              {t("planGo")}
            </button>
          </div>
        </form>
      </section>

      <section className="panel" aria-labelledby="clim-h">
        {clim.s === "loading" && <Skeleton h={120} />}
        {clim.s === "error" && <Missing part={t("climTitle", { airport: nameOf(q.from) })} onRetry={retryClim} />}
        {clim.s === "ok" && (
          <ClimStrip
            c={clim.v.data}
            origin={clim.v.origin}
            airport={nameOf(q.from)}
            selHour={selHour}
            flights={options}
            selected={selOpt}
            onSelect={(o) => setSelected(o.flight.flightNo)}
          />
        )}
      </section>

      <section className="panel" aria-labelledby="opts-h" aria-busy={plan.s === "loading"}>
        <div className="panel-head">
          <h2 id="opts-h">
            {nameOf(q.from)} → {nameOf(q.to)}, {dateLabel(q.date, lang)}
          </h2>
          {plan.s === "ok" && <FreshnessBadge freshness="schedule" origin={plan.v.origin} source={null} />}
        </div>
        <p className="small muted mb-3">
          {t("planNote")} {plan.s === "ok" && plan.v.origin === "api" ? t("planNoteSchedule") : ""}
        </p>
        {plan.s === "loading" && (
          <div className="stack-s">
            <Skeleton h={84} />
            <Skeleton h={84} />
            <Skeleton h={84} />
          </div>
        )}
        {plan.s === "error" && <Missing part={t("tabPlan")} onRetry={retryPlan} />}
        {plan.s === "ok" && options.length === 0 && <p>{t("planEmpty")}</p>}
        <ol className="options">
          {(showAll ? options : [...options.slice(0, 3), ...(worstOk && !options.slice(0, 3).includes(worstOk) ? [worstOk] : [])]).map((o) => (
            <li key={`${o.flight.flightNo}-${o.flight.depIST}-${o.rank}`} className="option" aria-current={selOpt === o}>
              <span className="rank" aria-hidden="true">
                {o.rank}
              </span>
              <div className="body">
                <div className="row gap-s">
                  <button type="button" className="linkish times no-underline" onClick={() => setSelected(o.flight.flightNo)} aria-pressed={selOpt === o}>
                    {o.flight.depIST}–{o.flight.arrIST}
                  </button>
                  <strong className="num">{o.flight.flightNo}</strong>
                  <span className="muted small">{o.flight.airlineName}</span>
                  {o === worstOk ? (
                    <span className="tag" data-t="avoid">
                      {t("tag_avoid")}
                    </span>
                  ) : options.indexOf(o) < 3 ? (
                    <span className="tag" data-t="fog-safest">
                      {t("tagSafest3")}
                    </span>
                  ) : null}
                  <span className={`xdot x-${exposureClass(o.exposure.score)}`} aria-hidden="true" />
                </div>
                {o === worstOk && o.exposure.reasons[0] && <p className="small is-risky">{o.exposure.reasons[0]}</p>}
                <div className="exposure">
                  <span>{t("exposureLabel")}</span>
                  <span className="meter" aria-hidden="true">
                    <i style={{ width: `${Math.max(2, o.exposure.score)}%` }} />
                  </span>
                  <strong className="num">{t("exposureOutOf", { n: o.exposure.score })}</strong>
                </div>
                {plan.s === "ok" && plan.v.origin === "api" && (
                  <p className="small">
                    {o.airlineOnTimePct !== null
                      ? t("onTimeRecord", { airline: o.flight.airlineName, airport: nameOf(o.flight.origin), pct: o.airlineOnTimePct })
                      : t("onTimeUnknown")}
                    {o.airlineOnTimePct !== null && <OnTimeMonth o={o} />}
                  </p>
                )}
                <details className="reasons">
                  <summary>{t("howScored")}</summary>
                  <ul>
                    {o.exposure.reasons.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                  {o.airlineOnTimePct !== null && plan.s === "ok" && plan.v.origin === "api" && <OnTimeNote o={o} />}
                </details>
                {onAddFlight && (
                  <div className="row">
                    <button type="button" className="btn btn-ghost btn-compact" onClick={() => add(o)} disabled={added.has(o.flight.flightNo)}>
                      {added.has(o.flight.flightNo) ? t("added") : t("addToTrip")}
                    </button>
                  </div>
                )}
              </div>
            </li>
          ))}
        </ol>
        {options.length > 4 && (
          <button type="button" className="btn btn-ghost mt-3" aria-expanded={showAll} onClick={() => setShowAll((x) => !x)}>
            {showAll ? t("showFewer") : t("showAllN", { n: options.length })}
          </button>
        )}
      </section>
    </div>
  );
}

/** The API may add the month and a note to the on-time figure (fields outside the shared contract). */
/** "2026-01/2026-02" -> "Jan and Feb 2026"; "2025-12" -> "Dec 2025". Months are always named. */
export function monthsLabel(m: string, lang: "en" | "hi"): string {
  const ms = [...m.matchAll(/(\d{4})-(\d{2})/g)].map((x) => ({ y: x[1], mo: x[2] }));
  if (ms.length === 0) return m;
  const name = (mo: string, y: string) =>
    new Intl.DateTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", { month: "short", timeZone: "UTC" }).format(new Date(`${y}-${mo}-15T00:00:00Z`));
  const sameYear = ms.every((x) => x.y === ms[0].y);
  const and = lang === "hi" ? " और " : " and ";
  if (sameYear) return `${ms.map((x) => name(x.mo, x.y)).join(and)} ${ms[0].y}`;
  return ms.map((x) => `${name(x.mo, x.y)} ${x.y}`).join(and);
}

/** Fixed exposure classes for colour: low under 10, medium 10 to 24, high 25 and over. */
export function exposureClass(score: number): "low" | "medium" | "high" {
  return score >= 25 ? "high" : score >= 10 ? "medium" : "low";
}

function OnTimeMonth({ o }: { o: PlanOption }) {
  const { lang } = useI18n();
  const m = o.airlineOnTimeMonth;
  return m ? <span className="muted">, {monthsLabel(m, lang)}</span> : null;
}

function OnTimeNote({ o }: { o: PlanOption }) {
  const { t } = useI18n();
  const note = o.airlineOnTimeNote;
  return (
    <p className="small muted mt-2">
      {t("onTimeNote")} {note}
    </p>
  );
}

function ClimStrip({
  c,
  origin,
  airport,
  selHour,
  flights = [],
  selected,
  onSelect,
}: {
  c: FogClimatology;
  origin: Origin;
  airport: string;
  selHour: number | null;
  flights?: PlanOption[];
  selected?: PlanOption;
  onSelect?: (o: PlanOption) => void;
}) {
  const { t } = useI18n();
  const [hover, setHover] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const W = Math.max(280, useElementWidth(box) || 720);
  const H = W < 500 ? 140 : 160;
  const top = 10;
  const base = H - 26;
  const bw = W / 24;
  const max = Math.max(50, ...c.byHour.map((h) => h.pctBelow550));
  const y = (p: number) => base - ((base - top) * p) / max;
  const focus = hover ?? selHour ?? 8;
  const fh = c.byHour.find((h) => h.hourIST === focus);
  const worst = [...c.byHour].sort((a, b) => b.pctBelow550 - a.pctBelow550)[0];
  return (
    <>
      <div className="panel-head">
        <h2 id="clim-h">{t("climTitle", { airport })}</h2>
        <FreshnessBadge freshness={c.source.freshness} source={c.source} origin={origin} />
      </div>
      <p className="small muted mb-2">
        {t("climBody", { window: c.window, winters: c.winters.join(", ") })}
      </p>
      {/* One keyboard stop for the whole strip: arrow keys move the hour; the drawing itself is decorative. */}
      <div
        ref={box}
        role="slider"
        tabIndex={0}
        aria-label={t("climTitle", { airport })}
        aria-valuemin={0}
        aria-valuemax={23}
        aria-valuenow={focus}
        aria-valuetext={fh ? t("climRead", { hour: String(fh.hourIST).padStart(2, "0"), pct: fh.pctBelow550 }) : undefined}
        className="clim-slider"
        onKeyDown={(e) => {
          const step = e.key === "ArrowRight" || e.key === "ArrowUp" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowDown" ? -1 : 0;
          if (e.key === "Home") setHover(0);
          else if (e.key === "End") setHover(23);
          else if (step) setHover((focus + step + 24) % 24);
          else return;
          e.preventDefault();
        }}
      >
      <svg className="clim" width={W} height={H} viewBox={`0 0 ${W} ${H}`} aria-hidden="true">
        {c.byHour.map((h) => (
          <g key={h.hourIST}>
            <rect className="bar550" x={h.hourIST * bw + 2} y={y(h.pctBelow550)} width={bw - 4} height={base - y(h.pctBelow550)} rx={2} />
            <rect className="bar200" x={h.hourIST * bw + 2} y={y(h.pctBelow200)} width={bw - 4} height={base - y(h.pctBelow200)} rx={2} />
            {h.hourIST % (W < 500 ? 6 : 3) === 0 && (
              <text x={h.hourIST * bw + bw / 2} y={base + 16} textAnchor="middle">
                {String(h.hourIST).padStart(2, "0")}
              </text>
            )}
            <rect
              className="hit"
              x={h.hourIST * bw}
              y={0}
              width={bw}
              height={H}
              onMouseEnter={() => setHover(h.hourIST)}
              onClick={() => setHover(h.hourIST)}
            />
          </g>
        ))}
        {/* Every scheduled flight of the day as a dot at its departure time, above the fog history,
            coloured by its fog exposure. Dots in the same hour stack upwards. */}
        {(() => {
          const perHour: Record<number, number> = {};
          return flights.map((o) => {
            const [hh, mm] = o.flight.depIST.split(":").map(Number);
            const n = (perHour[hh] = (perHour[hh] ?? 0) + 1) - 1;
            const cx = (hh + mm / 60) * bw;
            const cy = top + 2 + n * 9;
            if (cy > base - 6) return null;
            return (
              <circle
                key={`${o.flight.flightNo}-${o.flight.depIST}`}
                cx={Math.min(W - 5, Math.max(5, cx))}
                cy={cy}
                r={o === selected ? 5.5 : 4}
                className={`fdot x-${exposureClass(o.exposure.score)}${o === selected ? " sel-dot" : ""}`}
                onClick={() => onSelect?.(o)}
              />
            );
          });
        })()}
        {focus !== null && <rect className="sel" x={focus * bw + 1} y={top - 6} width={bw - 2} height={base - top + 8} rx={3} pointerEvents="none" />}
        <line x1={0} x2={W} y1={base} y2={base} stroke="var(--line)" />
      </svg>
      </div>
      <div className="legend pt-legend">
        <span className="sw">
          <i className="sw-550" /> {t("climLegend550")}
        </span>
        <span className="sw">
          <i className="sw-200" /> {t("climLegend200")}
        </span>
        {flights.length > 0 && (
          <span className="sw sw-wide">
            {t("dayChartLegend")}: <i className="lg-dot x-low" /> {t("xLow")} <i className="lg-dot x-medium" /> {t("xMedium")}{" "}
            <i className="lg-dot x-high" /> {t("xHigh")}
          </span>
        )}
      </div>
      {fh && (
        <p className="mt-2 lead">
          {t("climRead", { hour: String(fh.hourIST).padStart(2, "0"), pct: fh.pctBelow550 })}
        </p>
      )}
      {selHour !== null && (
        <p className="small muted mt-1">{t("yourFlightAt", { time: selected?.flight.depIST ?? `${String(selHour).padStart(2, "0")}:00` })}</p>
      )}
      {worst && worst.hourIST !== fh?.hourIST && (
        <p className="muted mt-1">
          {t("climWorst", { hour: String(worst.hourIST).padStart(2, "0"), pct: worst.pctBelow550 })}
        </p>
      )}
    </>
  );
}

// ---------- Airport pulse ----------

export function PulseStage() {
  const { t } = useI18n();
  const [k, setK] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setK((x) => x + 1), 60_000);
    return () => clearInterval(id);
  }, []);
  const { lang } = useI18n();
  const [p, retry] = useLoad<Pulse>(() => api.pulse("DEL", lang), [k, lang]);
  const [shown, setShown] = useState<Load<Pulse>>({ s: "loading" });
  // Keep the last good strip on screen while a refresh is in flight.
  useEffect(() => {
    if (p.s !== "loading") setShown(p);
  }, [p]);
  return (
    <section className="panel" aria-labelledby="pulse-h">
      <div className="panel-head">
        <h2 id="pulse-h">{t("pulseTitle")}</h2>
        {shown.s === "ok" && <FreshnessBadge freshness={shown.v.data.freshness} source={shown.v.data.source} origin={shown.v.origin} />}
      </div>
      <p className="small muted mb-3 measure">
        {t("pulseBody")}
      </p>
      {shown.s === "loading" && <Skeleton h={140} />}
      {shown.s === "error" && <Missing part={t("tabPulse")} onRetry={retry} />}
      {shown.s === "ok" && <PulseChart p={shown.v.data} />}
    </section>
  );
}

function PulseChart({ p }: { p: Pulse }) {
  const { t } = useI18n();
  const box = useRef<HTMLDivElement>(null);
  const measured = useElementWidth(box);
  if (p.buckets.length === 0) return <p>{t("pulseEmpty")}</p>;
  const W = Math.max(280, measured || 720);
  const H = 170;
  const mid = 80;
  const max = Math.max(4, ...p.buckets.map((b) => Math.max(b.landings, b.takeoffs)));
  const bw = W / p.buckets.length;
  const s = (n: number) => (60 * n) / max;
  const last = p.buckets[p.buckets.length - 1];
  // Before the counter has enough positions every bucket is zero; say that instead of drawing a dead airport.
  if (p.buckets.every((b) => b.landings === 0 && b.takeoffs === 0)) {
    return (
      <div className="empty" role="status">
        <p>{t("pulseCollecting")}</p>
        {p.note && <p className="small muted mt-2">{p.note}</p>}
      </div>
    );
  }
  // "Fewer than usual" is only said against a baseline the API has measured; until then, say it is being collected.
  const baseline = last.baseline;
  return (
    <>
      {baseline ? (
        <p className="small">
          {t("pulseBaseline", { n: baseline.landingsPer15 })}
          {last.landings < baseline.landingsPer15 * 0.6 ? ` ${t("pulseBelowBaseline")}` : ""}
        </p>
      ) : (
        <p className="small muted">
          {t("pulseNoBaseline")}
          {last.baselineNote ? ` ${last.baselineNote}` : ""}
        </p>
      )}
      <p className="small muted">{t("lastQuarter")}</p>
      <div className="conn-nums mb-3">
        <div>
          <span className="numlabel">{t("landings")}</span>
          <span className="bignum">{last.landings}</span>
        </div>
        <div>
          <span className="numlabel">{t("takeoffs")}</span>
          <span className="bignum">{last.takeoffs}</span>
        </div>
        <div>
          <span className="numlabel">{t("holding")}</span>
          <span className="bignum">{p.holding}</span>
        </div>
      </div>
      <div ref={box}>
      <svg className="pulse-svg" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${p.buckets.map((b) => `${formatIST(b.start)}: ${t("landings")} ${b.landings}, ${t("takeoffs")} ${b.takeoffs}`).join("; ")}. ${t("holding")}: ${p.holding}.`}>
        {p.buckets.map((b, i) => (
          <g key={b.start}>
            <rect className="land" x={i * bw + 6} y={mid - s(b.landings)} width={bw - 12} height={s(b.landings)} rx={3} />
            <rect className="off" x={i * bw + 6} y={mid + 2} width={bw - 12} height={s(b.takeoffs)} rx={3} />
            <text x={i * bw + bw / 2} y={mid - s(b.landings) - 4} textAnchor="middle" className="fill-ink">
              {b.landings}
            </text>
            {i % 2 === 0 && (
              <text x={i * bw + bw / 2} y={H - 4} textAnchor="middle">
                {formatIST(b.start)}
              </text>
            )}
          </g>
        ))}
        <text x={4} y={12}>
          {t("landings")}
        </text>
        <text x={4} y={mid + 16}>
          {t("takeoffs")}
        </text>
        <line x1={0} x2={W} y1={mid + 1} y2={mid + 1} stroke="var(--line)" />
      </svg>
      </div>
      {p.note && <p className="small muted mt-2">{p.note}</p>}
      {p.source?.label && <p className="small muted">{p.source.label}</p>}
    </>
  );
}

// ---------- Rights ----------

export function RightsStage({ applied, now }: { applied: { rule: Rule; applies: "now" | "if-it-happens"; deadline: string | null }[]; now: number }) {
  const { t, lang } = useI18n();
  const [rules, retry] = useLoad<Rule[]>(() => api.rules(lang), [lang]);
  const [filter, setFilter] = useState<"all" | "train" | "flight">("all");
  const merged = useMemo(() => {
    const base = rules.s === "ok" ? rules.v.data : [];
    // A rule can apply once per leg (two trains): keep the entry that matters most, "now" first, then the
    // soonest deadline still ahead.
    const byId = new Map<string, (typeof applied)[number]>();
    const score = (a: (typeof applied)[number]) =>
      (a.applies === "now" ? 0 : 1e15) + (a.deadline && toMs(a.deadline) > now ? toMs(a.deadline) : 9e14);
    for (const a of applied) {
      const cur = byId.get(a.rule.id);
      if (!cur || score(a) < score(cur)) byId.set(a.rule.id, a);
    }
    const all = [...base, ...[...byId.values()].filter((a) => !base.some((r) => r.id === a.rule.id)).map((a) => a.rule)];
    return all
      .map((r) => ({ rule: r, ap: byId.get(r.id) }))
      .sort((x, y) => (x.ap?.applies === "now" ? 0 : x.ap ? 1 : 2) - (y.ap?.applies === "now" ? 0 : y.ap ? 1 : 2));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rules, applied, Math.floor(now / 60_000)]);
  const shown = merged.filter((m) => filter === "all" || m.rule.mode === filter);
  // Hindi rule text comes from the data file (Rule.hi); the quote stays in the source's own words.
  const rt = (r: Rule) => (lang === "hi" && r.hi ? { ...r, ...r.hi } : r);
  const origin = rules.s === "ok" ? rules.v.origin : "sample";
  return (
    <section className="panel" aria-labelledby="rights-h">
      <div className="panel-head">
        <h2 id="rights-h">{t("rightsTitle")}</h2>
        <div className="seg" role="group" aria-label={t("rightsTitle")}>
          {(["all", "train", "flight"] as const).map((f) => (
            <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}>
              {t(f === "all" ? "rulesFilterAll" : f === "train" ? "rulesFilterTrain" : "rulesFilterFlight")}
            </button>
          ))}
        </div>
      </div>
      <p className="small muted mb-3 measure">
        {t("rightsBody")} {origin === "api" ? t("rightsBodyQuoted") : ""}
      </p>
      {rules.s === "loading" && (
        <div className="stack-s">
          <Skeleton h={120} />
          <Skeleton h={120} />
        </div>
      )}
      {rules.s === "error" && <Missing part={t("tabRights")} onRetry={retry} />}
      <ul className="rules">
        {shown.map(({ rule, ap }) => (
          <li key={rule.id} className={`rule${rule.status === "unsettled" ? " unsettled" : ""}`}>
            <div className="row gap-xs">
              {ap && <span className={`tag ${ap.applies === "now" ? "is-risky" : "is-muted"}`}>{ap.applies === "now" ? t("appliesNow") : t("appliesIf")}</span>}
              <span className="small muted">{rule.mode === "train" ? t("train") : t("flight")}</span>
              {rule.status === "unsettled" && <span className="tag is-tight">{t("unsettled")}</span>}
            </div>
            <h3 lang={lang === "hi" && !rule.hi ? "en" : undefined}>{sentence(rt(rule).situation)}</h3>
            <p>
              <strong>{sentence(rt(rule).entitlement)}</strong> {sentence(rt(rule).action)}
            </p>
            {ap?.deadline && toMs(ap.deadline) > now ? (
              <Countdown deadline={ap.deadline} now={now} title={rt(rule).action} />
            ) : ap?.deadline ? (
              <p className="small muted">{t("deadlinePassed")}</p>
            ) : rule.deadline.kind === "none" ? (
              <p className="small muted">{t("deadlineNone")}</p>
            ) : null}
            <blockquote lang="en">
              <span className="small muted block">
                {origin === "api" ? t("ruleQuote") : t("ruleQuoteSample")}
              </span>
              “{rule.quote}”
            </blockquote>
            {rule.status === "unsettled" && (
              <details className="reasons" open={filter !== "all"}>
                <summary>{t("unsettledBody")}</summary>
                <div className="both mt-2">
                  <div>
                    <strong className="small">{t("oneReading")}:</strong> {sentence(rt(rule).entitlement)} {sentence(rt(rule).action)}
                  </div>
                  {rule.caveat && (
                    <div>
                      <strong className="small">{t("otherReading")}:</strong> {rt(rule).caveat}
                    </div>
                  )}
                </div>
              </details>
            )}
            <div className="rule-meta">
              <FreshnessBadge freshness={rule.source.freshness} source={rule.source} origin={origin} />
              <SourceLink url={rule.source.url}>
                {safeUrl(rule.source.url) ? (rule.status === "unsettled" ? t("confirmOfficial") : t("ruleSource")) : rule.source.label}
              </SourceLink>
              {rule.source.asOf && <span>{t("ruleDated", { date: dateLabel(rule.source.asOf, lang) })}</span>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

