import { useEffect, useId, useRef, useState } from "react";
import type { Action, Assumption, Connection, Leg, LegStatus, Origin, TripAssessment, Verdict } from "../api/types";
import type { ExplainResult } from "../api/types";
import { ApiError, api } from "../api/client";
import { place, useI18n } from "../i18n/i18n";
import type { StringKey } from "../i18n/strings";
import { addDays, formatIST, istIso, toMs } from "../lib/time";
import { ModeIcon } from "./Icons";
import { STATION_AIRPORT, placeName } from "../mocks/places";

/** Fog rows in the order the traveller meets each place. Unknown places keep the API's order at the end. */
export function orderFog<T extends { airport: { iata: string } }>(fog: T[], legs: Leg[]): T[] {
  const seq: string[] = [];
  for (const l of legs) for (const c of [l.from, l.to]) {
    const ap = fog.some((f) => f.airport.iata === c) ? c : Object.hasOwn(STATION_AIRPORT, c) ? STATION_AIRPORT[c] : undefined;
    if (ap && !seq.includes(ap)) seq.push(ap);
  }
  const rank = (i: string) => (seq.includes(i) ? seq.indexOf(i) : 99);
  return [...fog].sort((a, b) => rank(a.airport.iata) - rank(b.airport.iata));
}

/** Join a sentence that may or may not end in a full stop. */
export const sentence = (s: string) => (/[.!?।]$/.test(s.trim()) ? s.trim() : `${s.trim()}.`);
import { Countdown, FreshnessBadge, Signal, Skeleton, SourceLink, safeUrl, useUi } from "./ui";
import { WHATIF_MAX, WHATIF_STEP, whatIf } from "../lib/whatif";
import { shorten } from "../lib/explain";

/** The API headline starts with the verdict word ("Tight: ..."); the card already shows it large. */
export function withoutVerdictPrefix(text: string, word: string): string {
  const i = text.indexOf(":");
  if (i > 0 && i < 30) {
    const head = text.slice(0, i).trim().toLowerCase();
    if (head === word.toLowerCase() || ["safe", "tight", "risky", "सुरक्षित", "समय कम", "कम समय", "जोखिम भरा", "जोखिम"].includes(head)) {
      const rest = text.slice(i + 1).trim();
      return rest.charAt(0).toUpperCase() + rest.slice(1);
    }
  }
  return text;
}

/** The API calls the illustrative train "Example" inside its sentences; show it as a labelled example. */
export function localizeExample(text: string, label: string): string {
  return text.replace(/\bExample\b/g, label);
}

/** The API names an illustrative train "Example"; show it as a labelled example instead of a number. */
export function legNumber(number: string, t: (k: "exampleTrain") => string): string {
  return number === "Example" ? t("exampleTrain") : number;
}

export function VerdictCard({
  a,
  origin,
  example,
  whatIf: wi,
}: {
  a: TripAssessment;
  origin: Origin;
  example?: boolean;
  /** Set while the what-if slider assumes a delay: the card shows that verdict, marked as a what-if. */
  whatIf?: { verdict: Verdict; minutes: number };
}) {
  const { t } = useI18n();
  const v = wi ? wi.verdict : a.headline.verdict;
  const word = t(`verdict_${v}` as StringKey);
  return (
    <section className="verdict" data-v={v} aria-label={t("verdictLabel", { verdict: word })}>
      <Signal verdict={v} />
      <div>
        <div className="verdict-word" aria-hidden="true">
          {word}
        </div>
        {wi ? (
          <p className="verdict-text">
            <span className="badge badge-whatif">{t("whatIfBadge")}</span> {t("whatIfHeadline", { n: wi.minutes })}
          </p>
        ) : (
          <p className="verdict-text">{localizeExample(withoutVerdictPrefix(a.headline.text, word), t("exampleTrain"))}</p>
        )}
      </div>
      <div className="verdict-meta small muted">
        {wi ? (
          <span className="badge badge-whatif">{t("whatIfBadge")}</span>
        ) : (
          <FreshnessBadge freshness={origin === "api" ? (a.statuses.some((s) => s.freshness === "live") ? "live" : "forecast") : "sample"} origin={origin} source={a.sources[0]} />
        )}
        <span className="num">{t("asOf", { time: formatIST(a.generatedAt) })}</span>
        {example && <span>{t("exampleNote")}</span>}
      </div>
    </section>
  );
}

