// The views of what could go wrong: a level word with its colour and shape, the API's sentence (which names what is
// counted), ten dots when the count is "N in 10", the ranked list for a trip with low items folded, a leg's delay
// record and what a change can absorb. Every level, count and sentence comes from the API.
import type { ReactNode } from "react";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { place } from "../i18n/i18n";
import { vis } from "../lib/fogwords";
import type { Handover, JourneyAssessment, JourneyLeg, Label, Lang, LegEstimate } from "./types";
import { countUnit, dotsFor, laterTrainsFor, legHistory, splitCaveat, splitRisks, type Risk, type RiskLevel } from "./risk";
import { Tag, clockText } from "./ui";

type T = ReturnType<typeof usePageT<typeof v2Strings.en>>;
type Key = keyof typeof v2Strings.en;

export function LevelWord({ level, t }: { level: RiskLevel; t: T }) {
  return (
    <span className={`lvl lvl-${level}`}>
      <span className="lvl-shape" aria-hidden="true" />
      {t(`lvl_${level}` as Key)}
    </span>
  );
}

/** Ten dots with N filled, read out as "3 in 10 mornings like this". */
function Dots({ n, unit, t }: { n: number; unit: "mornings" | "runs"; t: T }) {
  return (
    <span className="dots" role="img" aria-label={t(`dots_${unit}` as Key, { n })}>
      {Array.from({ length: 10 }, (_, i) => (
        <span key={i} className={i < n ? "dot on" : "dot"} aria-hidden="true" />
      ))}
    </span>
  );
}

function RiskItem({ r, apiLang, compact, t }: { r: Risk; apiLang: Lang; compact?: boolean; t: T }) {
  const dots = dotsFor(r);
  return (
    <li className={`risk risk-${r.level}`}>
      <p className="risk-line">
        {compact ? <span className="sr-only">{t(`lvl_${r.level}` as Key)}: </span> : <LevelWord level={r.level} t={t} />}{" "}
        <span className="risk-text" lang={apiLang}>
          {splitCaveat(r).main}
        </span>
      </p>
      {(dots !== null || !compact) && (
        <p className="risk-meta">
          {dots !== null && <Dots n={dots} unit={countUnit(r)} t={t} />}
          {!compact && <Tag label={r.label} />}
        </p>
      )}
    </li>
  );
}

/** The top risks of a trip, each one line: level, the API's reason, dots for N in 10; low ones fold away. */
export function RiskList({ risks, apiLang, max = 3, compact }: { risks: Risk[]; apiLang: Lang; max?: number; compact?: boolean }) {
  const t = usePageT(v2Strings);
  const { shown, folded } = splitRisks(risks, max);
  return (
    <>
      <ul className={`risks${compact ? " risks-compact" : ""}`}>
        {shown.map((r, i) => (
          <RiskItem key={`${r.kind}-${i}`} r={r} apiLang={apiLang} compact={compact} t={t} />
        ))}
      </ul>
      {folded.length > 0 && !compact && (
        <details className="risk-more">
          <summary>{t("riskMore", { n: folded.length })}</summary>
          <ul className="risks">
            {folded.map((r, i) => (
              <RiskItem key={`${r.kind}-f${i}`} r={r} apiLang={apiLang} t={t} />
            ))}
          </ul>
        </details>
      )}
      {!compact &&
        caveats(risks).map((c) => (
          <p key={c} className="risk-caveat" lang={apiLang}>
            {c}
          </p>
        ))}
    </>
  );
}

/** The flight caveat, once, when the list holds a flight risk (shown in the full list, not in compact rows). */
function caveats(risks: Risk[]): string[] {
  return [...new Set(risks.map((r) => splitCaveat(r).caveat).filter((c): c is string => !!c))];
}

/** "What could go wrong" for the trip being answered. Hidden when the API sends no risk list at all. */
export function RiskBlock({ risks, present, apiLang, summary }: { risks: Risk[]; present: boolean; apiLang: Lang; summary?: string }) {
  const t = usePageT(v2Strings);
  if (!present) return null;
  return (
    <section className="risk-block" aria-labelledby="risk-h">
      <h2 id="risk-h" className="kicker">
        {t("riskTitle")}
      </h2>
      {summary && (
        <p className="risk-summary" lang={apiLang}>
          {summary}
        </p>
      )}
      {risks.length > 0 ? <RiskList risks={risks} apiLang={apiLang} max={summary ? 0 : 3} /> : !summary && <p className="risk-none">{t("riskNone")}</p>}
    </section>
  );
}

