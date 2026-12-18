// Your rights: what the railway or airline owes the traveller, in reading order for their situation.
// Every rule is a record from the API with its source; this page only arranges and words it. Deadlines are
// shown as a date and time only when the API computed one for the saved trip and it is still ahead.
import { useCallback, useEffect, useState } from "react";
import type { Lang, Origin, Rule, TripAssessment } from "../api/types";
import { api } from "../api/client";
import { dateLabel, useI18n } from "../i18n/i18n";
import { pageT, usePageT } from "../i18n/page";
import { rightsStrings, type RightsKey } from "../i18n/pages/rights";
import { formatIST, istDate, toMs } from "../lib/time";
import { safeUrl } from "../components/TripSheets";
import { stopName } from "../lib/answer";
import { Failed, Loading } from "../components/State";
import type { PageProps } from "./types";

type T = (key: RightsKey, vars?: Record<string, string | number>) => string;

// ---------- pure helpers (unit-tested) ----------

export type GroupKey = "gTrainLate" | "gTrainCancel" | "gFlightDelay" | "gFlightCancel" | "gFlightMissed" | "gOther";

/** Reading order: what happens to you on the day first, then what you choose to do. */
const ORDER: { mode: Rule["mode"]; trigger: NonNullable<Rule["trigger"]>; group: GroupKey }[] = [
  { mode: "train", trigger: "train-late-over-3h", group: "gTrainLate" },
  { mode: "train", trigger: "train-cancelled", group: "gTrainLate" },
  { mode: "train", trigger: "train-missed-connection", group: "gTrainLate" },
  { mode: "train", trigger: "user-cancels", group: "gTrainCancel" },
  { mode: "flight", trigger: "flight-delayed-2h", group: "gFlightDelay" },
  { mode: "flight", trigger: "flight-delayed-over-6h", group: "gFlightDelay" },
  { mode: "flight", trigger: "flight-delayed-hotel", group: "gFlightDelay" },
  { mode: "flight", trigger: "flight-cancelled", group: "gFlightCancel" },
  { mode: "flight", trigger: "missed-onward-flight", group: "gFlightMissed" },
];

export interface RuleGroup {
  key: GroupKey;
  rules: Rule[];
}

/** Split rules by mode, then into situations in reading order. Rules keep their data-file order inside a step. */
export function groupRules(rules: Rule[], mode: Rule["mode"]): RuleGroup[] {
  const rank = (r: Rule) => {
    const i = ORDER.findIndex((o) => o.mode === r.mode && o.trigger === r.trigger);
    return i === -1 ? ORDER.length : i;
  };
  const sorted = rules
    .map((r, i) => ({ r, i }))
    .filter(({ r }) => r.mode === mode)
    .sort((a, b) => rank(a.r) - rank(b.r) || a.i - b.i)
    .map(({ r }) => r);
  const groups: RuleGroup[] = [];
  for (const r of sorted) {
    const key = ORDER.find((o) => o.mode === r.mode && o.trigger === r.trigger)?.group ?? "gOther";
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.rules.push(r);
    else groups.push({ key, rules: [r] });
  }
  return groups;
}

/** "72 hours", "8 hours", "1 hour", "30 minutes", from the rule's offset. */
export function spanText(minutes: number, t: T): string {
  const m = Math.abs(minutes);
  if (m >= 60 && m % 60 === 0) return m === 60 ? t("hour") : t("hours", { n: m / 60 });
  return t("minutes", { n: m });
}

/** The rule's own deadline, in words, from its anchor and offset. Plain code; no date is invented. */
export function deadlineText(rule: Rule, t: T): string {
  const d = rule.deadline;
  if (d.kind === "none") return t("dlNone");
  const span = spanText(d.offsetMinutes, t);
  if (d.kind === "before") {
    if (d.anchor === "actualDeparture" && d.offsetMinutes === 0) return rule.mode === "flight" ? t("dlBeforeDepActualFlight") : t("dlBeforeDepActual");
    if (d.anchor === "scheduledArrival" || d.anchor === "actualArrival") return t("dlBeforeArr", { span });
    return t("dlBeforeDep", { span });
  }
  if (d.anchor === "firstLegActualArrival") return t("dlWithinFirstArr", { span });
  if (d.anchor === "actualArrival" || d.anchor === "scheduledArrival") return t("dlWithinArr", { span });
  return t("dlWithinDep", { span });
}

type Applied = TripAssessment["rights"][number];

