import { useEffect, useMemo, useRef, useState } from "react";
import { useElementWidth } from "../lib/hooks";
import type { Airport, FogClimatology, Leg, Origin, PlanOption, Pulse, Rule, Sourced } from "../api/types";
import { api } from "../api/client";
import { dateLabel, useI18n } from "../i18n/i18n";
import type { StringKey } from "../i18n/strings";
import { addDays, formatIST, istDate, istIso, toMs } from "../lib/time";
import { Countdown, FreshnessBadge, Missing, Skeleton, safeUrl } from "../components/ui";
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
  const [plan, retryPlan] = useLoad<PlanOption[]>(() => api.plan(q.from, q.to, q.date), [q.from, q.to, q.date]);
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
    <div style={{ display: "grid", gap: 14 }}>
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
          <div className="field" style={{ alignContent: "end" }}>
            <button type="submit" className="btn btn-primary">
              {t("planGo")}
            </button>
          </div>
        </form>
      </section>

      <section className="panel" aria-labelledby="clim-h">
        {clim.s === "loading" && <Skeleton h={120} />}
        {clim.s === "error" && <Missing part={t("climTitle", { airport: nameOf(q.from) })} onRetry={retryClim} />}
        {clim.s === "ok" && <ClimStrip c={clim.v.data} origin={clim.v.origin} airport={nameOf(q.from)} selHour={selHour} />}
      </section>

      <section className="panel" aria-labelledby="opts-h" aria-busy={plan.s === "loading"}>
        <div className="panel-head">
          <h2 id="opts-h">
            {nameOf(q.from)} → {nameOf(q.to)}, {dateLabel(q.date, lang)}
          </h2>
          {plan.s === "ok" && <FreshnessBadge freshness="schedule" origin={plan.v.origin} source={null} />}
        </div>
        <p className="small muted" style={{ marginBottom: 12 }}>
          {t("planNote")} {plan.s === "ok" && plan.v.origin === "api" ? t("planNoteSchedule") : ""}
        </p>
        {plan.s === "loading" && (
          <div style={{ display: "grid", gap: 10 }}>
            <Skeleton h={84} />
            <Skeleton h={84} />
            <Skeleton h={84} />
          </div>
        )}
        {plan.s === "error" && <Missing part={t("tabPlan")} onRetry={retryPlan} />}
        {plan.s === "ok" && options.length === 0 && <p>{t("planEmpty")}</p>}
        <ol className="options">
          {(showAll ? options : options.slice(0, 6)).map((o) => (
            <li key={`${o.flight.flightNo}-${o.flight.depIST}-${o.rank}`} className="option" aria-current={selOpt === o}>
              <span className="rank" aria-hidden="true">
                {o.rank}
              </span>
              <div className="body">
                <div className="row" style={{ gap: 10 }}>
                  <button type="button" className="linkish times" onClick={() => setSelected(o.flight.flightNo)} style={{ textDecoration: "none" }} aria-pressed={selOpt === o}>
                    {o.flight.depIST}–{o.flight.arrIST}
                  </button>
                  <strong className="num">{o.flight.flightNo}</strong>
                  <span className="muted small">{o.flight.airlineName}</span>
                  {o.tag && (
                    <span className="tag" data-t={o.tag}>
                      {t(`tag_${o.tag.replace("-", "_")}` as StringKey)}
                    </span>
                  )}
                </div>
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
                    <button type="button" className="btn btn-ghost" style={{ minHeight: 40 }} onClick={() => add(o)} disabled={added.has(o.flight.flightNo)}>
                      {added.has(o.flight.flightNo) ? t("added") : t("addToTrip")}
                    </button>
                  </div>
                )}
              </div>
            </li>
          ))}
        </ol>
        {options.length > 6 && (
          <button type="button" className="btn btn-ghost" style={{ marginTop: 12 }} aria-expanded={showAll} onClick={() => setShowAll((x) => !x)}>
            {showAll ? t("showFewer") : t("showAllN", { n: options.length })}
          </button>
        )}
      </section>
    </div>
  );
}