/** A leg's delay record: state now, what it usually loses, its recorded runs, fog along it, platform and position. */
export function LegRecord({ l, est, a, lang, lead }: { l: JourneyLeg; est: LegEstimate | undefined; a: JourneyAssessment; lang: Lang; lead?: ReactNode }) {
  const t = usePageT(v2Strings);
  if (!est || (l.kind !== "train" && l.kind !== "flight")) return null;
  const apiLang = a.journey.lang;
  const h = legHistory(est);
  const late = est.inputs.find((i) => i.kind === "live-delay" && i.label === "live" && typeof i.minutes === "number");
  const usual = est.inputs.filter((i) => i.reasonCode === "usual-further-loss");
  const fog = thickestFog(a, l.id);
  const special = est.state === "cancelled" || est.state === "diverted";
  const said = (text: string, label: Label) => (
    <>
      <span lang={apiLang}>{text}</span> <Tag label={label} />
    </>
  );
  const rows: { key: string; node: ReactNode }[] = [];
  if (special) rows.push({ key: "st", node: <strong className="rec-alert">{t(`st_${est.state}` as Key)}</strong> });
  if (late && typeof late.minutes === "number")
    rows.push({ key: "late", node: <>{late.minutes > 0 ? t("rLateNow", { min: late.minutes }) : t("rOnTimeNow")} <Tag label="live" /></> });
  usual.forEach((u, i) => rows.push({ key: `u${i}`, node: said(u.text, u.label) }));
  if (h?.departure) rows.push({ key: "dep", node: said(h.departure.text, "history") });
  if (h?.arrival) rows.push({ key: "arr", node: said(h.arrival.text, "history") });
  if (h?.reliability) rows.push({ key: "rel", node: said(h.reliability.text, "history") });
  (h?.notes ?? []).forEach((n, i) => rows.push({ key: `n${i}`, node: <span lang={apiLang}>{n}</span> }));
  const facts = est.facts ?? [];
  facts.filter((f) => f.kind !== "if-it-happens").forEach((f, i) => rows.push({ key: `f${i}`, node: said(f.text, f.label) }));
  if (fog) rows.push({ key: "fog", node: <>{t("rFog", { place: fog.place, vis: vis(fog.vis, lang), time: clockText(fog.at, lang) })} <Tag label={fog.label} /></> });
  // Platform and position belong to the traveller's own run only while it is under way, not to an earlier run.
  const running = est.state === "on-time" || est.state === "delayed" || est.state === "departed";
  if (running && est.platform) rows.push({ key: "pf", node: <>{t("rPlatform", { p: est.platform })} <Tag label="live" /></> });
  if (running && est.currentStop)
    rows.push({
      key: "now",
      node: (
        <>
          {t("rNowAt", { place: place(est.currentStop.name ?? est.currentStop.code, lang) })}
          {est.currentStop.at ? `, ${clockText(est.currentStop.at, lang)}` : ""} <Tag label={est.currentStop.label} />
        </>
      ),
    });
  const ifs = facts.filter((f) => f.kind === "if-it-happens");
  if (rows.length === 0 && ifs.length === 0 && !lead) return null;
  const src = h?.source?.label ?? facts.find((f) => f.source)?.source?.label;
  return (
    <details className="rec" open={special}>
      <summary>{l.kind === "flight" ? t("legFacts") : t("legRecord")}</summary>
      {lead}
      <ul className="rec-list">
        {rows.map((r) => (
          <li key={r.key}>{r.node}</li>
        ))}
      </ul>
      {ifs.length > 0 && (
        <div className="rec-if">
          <p className="rec-if-h">{t("rIfDelayed")}</p>
          <ul className="rec-list">
            {ifs.map((f, i) => (
              <li key={i}>
                <span lang={apiLang}>{f.text.replace(/^(If it happens|अगर ऐसा हो):\s*/, "")}</span>
              </li>
            ))}
          </ul>
          <a className="mv-rule" href="/rights/">
            {t("rule")}
          </a>
        </div>
      )}
      {src && (
        <p className="rec-src" lang="en">
          {src}
        </p>
      )}
    </details>
  );
}

/** The thickest fog the leg passes, from a live report or a forecast, only when it is below 1 km. */
function thickestFog(a: JourneyAssessment, legId: string): { place: string; vis: number; at: string; label: "live" | "forecast" } | null {
  let best: { place: string; vis: number; at: string; label: "live" | "forecast" } | null = null;
  for (const s of a.routeFog) {
    if (s.legId !== legId || !s.passAt) continue;
    const v = s.method === "live" ? s.live?.visibilityM : s.method === "forecast" ? s.forecast?.visibilityM : null;
    if (v == null || v >= 1000) continue;
    if (!best || v < best.vis) best = { place: s.name ?? s.code, vis: v, at: s.passAt.likely, label: s.method === "live" ? "live" : "forecast" };
  }
  return best;
}

/** What a change can absorb (the API's sentence), and the later trains that still make it when it breaks. */
export function ChangeAbsorb({ h, apiLang }: { h: Handover; apiLang: Lang }) {
  if (!h.absorbText) return null;
  return (
    <p className="ln-absorb" lang={apiLang}>
      {h.absorbText}
    </p>
  );
}

/** Later trains the API offers for a leg likely to fail, each with its recorded runs at your station. */
export function LaterTrains({ a, legId, lang }: { a: JourneyAssessment; legId: string; lang: Lang }) {
  const t = usePageT(v2Strings);
  const later = laterTrainsFor(a, legId);
  const note = a.alternatives?.forLegId === legId ? a.alternatives.note : undefined;
  return (
    <>
      {note && later.length === 0 && (
        <p className="ln-src" lang={a.journey.lang}>
          {note}
        </p>
      )}
      {later.length > 0 && (
        <div className="later-trains">
          <p className="later-trains-h">{t("rLater")}</p>
          <ul>
            {later.slice(0, 3).map((x) => (
              <li key={x.number}>
                <span className="time">{t("rLaterRow", { number: x.name ? `${x.number} ${x.name}` : x.number, time: x.depart ? clockText(x.depart.likely, lang) : "?" })}</span>
                {x.spareMinutes != null && <>, {t("rLaterSpare", { min: x.spareMinutes })}</>} <Tag label={x.label} />
                {x.history?.arrival && (
                  <span className="later-hist" lang={a.journey.lang}>
                    {x.history.arrival.text} <Tag label="history" />
                  </span>
                )}
              </li>
            ))}
          </ul>
          {note && (
            <p className="ln-src" lang={a.journey.lang}>
              {note}
            </p>
          )}
        </div>
      )}
    </>
  );
}
