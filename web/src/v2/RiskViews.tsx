// The views of what could go wrong: a level word with its colour and shape, a count that names what is counted (ten
// dots for "N in 10", words for run counts, never a percent), the ranked list for a trip, a leg's delay record and
// what a change can absorb. Every level and count comes from the API.
import type { ReactNode } from "react";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { place } from "../i18n/i18n";
import { vis } from "../lib/fogwords";
import type { Handover, JourneyAssessment, JourneyLeg, Lang, LegEstimate } from "./types";
import { absorbMinutes, absorbText, countView, laterTrains, legHistory, type Risk, type RiskCount, type RiskLevel } from "./risk";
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

const unitKey = (u: string | undefined) => (u === "runs" || u === "mornings" || u === "days" ? u : "any");

/** Ten dots with N filled, or "3 of 14 recorded runs" in words. The words are always there for screen readers. */
export function CountMark({ c, t }: { c: RiskCount; t: T }) {
  const v = countView(c);
  if (v.kind === "dots") {
    const label = t(`dots_${unitKey(c.unit)}` as Key, { n: v.n });
    return (
      <span className="count-dots" role="img" aria-label={label}>
        <span className="dots" aria-hidden="true">
          {Array.from({ length: 10 }, (_, i) => (
            <span key={i} className={i < v.n ? "dot on" : "dot"} />
          ))}
        </span>
        <span className="count-words" aria-hidden="true">
          {label}
        </span>
      </span>
    );
  }
  return <span className="count-words">{t(`cnt_${unitKey(c.unit)}` as Key, { n: v.n, of: v.of })}</span>;
}