/** The API may add the month and a note to the on-time figure (fields outside the shared contract). */
function OnTimeMonth({ o }: { o: PlanOption }) {
  const { lang } = useI18n();
  const m = o.airlineOnTimeMonth;
  return m ? <span className="muted">, {dateLabel(`${m}-15`, lang).replace(/^\d+\s/, "")}</span> : null;
}

function OnTimeNote({ o }: { o: PlanOption }) {
  const { t } = useI18n();
  const note = o.airlineOnTimeNote;
  return (
    <p className="small muted" style={{ marginTop: 6 }}>
      {t("onTimeNote")} {note}
    </p>
  );
}

function ClimStrip({ c, origin, airport, selHour }: { c: FogClimatology; origin: Origin; airport: string; selHour: number | null }) {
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
      <p className="small muted" style={{ marginBottom: 8 }}>
        {t("climBody", { window: c.window, winters: c.winters.join(", ") })}
      </p>
      <div ref={box}>
      <svg className="clim" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("climTitle", { airport })}>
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
              tabIndex={0}
              aria-label={t("climRead", { hour: String(h.hourIST).padStart(2, "0"), pct: h.pctBelow550 })}
              onMouseEnter={() => setHover(h.hourIST)}
              onFocus={() => setHover(h.hourIST)}
              onMouseLeave={() => setHover(null)}
              onBlur={() => setHover(null)}
            />
          </g>
        ))}
        {focus !== null && <rect className="sel" x={focus * bw + 1} y={top - 6} width={bw - 2} height={base - top + 8} rx={3} pointerEvents="none" />}
        <line x1={0} x2={W} y1={base} y2={base} stroke="var(--line)" />
      </svg>
      </div>
      <div className="legend" style={{ padding: "6px 0 0" }}>
        <span className="sw">
          <i style={{ height: 12 }} /> {t("climLegend550")}
        </span>
        <span className="sw">
          <i style={{ height: 12, background: "var(--ink)", opacity: 0.75 }} /> {t("climLegend200")}
        </span>
      </div>
      {fh && (
        <p aria-live="polite" style={{ marginTop: 8, fontSize: "var(--step-1)" }}>
          {t("climRead", { hour: String(fh.hourIST).padStart(2, "0"), pct: fh.pctBelow550 })}
        </p>
      )}
      {worst && worst.hourIST !== fh?.hourIST && (
        <p className="muted" style={{ marginTop: 4 }}>
          {t("climWorst", { hour: String(worst.hourIST).padStart(2, "0"), pct: worst.pctBelow550 })}
        </p>
      )}
    </>
  );
}

// ---------- Airport pulse ----------

export function PulseStage({ now }: { now: number }) {
  const { t } = useI18n();
  const [k, setK] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setK((x) => x + 1), 60_000);
    return () => clearInterval(id);
  }, []);
  const [p, retry] = useLoad<Pulse>(() => api.pulse("DEL"), [k]);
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
      <p className="small muted" style={{ marginBottom: 12, maxWidth: "62ch" }}>
        {t("pulseBody")}
      </p>
      {shown.s === "loading" && <Skeleton h={140} />}
      {shown.s === "error" && <Missing part={t("tabPulse")} onRetry={retry} />}
      {shown.s === "ok" && <PulseChart p={shown.v.data} now={now} />}
    </section>
  );
}