/** One entry per rule and leg, split into what applies now and what would apply if it happened. */
export function tripRights(a: TripAssessment): { now: Applied[]; ifItHappens: Applied[] } {
  const seen = new Set<string>();
  const list = a.rights.filter((r) => {
    const k = `${r.rule.id}|${r.legId ?? ""}`;
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
  return { now: list.filter((r) => r.applies === "now"), ifItHappens: list.filter((r) => r.applies === "if-it-happens") };
}

/** Rules that would apply if something happened, once each, with the legs (and computed deadlines) they cover. */
export function briefRows(list: Applied[]): { rule: Rule; legs: { legId?: string; deadline: string | null }[] }[] {
  const rows = new Map<string, { rule: Rule; legs: { legId?: string; deadline: string | null }[] }>();
  for (const r of list) {
    const row = rows.get(r.rule.id) ?? { rule: r.rule, legs: [] };
    row.legs.push({ legId: r.legId, deadline: r.deadline });
    rows.set(r.rule.id, row);
  }
  return [...rows.values()];
}

const stamp = (iso: string, lang: Lang) => `${dateLabel(istDate(iso), lang)}, ${formatIST(iso)}`;

// ---------- page ----------

type Load = { s: "loading" } | { s: "ok"; rules: Rule[]; origin: Origin } | { s: "error" };

export function RightsPage(props: PageProps) {
  const { lang, t: gt } = useI18n();
  const t = usePageT(rightsStrings);
  const [load, setLoad] = useState<Load>({ s: "loading" });

  const fetchRules = useCallback(() => {
    let live = true;
    setLoad({ s: "loading" });
    api
      .rules("en") // each rule carries its Hindi text; one answer serves both languages
      .then((r) => live && setLoad({ s: "ok", rules: r.data, origin: r.origin }))
      .catch(() => live && setLoad({ s: "error" }));
    return () => {
      live = false;
    };
  }, []);
  useEffect(fetchRules, [fetchRules]);

  const a = props.assessment?.a;
  const mine = a ? tripRights(a) : null;
  const legName = (id?: string) => {
    const l = id ? a?.legs.find((x) => x.id === id) : undefined;
    if (!l) return null;
    const route = `${stopName(l.from, l.fromName, lang)} – ${stopName(l.to, l.toName, lang)}`;
    // An example leg has a placeholder number; never show it as if it were a real train.
    const example = props.trip?.illustrative?.includes(l.id);
    return example ? `${gt("exampleLeg")}, ${route}` : `${l.number}, ${route}`;
  };
  const anyUnsettled = load.s === "ok" && load.rules.some((r) => r.status === "unsettled");

  return (
    <main id="main" className="page rights" tabIndex={-1}>
      <header className="rights-head">
        <h1 className="page-title">{t("title")}</h1>
        <p className="page-lead">{t("lead")}</p>
        {anyUnsettled && <p className="notice">{t("unsettled")}</p>}
        <nav className="rights-jump" aria-label={t("jump")}>
          {mine && <a href="#rights-trip">{t("yourTrip")}</a>}
          <a href="#rights-trains">{t("trains")}</a>
          <a href="#rights-flights">{t("flights")}</a>
        </nav>
      </header>

      {mine && a && (
        <section className="rights-section rights-mine" id="rights-trip" aria-labelledby="rights-trip-h">
          <div className="rights-section-head">
            <h2 id="rights-trip-h">{t("yourTrip")}</h2>
            <p className="note">{t("yourTripLead")}</p>
          </div>
          {mine.now.length + mine.ifItHappens.length === 0 && <p>{t("yourTripNone")}</p>}
          {mine.now.length > 0 && (
            <div className="rights-group" data-now>
              <h3 className="rights-group-h">{t("now")}</h3>
              <div className="rights-list">
                {mine.now.map((r) => {
                  const future = !!r.deadline && toMs(r.deadline) > props.now;
                  const when = r.deadline ? (future ? t("byExact", { time: stamp(r.deadline, lang) }) : t("passed")) : deadlineText(r.rule, t);
                  return <RuleEntry key={`${r.rule.id}-${r.legId ?? ""}`} rule={r.rule} lang={lang} t={t} when={when} strongWhen={future} leg={legName(r.legId)} />;
                })}
              </div>
            </div>
          )}
          {mine.ifItHappens.length > 0 && (
            <div className="rights-group">
              <h3 className="rights-group-h">{t("ifItHappens")}</h3>
              <p className="note rights-brief-lead">{t("ifLead")}</p>
              <ul className="rights-brief">
                {briefRows(mine.ifItHappens).map(({ rule, legs }) => {
                  const hi = lang === "hi" ? rule.hi : undefined;
                  return (
                    <li key={rule.id}>
                      <a href={`#rule-${rule.id}`}>{hi?.situation ?? rule.situation}</a>
                      {rule.status === "unsettled" && <span className="rights-brief-flag">{t("notSettled")}</span>}
                      <ul className="meta">
                        {legs.map((x) => {
                          const name = legName(x.legId);
                          const future = !!x.deadline && toMs(x.deadline) > props.now;
                          const parts = [name ? t("onLeg", { leg: name }) : null, future ? t("byExact", { time: stamp(x.deadline!, lang) }) : null].filter(Boolean);
                          return parts.length ? <li key={x.legId ?? "-"}>{parts.join(": ")}</li> : null;
                        })}
                      </ul>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </section>
      )}

      {load.s === "loading" && <Loading text={t("loading")} />}
      {load.s === "error" && <Failed text={t("failed")} onRetry={fetchRules} />}
      {load.s === "ok" && (
        <>
          {load.origin === "sample" && <p className="notice rights-origin">{t("sample")}</p>}
          {load.origin === "fixture" && <p className="notice rights-origin">{t("fixture")}</p>}
          {load.rules.length === 0 && <p className="state">{t("empty")}</p>}
          {(["train", "flight"] as const).map((mode) => {
            const groups = groupRules(load.rules, mode);
            if (groups.length === 0) return null;
            const id = mode === "train" ? "rights-trains" : "rights-flights";
            return (
              <section key={mode} className="rights-section" id={id} aria-labelledby={`${id}-h`}>
                <div className="rights-section-head">
                  <h2 id={`${id}-h`}>{mode === "train" ? t("trains") : t("flights")}</h2>
                  <p className="note">{mode === "train" ? t("trainsLead") : t("flightsLead")}</p>
                </div>
                {groups.map((g) => (
                  <div key={g.key} className="rights-group">
                    <h3 className="rights-group-h">{t(g.key)}</h3>
                    <div className="rights-list">
                      {g.rules.map((r) => (
                        <RuleEntry key={r.id} id={`rule-${r.id}`} rule={r} lang={lang} t={t} when={deadlineText(r, t)} />
                      ))}
                    </div>
                  </div>
                ))}
              </section>
            );
          })}
          <p className="note rights-foot">{t("disclaimer")}</p>
        </>
      )}
    </main>
  );
}

function RuleEntry({ id, rule, lang, t, when, strongWhen, leg }: { id?: string; rule: Rule; lang: Lang; t: T; when: string; strongWhen?: boolean; leg?: string | null }) {
  const hi = lang === "hi" ? rule.hi : undefined;
  const caveat = hi?.caveat ?? rule.caveat;
  const href = safeUrl(rule.source.url);
  return (
    <article id={id} className="rights-rule" data-unsettled={rule.status === "unsettled" || undefined}>
      <div className="rights-rule-side">
        <h4>{hi?.situation ?? rule.situation}</h4>
        {leg && <p className="meta">{t("onLeg", { leg })}</p>}
      </div>
      <div className="rights-rule-body">
        {rule.status === "unsettled" && (
          <p className="rights-unsettled">
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <path d="M10 2.2 18.6 17H1.4z" fill="currentColor" />
              <path d="M10 7.6v4.4" stroke="var(--bg)" strokeWidth="2" strokeLinecap="round" />
              <circle cx="10" cy="14.4" r="1.1" fill="var(--bg)" />
            </svg>
            <span>{t("notSettled")}</span>
          </p>
        )}
        <dl className="rights-facts">
          <div>
            <dt>{t("get")}</dt>
            <dd className="rights-get">{hi?.entitlement ?? rule.entitlement}</dd>
          </div>
          <div>
            <dt>{t("todo")}</dt>
            <dd>{hi?.action ?? rule.action}</dd>
          </div>
          <div>
            <dt>{t("when")}</dt>
            <dd className={strongWhen ? "rights-by" : undefined}>{when}</dd>
          </div>
        </dl>
        {caveat && <p className="note">{caveat}</p>}
        <figure className="rights-quote">
          <blockquote lang="en">
            <span className="sr-only">{t("wording")}: </span>
            {rule.quote}
          </blockquote>
          <figcaption className="meta">
            {href ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {rule.source.label}
              </a>
            ) : (
              rule.source.label
            )}
          </figcaption>
        </figure>
      </div>
    </article>
  );
}

/** For tests: the page's translator without React. */
export const rightsT = (lang: Lang) => pageT(rightsStrings, lang);