/** The top risks of a trip, each one line: level, the API's reason, the count. */
export function RiskList({ risks, apiLang, max = 3, compact }: { risks: Risk[]; apiLang: Lang; max?: number; compact?: boolean }) {
  const t = usePageT(v2Strings);
  return (
    <ul className={`risks${compact ? " risks-compact" : ""}`}>
      {risks.slice(0, max).map((r, i) => (
        <li key={`${r.kind}-${i}`} className={`risk risk-${r.level}`}>
          <p className="risk-line">
            {compact ? <span className="sr-only">{t(`lvl_${r.level}` as Key)}: </span> : <LevelWord level={r.level} t={t} />}{" "}
            <span className="risk-text" lang={apiLang}>
              {r.text}
            </span>
          </p>
          {(r.count || (r.label && !compact)) && (
            <p className="risk-meta">
              {r.count && <CountMark c={r.count} t={t} />}
              {r.label && !compact && <Tag label={r.label} />}
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}

/** "What could go wrong" for the trip being answered. Hidden when the API sends no risk list at all. */
export function RiskBlock({ risks, present, apiLang }: { risks: Risk[]; present: boolean; apiLang: Lang }) {
  const t = usePageT(v2Strings);
  if (!present) return null;
  return (
    <section className="risk-block" aria-labelledby="risk-h">
      <h2 id="risk-h" className="kicker">
        {t("riskTitle")}
      </h2>
      {risks.length > 0 ? <RiskList risks={risks} apiLang={apiLang} /> : <p className="risk-none">{t("riskNone")}</p>}
    </section>
  );
}

/** A leg's delay record: state now, what it usually loses, its recorded runs, fog along it, platform and position. */
export function LegRecord({ l, est, a, lang }: { l: JourneyLeg; est: LegEstimate | undefined; a: JourneyAssessment; lang: Lang }) {
  const t = usePageT(v2Strings);
  if (!est || (l.kind !== "train" && l.kind !== "flight")) return null;
  const h = legHistory(est);
  const late = est.inputs.find((i) => i.kind === "live-delay" && i.label === "live" && typeof i.minutes === "number");
  const usual = est.inputs.filter((i) => i.reasonCode === "usual-further-loss");
  const fog = thickestFog(a, l.id);
  const special = est.state === "cancelled" || est.state === "diverted" || (est.state as string) === "partly-cancelled";
  const rows: { key: string; node: ReactNode }[] = [];
  if (special) rows.push({ key: "st", node: <strong className="rec-alert">{t(`st_${est.state}` as Key)}</strong> });
  if (late && typeof late.minutes === "number")
    rows.push({
      key: "late",
      node: (
        <>
          {late.minutes > 0 ? t("rLateNow", { min: late.minutes }) : t("rOnTimeNow")} <Tag label="live" />
        </>
      ),
    });
  usual.forEach((u, i) => rows.push({ key: `u${i}`, node: <><span lang={a.journey.lang}>{u.text}</span> <Tag label={u.label} /></> }));
  if (h) {
    const tag = <Tag label={h.label ?? "history"} />;
    if (h.onTimeRuns != null) rows.push({ key: "ot", node: <>{t("rOnTimeRuns", { n: h.onTimeRuns, of: h.runs })} {tag}</> });
    if (h.averageLateMinutes != null && h.averageLateMinutes > 0) rows.push({ key: "avg", node: <>{t("rAvgLate", { min: Math.round(h.averageLateMinutes) })} {tag}</> });
    if (h.worstLateMinutes != null && h.worstLateMinutes > 0) rows.push({ key: "worst", node: <>{t("rWorst", { min: Math.round(h.worstLateMinutes) })} {tag}</> });
    if (h.cancelledRuns != null && h.cancelledRuns > 0) rows.push({ key: "can", node: <>{t("rCancelled", { n: h.cancelledRuns, of: h.cancelledOf ?? h.runs })} {tag}</> });
  }
  if (fog) rows.push({ key: "fog", node: <>{t("rFog", { place: fog.place, vis: vis(fog.vis, lang), time: clockText(fog.at, lang) })} <Tag label={fog.label} /></> });
  if (est.platform) rows.push({ key: "pf", node: <>{t("rPlatform", { p: est.platform })} <Tag label="live" /></> });
  if (est.currentStop) rows.push({ key: "now", node: <>{t("rNowAt", { place: place(est.currentStop.name ?? est.currentStop.code, lang) })} {est.currentStop.at ? clockText(est.currentStop.at, lang) : ""} <Tag label={est.currentStop.label} /></> });
  if (rows.length === 0) return null;
  const src = h?.source?.label ?? est.source?.label;
  return (
    <details className="rec" open={special}>
      <summary>{t("legRecord")}</summary>
      <ul className="rec-list">
        {rows.map((r) => (
          <li key={r.key}>{r.node}</li>
        ))}
      </ul>
      {h?.text && (
        <p className="rec-src" lang={a.journey.lang}>
          {h.text}
        </p>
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

/** What a change can absorb, and the later trains that still make it when it breaks. */
export function ChangeAbsorb({ h, legs, apiLang, lang }: { h: Handover; legs: JourneyLeg[]; apiLang: Lang; lang: Lang }) {
  const t = usePageT(v2Strings);
  const min = absorbMinutes(h);
  const text = absorbText(h);
  const from = legs.find((l) => l.id === h.fromLegId);
  const what = from?.kind === "train" ? t("stepTrain", { number: from.number }) : from?.kind === "flight" ? t("stepFlight", { number: from.number }) : "";
  const later = laterTrains(h);
  return (
    <>
      {text ? (
        <p className="ln-absorb" lang={apiLang}>
          {text}
        </p>
      ) : min != null && what ? (
        <p className="ln-absorb">{min > 0 ? t("rAbsorb", { what, min }) : t("rAbsorbNone")}</p>
      ) : null}
      {later.length > 0 && (h.verdict === "tight" || h.verdict === "miss") && (
        <div className="later-trains">
          <p className="later-trains-h">{t("rLater")}</p>
          <ul>
            {later.slice(0, 3).map((x) => (
              <li key={x.number}>
                <span className="time">{t("rLaterRow", { number: x.name ? `${x.number} ${x.name}` : x.number, time: x.depart ? clockText(x.depart.likely, lang) : "?" })}</span>
                {x.spareMinutes != null && <>, {t("rLaterSpare", { min: x.spareMinutes })}</>} <Tag label={x.label} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}