function PulseChart({ p, now }: { p: Pulse; now: number }) {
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
  return (
    <>
      <div className="conn-nums" style={{ marginBottom: 12 }}>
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
      <svg className="pulse-svg" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${t("landings")}: ${p.buckets.map((b) => `${formatIST(b.start)} ${b.landings}`).join(", ")}`}>
        {p.buckets.map((b, i) => (
          <g key={b.start}>
            <rect className="land" x={i * bw + 6} y={mid - s(b.landings)} width={bw - 12} height={s(b.landings)} rx={3} />
            <rect className="off" x={i * bw + 6} y={mid + 2} width={bw - 12} height={s(b.takeoffs)} rx={3} />
            <text x={i * bw + bw / 2} y={mid - s(b.landings) - 4} textAnchor="middle" style={{ fill: "var(--ink)" }}>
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
        <text x={4} y={mid + 76}>
          {t("takeoffs")}
        </text>
        <line x1={0} x2={W} y1={mid + 1} y2={mid + 1} stroke="var(--line)" />
      </svg>
      </div>
      {p.note && <p className="small muted" style={{ marginTop: 8 }}>{p.note}</p>}
      {p.source?.label && <p className="small muted">{p.source.label}</p>}
      <span className="sr-only">{formatIST(now)}</span>
    </>
  );
}

// ---------- Rights ----------

export function RightsStage({ applied, now }: { applied: { rule: Rule; applies: "now" | "if-it-happens"; deadline: string | null }[]; now: number }) {
  const { t, lang } = useI18n();
  const [rules, retry] = useLoad<Rule[]>(() => api.rules(), []);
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
      <p className="small muted" style={{ marginBottom: 12, maxWidth: "62ch" }}>
        {t("rightsBody")} {origin === "api" ? t("rightsBodyQuoted") : ""}
      </p>
      {rules.s === "loading" && (
        <div style={{ display: "grid", gap: 10 }}>
          <Skeleton h={120} />
          <Skeleton h={120} />
        </div>
      )}
      {rules.s === "error" && <Missing part={t("tabRights")} onRetry={retry} />}
      <ul className="rules">
        {shown.map(({ rule, ap }) => (
          <li key={rule.id} className={`rule${rule.status === "unsettled" ? " unsettled" : ""}`}>
            <div className="row" style={{ gap: 8 }}>
              {ap && <span className="tag" style={{ color: ap.applies === "now" ? "var(--risky)" : "var(--muted)" }}>{ap.applies === "now" ? t("appliesNow") : t("appliesIf")}</span>}
              <span className="small muted">{rule.mode === "train" ? t("train") : t("flight")}</span>
              {rule.status === "unsettled" && <span className="tag" style={{ color: "var(--tight)" }}>{t("unsettled")}</span>}
            </div>
            <h3>{sentence(rule.situation)}</h3>
            <p>
              <strong>{sentence(rule.entitlement)}</strong> {sentence(rule.action)}
            </p>
            {ap?.deadline && toMs(ap.deadline) > now ? (
              <Countdown deadline={ap.deadline} now={now} title={rule.action} />
            ) : ap?.deadline ? (
              <p className="small muted">{t("deadlinePassed")}</p>
            ) : rule.deadline.kind === "none" ? (
              <p className="small muted">{t("deadlineNone")}</p>
            ) : null}
            <blockquote lang="en">
              <span className="small muted" style={{ display: "block" }}>
                {origin === "api" ? t("ruleQuote") : t("ruleQuoteSample")}
              </span>
              “{rule.quote}”
            </blockquote>
            {rule.status === "unsettled" && (
              <details className="reasons" open={filter !== "all"}>
                <summary>{t("unsettledBody")}</summary>
                <div className="both" style={{ marginTop: 8 }}>
                  <div>
                    <strong className="small">{t("ruleQuote")}:</strong> {sentence(rule.entitlement)} {sentence(rule.action)}
                  </div>
                  {rule.caveat && (
                    <div>
                      <strong className="small">{t("otherReading")}:</strong> {rule.caveat}
                    </div>
                  )}
                </div>
              </details>
            )}
            <div className="rule-meta">
              <FreshnessBadge freshness={rule.source.freshness} source={rule.source} origin={origin} />
              {safeUrl(rule.source.url) ? (
                <a href={safeUrl(rule.source.url)!} target="_blank" rel="noopener noreferrer">
                  {rule.status === "unsettled" ? t("confirmOfficial") : t("ruleSource")}
                </a>
              ) : (
                <span>{rule.source.label}</span>
              )}
              {rule.source.asOf && <span>{t("ruleDated", { date: dateLabel(rule.source.asOf, lang) })}</span>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