export function ConnectionMath({
  c: real,
  legs,
  assumptions = [],
  delay = 0,
  onDelay,
}: {
  c: Connection;
  legs: Leg[];
  assumptions?: Assumption[];
  delay?: number;
  onDelay?: (minutes: number) => void;
}) {
  const { t, lang } = useI18n();
  const { announce } = useUi();
  const [open, setOpen] = useState(false);
  const id = useId();
  const b = legs.find((l) => l.id === real.toLegId);
  const fromLeg = legs.find((l) => l.id === real.fromLegId);
  const where = place(b?.fromName, lang) || b?.from || "";
  const w = whatIf(real, delay, assumptions);
  const c = { ...real, verdict: w.verdict, bufferMinutes: w.bufferMinutes };
  const spare = w.spareMinutes;
  const legName = fromLeg ? legNumber(fromLeg.number, t) : "";
  const describe = (d: number) => {
    const x = whatIf(real, d, assumptions);
    return t("whatIfValue", {
      n: d,
      verdict: t(`verdict_${x.verdict}` as StringKey),
      spare: x.spareMinutes === null ? "?" : x.spareMinutes,
    });
  };
  // Tell screen readers only when the verdict changes, not on every 5-minute step.
  const lastVerdict = useRef(w.verdict);
  useEffect(() => {
    if (w.verdict !== lastVerdict.current) {
      lastVerdict.current = w.verdict;
      if (delay > 0) announce(describe(delay));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [w.verdict]);
  return (
    <div className="panel">
      <div className="panel-head">
        <h2>{t("connectionAt", { place: where })}</h2>
        <span className="row small gap-xs">
          <Signal verdict={c.verdict} small />
          <strong>{t(`verdict_${c.verdict}` as StringKey)}</strong>
        </span>
      </div>
      <div className="conn-nums">
        <div>
          <span className="numlabel">{t("buffer")}</span>
          <span className="bignum">
            {c.bufferMinutes ?? "?"}
            <small>{t("minUnit")}</small>
          </span>
        </div>
        <span className="op" aria-hidden="true">−</span>
        <div>
          <span className="numlabel">{t("needed")}</span>
          <span className="bignum">
            {c.neededMinutes}
            <small>{t("minUnit")}</small>
          </span>
        </div>
        {spare !== null && (
          <>
            <span className="op" aria-hidden="true">=</span>
            <div>
              <span className="numlabel">{t("spare")}</span>
              <span className={`bignum${spare < 0 ? " is-risky" : ""}`}>
                {spare > 0 ? "+" : ""}
                {spare}
                <small>{t("minUnit")}</small>
              </span>
            </div>
          </>
        )}
      </div>
      {onDelay && real.bufferMinutes !== null && (
        <div className={`whatif${delay > 0 ? " on" : ""}`}>
          <div className="row gap-xs">
            <span className="badge badge-whatif">{t("whatIfBadge")}</span>
            <label htmlFor={`${id}-wi`} className="small">
              {t("whatIfLabel", { leg: legName })}
            </label>
            <output htmlFor={`${id}-wi`} className="num whatif-value">
              {t("minutesShort", { n: delay })}
            </output>
          </div>
          <input
            id={`${id}-wi`}
            type="range"
            min={0}
            max={WHATIF_MAX}
            step={WHATIF_STEP}
            value={delay}
            aria-valuetext={describe(delay)}
            onChange={(e) => onDelay(Number(e.target.value))}
          />
          <div className="row small muted whatif-scale" aria-hidden="true">
            <span>0</span>
            <span className="ml-auto">{WHATIF_MAX}</span>
          </div>
          {delay > 0 && (
            <button type="button" className="btn btn-ghost btn-compact" onClick={() => onDelay(0)}>
              {t("whatIfReset")}
            </button>
          )}
        </div>
      )}
      <button type="button" className="linkish small mt-3" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? t("hideMath") : t("showMath")}
      </button>
      {open && (
        <ol className="math">
          {c.arithmetic.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ol>
      )}
      {open && assumptions.length > 0 && (
        <div className="mt-3">
          <h3 className="small">{t("assumptionsTitle")}</h3>
          <ul className="bullets small mt-1">
            {assumptions.map((a) => (
              <li key={a.id}>{a.text}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function ActionsList({ actions, now }: { actions: Action[]; now: number }) {
  const { t } = useI18n();
  const ordered = [...actions].sort((a, b) => {
    const u = ["now", "soon", "later", "info"];
    const du = u.indexOf(a.urgency) - u.indexOf(b.urgency);
    if (du) return du;
    return (a.deadline ? toMs(a.deadline) : Infinity) - (b.deadline ? toMs(b.deadline) : Infinity);
  });
  return (
    <section className="panel" aria-labelledby="actions-h">
      <div className="panel-head">
        <h2 id="actions-h">{t("actionsTitle")}</h2>
      </div>
      {ordered.length === 0 && <p className="muted">{t("noActions")}</p>}
      <ol className="actions">
        {ordered.map((a, i) => (
          <li key={a.id} className="action" data-u={a.urgency}>
            <span className="step" aria-hidden="true">
              {i + 1}
            </span>
            <div>
              {!a.deadline && <span className="urg">{t(`urgency_${a.urgency}` as StringKey)}</span>}
              <h3>{localizeExample(a.title, t("exampleTrain"))}</h3>
              {a.detail && <p>{localizeExample(a.detail, t("exampleTrain"))}</p>}
              {a.link && safeUrl(a.link.url) && (
                <p>
                  <SourceLink url={a.link.url}>{a.link.label}</SourceLink>
                </p>
              )}
            </div>
            {a.deadline && <Countdown deadline={a.deadline} now={now} title={a.title} />}
          </li>
        ))}
      </ol>
    </section>
  );
}

export function LegsList({ a, origin, onRemove, readOnly, illustrative }: { a: TripAssessment; origin: Origin; onRemove?: (id: string) => void; readOnly?: boolean; illustrative?: string[] }) {
  const { t } = useI18n();
  return (
    <section className="panel" aria-labelledby="legs-h">
      <div className="panel-head">
        <h2 id="legs-h">{t("legsTitle")}</h2>
      </div>
      <ul className="legs">
        {a.legs.map((l, i) => (
          <LegCard
            key={l.id}
            leg={l}
            n={i + 1}
            status={a.statuses.find((s) => s.legId === l.id)}
            exposure={a.exposures.find((e) => e.legId === l.id)?.exposure}
            origin={origin}
            illustrative={illustrative?.includes(l.id)}
            onRemove={!readOnly && onRemove ? () => onRemove(l.id) : undefined}
          />
        ))}
      </ul>
    </section>
  );
}

function LegCard({
  leg,
  n,
  status,
  exposure,
  origin,
  illustrative,
  onRemove,
}: {
  leg: Leg;
  n: number;
  status?: LegStatus;
  exposure?: TripAssessment["exposures"][number]["exposure"];
  origin: Origin;
  illustrative?: boolean;
  onRemove?: () => void;
}) {
  const { t, lang } = useI18n();
  const st = status?.state ?? "unknown";
  const dep = status?.expectedDep ?? leg.scheduledDep;
  const arr = status?.expectedArr ?? leg.scheduledArr;
  const depMoved = !!status?.expectedDep && status.expectedDep !== leg.scheduledDep;
  const arrMoved = !!status?.expectedArr && status.expectedArr !== leg.scheduledArr;
  return (
    <li className="leg">
      <div className="leg-top">
        <ModeIcon mode={leg.mode} title={leg.mode === "train" ? t("train") : t("flight")} />
        <strong className="num">{legNumber(leg.number, t)}</strong>
        {leg.name && <span className="muted small">{leg.name}</span>}
        {/* "No live status" is already said by the freshness badge; show the state only when it is known. */}
        {st !== "unknown" && (
          <span className="state" data-s={st}>
            {st === "delayed" && status?.delayMinutes ? t("delayBy", { n: status.delayMinutes }) : t(`state_${st.replace("-", "_")}` as StringKey)}
          </span>
        )}
        {illustrative ? (
          <span className="badge badge-example">{t("exampleTime")}</span>
        ) : (
          <FreshnessBadge freshness={status?.freshness ?? "schedule"} source={status?.source} origin={origin} />
        )}
        {onRemove && (
          <button type="button" className="linkish small muted ml-auto" onClick={onRemove}>
            {t("removeLeg", { n })}
          </button>
        )}
      </div>
      <div className="leg-route">
        <div>
          <div className="t">
            {formatIST(dep)}
            {depMoved && (
              <s>
                <span className="sr-only">{t("scheduledWas")} </span>
                {formatIST(leg.scheduledDep)}
              </s>
            )}
          </div>
          <div className="code">
            {leg.fromName ? `${place(leg.fromName, lang)} (${leg.from})` : leg.from}
          </div>
        </div>
        <div className="line" aria-hidden="true" />
        <div className="end">
          <div className="t">
            {arrMoved && (
              <s className="strike-before">
                <span className="sr-only">{t("scheduledWas")} </span>
                {formatIST(leg.scheduledArr)}
              </s>
            )}
            {formatIST(arr)}
          </div>
          <div className="code">{leg.toName ? `${place(leg.toName, lang)} (${leg.to})` : leg.to}</div>
        </div>
      </div>
      {status?.platformOrGate && <p className="small">{t("platformGate", { p: status.platformOrGate })}</p>}
      {status?.note && <p className="small muted">{status.note}</p>}
      {leg.linkedToPrevious && <p className="small muted">{t("linked")}</p>}
      {exposure && (
        <>
          <div className="exposure">
            <span>{t("exposureLabel")}</span>
            <span className="meter" aria-hidden="true">
              <i style={{ width: `${Math.max(2, Math.min(100, exposure.score))}%` }} />
            </span>
            <strong className="num">{t("exposureOutOf", { n: exposure.score })}</strong>
          </div>
          <details className="reasons">
            <summary>{t("scoreMeaning")}</summary>
            <p className="small mt-1">{t("exposureNote")}</p>
            <ul>
              {exposure.reasons.map((r, i) => (
                <li key={i}>{r}</li>
              ))}
            </ul>
          </details>
        </>
      )}
    </li>
  );
}

function ShortText({ r, lang }: { r: ExplainResult; lang: string }) {
  const { t } = useI18n();
  const s0 = shorten(r);
  const fix = (x: string) => localizeExample(x, t("exampleTrain"));
  const s = { lead: fix(s0.lead), lines: s0.lines.map(fix), rest: s0.rest.map(fix) };
  return (
    <div lang={lang} className="stack-xs">
      <p className="lead">{s.lead}</p>
      {s.lines.length > 0 && (
        <ul className="bullets small">
          {s.lines.map((l, i) => (
            <li key={i}>{l}</li>
          ))}
        </ul>
      )}
      {s.rest.length > 0 && (
        <details className="reasons">
          <summary>{t("showMore", { n: s.rest.length })}</summary>
          <ul className="bullets small mt-1">
            {s.rest.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

export function Explain({ a, transferMinutes }: { a: TripAssessment; transferMinutes?: number }) {
  const { t, lang } = useI18n();
  const [res, setRes] = useState<{ r: ExplainResult; origin: Origin } | null | "error" | "busy">(null);
  useEffect(() => {
    let live = true;
    setRes(null);
    api
      .explain({ legs: a.legs, transferMinutes }, a, lang)
      .then((x) => live && setRes({ r: x.data, origin: x.origin }))
      .catch((e) => live && setRes(e instanceof ApiError && e.status === 429 ? "busy" : "error"));
    return () => {
      live = false;
    };
    // Re-explain only when the trip or language changes, not on every refresh of the same assessment.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [a.legs.map((l) => `${l.number}@${l.scheduledDep}`).join("|"), transferMinutes, lang]);
  return (
    <section className="panel" aria-labelledby="explain-h" aria-busy={res === null}>
      <div className="panel-head">
        <h2 id="explain-h">{t("explainTitle")}</h2>
        {res && res !== "error" && res !== "busy" && res.origin !== "api" && <FreshnessBadge freshness="sample" origin={res.origin} />}
      </div>
      {res === null && (
        <div className="stack-xs">
          <Skeleton />
          <Skeleton w="80%" />
        </div>
      )}
      {res === "error" && <p className="muted">{t("explainUnavailable")}</p>}
      {res === "busy" && <p className="muted">{t("errorBusy")}</p>}
      {res && res !== "error" && res !== "busy" && (
        <>
          <ShortText r={res.r} lang={lang} />
          <p className="small muted mt-2">
            {res.r.generatedBy === "model" ? t("explainByModel") : t("explainByTemplate")}
          </p>
        </>
      )}
    </section>
  );
}

interface SaferOption {
  key: string;
  leg: Leg;
  score: number;
  spare: number | null;
  replacesLegId: string;
}

/** Onward options the API says would make a Tight or Risky connection Safe, flights and trains together. */
export function saferOptions(a: TripAssessment): SaferOption[] {
  const flights: SaferOption[] = a.alternatives
    .filter((o) => o.replacesLegId)
    .map((o) => {
      const arrDate = o.flight.arrIST < o.flight.depIST ? addDays(o.date, 1) : o.date;
      return {
        key: `f-${o.flight.flightNo}-${o.date}-${o.flight.depIST}`,
        score: o.exposure.score,
        spare: o.spareMinutes ?? null,
        replacesLegId: o.replacesLegId!,
        leg: {
          id: `alt-${o.flight.flightNo.replace(/\W/g, "")}-${o.date}`,
          mode: "flight",
          number: o.flight.flightNo,
          name: o.flight.airlineName,
          from: o.flight.origin,
          to: o.flight.destination,
          scheduledDep: istIso(o.date, o.flight.depIST),
          scheduledArr: istIso(arrDate, o.flight.arrIST),
        },
      };
    });
  const trains: SaferOption[] = (a.trainAlternatives ?? []).map((o) => ({
    key: `t-${o.leg.number}-${o.leg.scheduledDep}`,
    score: o.exposure.score,
    spare: o.spareMinutes,
    replacesLegId: o.replacesLegId,
    leg: { ...o.leg, id: `alt-${o.leg.number}-${o.leg.scheduledDep.slice(0, 10)}` },
  }));
  return [...flights, ...trains].sort((x, y) => x.score - y.score || Date.parse(x.leg.scheduledDep) - Date.parse(y.leg.scheduledDep));
}

export function SaferOptions({ a, onUse, readOnly }: { a: TripAssessment; onUse: (replacesLegId: string, leg: Leg) => void; readOnly?: boolean }) {
  const { t, lang } = useI18n();
  const all = saferOptions(a).slice(0, 3);
  const [more, setMore] = useState(false);
  const opts = more ? all : all.slice(0, 1);
  if (opts.length === 0 || (a.headline.verdict !== "tight" && a.headline.verdict !== "risky")) return null;
  return (
    <section className="panel safer" aria-labelledby="safer-h">
      <div className="panel-head">
        <h2 id="safer-h">{t("saferTitle")}</h2>
      </div>
      <p className="small muted mb-3">{t("saferBody")}</p>
      <ul className="options">
        {opts.map((o) => (
          <li key={o.key} className="option safer-option">
            <ModeIcon mode={o.leg.mode} title={o.leg.mode === "train" ? t("train") : t("flight")} />
            <div className="body">
              <div className="row gap-s">
                <span className="times">{formatIST(o.leg.scheduledDep)}</span>
                <strong className="num">{o.leg.number}</strong>
                {o.leg.name && <span className="muted small">{o.leg.name}</span>}
                <span className="small muted">
                  {place(placeName(o.leg.from), lang) || o.leg.from} → {place(placeName(o.leg.to), lang) || o.leg.to}
                  {o.leg.scheduledDep.slice(0, 10) !== a.legs.find((l) => l.id === o.replacesLegId)?.scheduledDep.slice(0, 10) ? `, ${t("nextDay")}` : ""}
                </span>
              </div>
              <div className="row gap-s small">
                {o.spare !== null && <span className="badge">{t("spareN", { n: o.spare })}</span>}
                <span>{t("exposureShort", { n: o.score })}</span>
              </div>
              {!readOnly && (
                <div className="row">
                  <button type="button" className="btn btn-ghost btn-compact" onClick={() => onUse(o.replacesLegId, o.leg)}>
                    {t("useInstead")}
                  </button>
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
      {all.length > 1 && (
        <button type="button" className="linkish small mt-2" aria-expanded={more} onClick={() => setMore((m) => !m)}>
          {more ? t("showFewer") : t("saferMore", { n: all.length - 1 })}
        </button>
      )}
    </section>
  );
}
