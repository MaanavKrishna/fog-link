import { useEffect, useState } from "react";
import type { Action, Assumption, Connection, Leg, LegStatus, Origin, TripAssessment } from "../api/types";
import type { ExplainResult } from "../api/types";
import { api } from "../api/client";
import { place, useI18n } from "../i18n/i18n";
import type { StringKey } from "../i18n/strings";
import { formatIST, toMs } from "../lib/time";
import { ModeIcon } from "./Icons";
import { STATION_AIRPORT } from "../mocks/places";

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
import { Countdown, FreshnessBadge, Signal, Skeleton, SourceLink, safeUrl } from "./ui";

export function VerdictCard({ a, origin, example }: { a: TripAssessment; origin: Origin; example?: boolean }) {
  const { t } = useI18n();
  const v = a.headline.verdict;
  const word = t(`verdict_${v}` as StringKey);
  return (
    <section className="verdict" data-v={v} aria-labelledby="verdict-word">
      <Signal verdict={v} />
      <div>
        <div id="verdict-word" className="verdict-word" aria-label={t("verdictLabel", { verdict: word })}>
          {word}
        </div>
        <p className="verdict-text">{a.headline.text}</p>
      </div>
      <div className="verdict-meta small muted">
        <FreshnessBadge freshness={origin === "api" ? (a.statuses.some((s) => s.freshness === "live") ? "live" : "forecast") : "sample"} origin={origin} source={a.sources[0]} />
        <span className="num">{t("asOf", { time: formatIST(a.generatedAt) })}</span>
        {example && <span>{t("exampleNote")}</span>}
      </div>
    </section>
  );
}

export function ConnectionMath({ c, legs, assumptions = [] }: { c: Connection; legs: Leg[]; assumptions?: Assumption[] }) {
  const { t, lang } = useI18n();
  const [open, setOpen] = useState(false);
  const b = legs.find((l) => l.id === c.toLegId);
  const where = place(b?.fromName, lang) || b?.from || "";
  const spare = c.bufferMinutes === null ? null : c.bufferMinutes - c.neededMinutes;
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
            <small>min</small>
          </span>
        </div>
        <div>
          <span className="numlabel">{t("needed")}</span>
          <span className="bignum">
            {c.neededMinutes}
            <small>min</small>
          </span>
        </div>
        {spare !== null && (
          <div>
            <span className="numlabel">=</span>
            <span className={`bignum${spare < 0 ? " is-risky" : ""}`}>
              {spare > 0 ? "+" : ""}
              {spare}
              <small>min</small>
            </span>
          </div>
        )}
      </div>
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
              <span className="urg">{t(`urgency_${a.urgency}` as StringKey)}</span>
              <h3>{a.title}</h3>
              {a.detail && <p>{a.detail}</p>}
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
        <strong className="num">{leg.number}</strong>
        {leg.name && <span className="muted small">{leg.name}</span>}
        <span className="state" data-s={st}>
          {st === "delayed" && status?.delayMinutes ? t("delayBy", { n: status.delayMinutes }) : t(`state_${st.replace("-", "_")}` as StringKey)}
        </span>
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
            {depMoved && <s>{formatIST(leg.scheduledDep)}</s>}
          </div>
          <div className="code">
            {leg.fromName ? `${place(leg.fromName, lang)} (${leg.from})` : leg.from}
          </div>
        </div>
        <div className="line" aria-hidden="true" />
        <div className="end">
          <div className="t">
            {arrMoved && <s className="strike-before">{formatIST(leg.scheduledArr)}</s>}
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
            <summary>{t("exposureNote")}</summary>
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

export function Explain({ a }: { a: TripAssessment }) {
  const { t, lang } = useI18n();
  const [res, setRes] = useState<{ r: ExplainResult; origin: Origin } | null | "error">(null);
  useEffect(() => {
    let live = true;
    setRes(null);
    api
      .explain(a, lang)
      .then((x) => live && setRes({ r: x.data, origin: x.origin }))
      .catch(() => live && setRes("error"));
    return () => {
      live = false;
    };
  }, [a, lang]);
  return (
    <section className="panel" aria-labelledby="explain-h" aria-busy={res === null}>
      <div className="panel-head">
        <h2 id="explain-h">{t("explainTitle")}</h2>
        {res && res !== "error" && res.origin !== "api" && <FreshnessBadge freshness="sample" origin={res.origin} />}
      </div>
      {res === null && (
        <div className="stack-xs">
          <Skeleton />
          <Skeleton w="80%" />
        </div>
      )}
      {res === "error" && <p className="muted">{t("explainUnavailable")}</p>}
      {res && res !== "error" && (
        <>
          <p lang={lang} className="lead pre-line">
            {res.r.text}
          </p>
          <p className="small muted mt-2">
            {res.r.generatedBy === "model" ? t("explainByModel") : t("explainByTemplate")}
          </p>
        </>
      )}
    </section>
  );
}
