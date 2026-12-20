// The trip verdict, the page's hero: one sentence with its level ("One serious risk on this trip: ..."), the count
// drawn under it, then the answers to the questions a traveller asks (will it run, how late, will my changes hold,
// when do I arrive, when do I leave), one line each. The API's `verdict` is used when it sends one; until then the
// same sentence and answers are put together here from its risks, changes, leave time and arrival times.
import type { ReactNode } from "react";
import type { JourneyAssessment, JourneyLeg, Label, Lang, Risk, TripSummary } from "../v2/types";
import { headlineAndMove } from "../v2/journey";
import { risksOf, splitCaveat, topLevel } from "../v2/risk";
import { clockText, dayText, placeName } from "../v2/ui";
import { handoverTitle } from "../v2/Answer";
import { changeFigures, type Level } from "./model";
import { DataLabel, LevelMark, RiskCount, useT } from "./parts";
import { RangeBand } from "./RangeBand";
import { Roll, StreamText } from "../fx/motion";
import { spareAfterAllowance } from "../v2/journey";
import { pageT } from "../i18n/page";
import { v4Strings } from "../i18n/pages/v4";

type T = ReturnType<typeof useT>;
export type Answer = { key: string; q: string; a: ReactNode; lead?: boolean; level?: Level; label?: Label; seeAbove?: boolean; band?: ReactNode };
export type Verdict = { level: Level; headline: string; headlineLang?: Lang; top: Risk | null; answers: Answer[]; fromApi: boolean };

type ApiVerdict = { level?: string; headline?: string; answers?: { key?: string; kind?: string; question?: string; q?: string; answer?: string; a?: string; level?: Level; label?: Label }[] };
const LEVELS = ["low", "medium", "high"];

/** The API's verdict when it is sent and well formed. */
function apiVerdict(holder: unknown): ApiVerdict | null {
  const v = (holder as { verdict?: ApiVerdict } | null)?.verdict;
  return v && typeof v.headline === "string" && LEVELS.includes(v.level ?? "") ? v : null;
}

/** The risk the verdict names: the first one not low, as the API ranked them. */
export function verdictRisk(risks: Risk[]): Risk | null {
  return risks.find((r) => r.level !== "low") ?? null;
}

export function tripVerdict(a: JourneyAssessment, t: T, lang: Lang, legs: JourneyLeg[], later?: TripSummary | null): Verdict {
  const holder = later ?? a;
  const risks = later ? risksOf(later) : risksOf(a);
  const top = verdictRisk(risks);
  const api = apiVerdict(holder);
  if (api) {
    const answers = (api.answers ?? [])
      .map((x, i) => {
        const text = x.answer ?? x.a ?? "";
        const strip = (z: string) => z.replace(/[.।]\s*$/, "").trim();
        // An answer the headline already says word for word is not said twice.
        const seeAbove = !!text && strip(api.headline!).includes(strip(text));
        return { key: x.key ?? x.kind ?? String(i), q: x.question ?? x.q ?? "", a: text, lead: (x.key ?? x.kind) === "leave", level: x.level, label: x.label, seeAbove };
      })
      .filter((x) => x.q && x.a);
    return { level: api.level as Level, headline: api.headline!, headlineLang: a.journey.lang, top, answers: later ? answers : withBands(answers, a, legs, lang), fromApi: true };
  }
  const serious = risks.filter((r) => r.level !== "low");
  const level = (topLevel(risks) ?? "low") as Level;
  const headline = !top
    ? t("vd_calm")
    : serious.length === 1
      ? t(top.level === "high" ? "vd_oneHigh" : "vd_oneMedium", { text: splitCaveat(top).main })
      : t("vd_many", { n: serious.length, text: splitCaveat(top).main });
  return { level, headline, top, answers: later ? laterAnswers(a, later, t, lang) : withBands(answersFor(a, legs, t, lang), a, legs, lang), fromApi: false };
}

const travel = (legs: JourneyLeg[]) => legs.filter((l): l is Extract<JourneyLeg, { kind: "train" | "flight" }> => l.kind === "train" || l.kind === "flight");

function runAnswer(risks: Risk[], legs: JourneyLeg[], a: JourneyAssessment | null, t: T): string {
  const tl = travel(legs);
  const cancelledNow = a ? tl.find((l) => a.legs.find((e) => e.legId === l.id)?.state === "cancelled") : undefined;
  if (cancelledNow) return t("vd_runCancelled", { number: cancelledNow.number });
  const c = risks.find((r) => r.kind === "cancellation" && r.level !== "low" && r.count);
  const leg = c && tl.find((l) => l.id === c.legId);
  if (c?.count && leg) return t("vd_runRisk", { number: leg.number, n: c.count.n, of: c.count.of });
  if (!tl.some((l) => l.kind === "train")) return t("vd_runFlights");
  return t("vd_runOk");
}

function lateAnswer(risks: Risk[], legs: JourneyLeg[], a: JourneyAssessment | null, t: T): string {
  const tl = travel(legs);
  if (a) {
    for (const l of tl) {
      const live = a.legs.find((e) => e.legId === l.id)?.inputs.find((i) => i.kind === "live-delay" && i.label === "live" && typeof i.minutes === "number");
      if (live && typeof live.minutes === "number" && live.minutes > 0) return t("vd_lateNow", { number: l.number, min: live.minutes });
    }
    const worst = tl
      .map((l) => ({ l, h: a.legs.find((e) => e.legId === l.id)?.history?.arrival }))
      .filter((x) => x.h)
      .sort((x, y) => (y.h!.meanLateMinutes ?? 0) - (x.h!.meanLateMinutes ?? 0))[0];
    if (worst?.h) return worst.h.meanLateMinutes > 0 ? t("vd_lateHist", { number: worst.l.number, min: Math.round(worst.h.meanLateMinutes), worst: worst.h.worstLateMinutes }) : t("vd_lateOnTime", { number: worst.l.number });
  }
  const d = risks.find((r) => r.kind === "long-delay" && r.count);
  const leg = d && tl.find((l) => l.id === d.legId);
  if (d?.count && leg) return t("vd_lateRuns", { number: leg.number, n: d.count.n, of: d.count.of });
  return tl.some((l) => l.kind === "train") ? t("vd_lateNone") : t("vd_lateFlights");
}

function answersFor(a: JourneyAssessment, legs: JourneyLeg[], t: T, lang: Lang): Answer[] {
  const risks = risksOf(a);
  const out: Answer[] = [
    { key: "run", q: t("vq_run"), a: runAnswer(risks, legs, a, t) },
    { key: "late", q: t("vq_late"), a: lateAnswer(risks, legs, a, t) },
  ];
  const hs = a.handovers.filter((h) => legs.find((l) => l.id === h.toLegId)?.kind !== "appointment");
  if (hs.length > 0) {
    const bad = hs.find((h) => h.verdict === "miss") ?? hs.find((h) => h.verdict === "tight");
    let ans: string;
    if (!bad) ans = hs.length === 1 ? t("vd_chgOne") : t("vd_chgAll", { n: hs.length });
    else {
      const f = changeFigures(bad);
      const where = handoverTitle(bad, legs, t, lang);
      ans = bad.verdict === "miss" ? t("vd_chgMiss", { where }) : f.spare !== null ? t("vd_chgTight", { where, min: f.spare }) : t("vd_chgTightNo", { where });
    }
    out.push({ key: "changes", q: t("vq_changes"), a: ans });
  }
  const tl = travel(legs);
  const last = tl[tl.length - 1];
  const arr = last && a.legs.find((e) => e.legId === last.id)?.arrive;
  if (arr && last)
    out.push({
      key: "arrive",
      q: t("vq_arrive"),
      a: (
        <>
          <Roll value={t("vd_arrive", { time: clockText(arr.likely, lang), day: dayText(arr.likely, lang), place: placeName(last, "to", lang) })} /> <DataLabel label={arr.label} />
        </>
      ),
    });
  const { headline } = headlineAndMove(a);
  const lh = a.leaveHome;
  const leave =
    headline.state === "now"
      ? t("leaveNow")
      : headline.state === "by"
        ? t("vd_leaveBy", { time: clockText(headline.at, lang), day: dayText(headline.at, lang) })
        : headline.state === "wait" || (headline.state === "planned" && headline.at)
          ? t("vd_leaveBy", { time: clockText(headline.at!, lang), day: dayText(headline.at!, lang) })
          : null;
  if (leave)
    out.push({
      key: "leave",
      q: t("vq_leave"),
      lead: true,
      a: (
        <>
          <Roll value={leave} /> {lh && <DataLabel label={lh.range.label} />}
        </>
      ),
    });
  return out;
}

function laterAnswers(a: JourneyAssessment, trip: TripSummary, t: T, lang: Lang): Answer[] {
  const legs = a.journey.legs.filter((l) => trip.legIds.includes(l.id));
  const risks = risksOf(trip);
  const out: Answer[] = [
    { key: "run", q: t("vq_run"), a: runAnswer(risks, legs, null, t) },
    { key: "late", q: t("vq_late"), a: lateAnswer(risks, legs, null, t) },
  ];
  out.push({ key: "leave", q: t("vq_leave"), a: trip.watchFrom ? t("laterNoLeave", { day: dayText(trip.watchFrom, lang) }) : t("tripLater") });
  return out;
}

/** The hero: level mark and the sentence as the largest text, Hear it beside it, the count under it, then the answers. */
export function VerdictBlock({ v, kicker, hear, apiLang, part = "all" }: { v: Verdict; kicker: ReactNode; hear?: ReactNode; apiLang: Lang; part?: "all" | "head" | "answers" }) {
  if (part === "answers") return v.answers.length > 0 ? <VerdictAnswers v={v} apiLang={apiLang} /> : null;
  return (
    <section className={`vd vd-${v.level}`} aria-labelledby="answer-title">
      {/* The trip's level as a signal lamp seen through fog: a soft halo with a sharp lamp at its centre. */}
      <span className={`halo halo-${v.level}`} aria-hidden="true">
        <span className="halo-lamp" />
      </span>
      <p className="v3-kicker">{kicker}</p>
      <div className="vd-row">
        <h1 id="answer-title" className="vd-h v3-in" tabIndex={-1}>
          <LevelMark level={v.level} big />
          <span className="vd-text" lang={v.fromApi || v.top ? apiLang : undefined}>
            <StreamText text={v.headline} />
          </span>
        </h1>
        {hear && <div className="v3-hear">{hear}</div>}
      </div>
      {v.top?.count && (
        <div className="vd-count">
          <RiskCount r={v.top} />
        </div>
      )}
      {part === "all" && v.answers.length > 0 && <VerdictAnswers v={v} apiLang={apiLang} />}
    </section>
  );
}

/** The ruled answers: question in Slate, answer in Ink, with a range drawn where the answer is a range. */
function VerdictAnswers({ v, apiLang }: { v: Verdict; apiLang: Lang }) {
  const t = useT();
  return (
    <dl className="vd-answers" aria-label={t("vd_answers")}>
      {v.answers.map((x) => (
        <div key={x.key} className={`vd-a${x.lead ? " vd-lead" : ""}`} data-k={x.key}>
          <dt>{x.q}</dt>
          <dd>
            {x.level && <LevelMark level={x.level} />}
            {x.seeAbove ? <span>{t("vd_seeAbove")}</span> : <span lang={v.fromApi ? apiLang : undefined}>{typeof x.a === "string" ? <Roll value={x.a} /> : x.a}</span>}
            {x.label && !x.seeAbove && <DataLabel label={x.label} />}
            {x.band && <span className="vd-band">{x.band}</span>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** The arrival range and the tightest change's spare time drawn as feathered bands under their answers. */
function withBands(answers: Answer[], a: JourneyAssessment, legs: JourneyLeg[], lang: Lang): Answer[] {
  const tl = travel(legs);
  const last = tl[tl.length - 1];
  const arr = last && a.legs.find((e) => e.legId === last.id)?.arrive;
  const hs = a.handovers.filter((h) => legs.find((l) => l.id === h.toLegId)?.kind !== "appointment");
  const bad = hs.find((h) => h.verdict === "miss") ?? hs.find((h) => h.verdict === "tight") ?? hs[0];
  const spare = bad ? spareAfterAllowance(bad) : null;
  return answers.map((x) => {
    if (/arriv/.test(x.key) && arr) return { ...x, band: <RangeBand r={arr} lang={lang} /> };
    if (/chang/.test(x.key) && spare) return { ...x, band: <SpareBand s={spare} lang={lang} /> };
    return x;
  });
}

/** Spare minutes at a change as a band: solid at the likely spare time, feathering to the least and most. */
function SpareBand({ s, lang }: { s: { min: number; likely: number; max: number }; lang: Lang }) {
  const t4 = pageT(v4Strings, lang);
  const word = (n: number) => (n < 0 ? t4("bandShort", { n: -n }) : t4("bandMin", { n }));
  if (!(s.max > s.min)) return <span className="rb rb-point"><span className="rb-one time">{word(s.likely)}</span></span>;
  const pos = Math.max(0, Math.min(100, ((s.likely - s.min) / (s.max - s.min)) * 100));
  const inside = s.likely > s.min && s.likely < s.max;
  return (
    <span className="rb" role="img" aria-label={t4("bandSpare", { a: s.min, b: s.max, k: s.likely })}>
      <span className={`rb-row${inside ? "" : " rb-row-edge"}`} aria-hidden="true">
        <span className="rb-end time">{word(s.min)}</span>
        <span className="rb-track" style={{ "--p": pos } as React.CSSProperties}>
          <span className="rb-band" />
          <span className="rb-mark" />
          {inside && <span className="rb-likely time">{word(s.likely)}</span>}
        </span>
        <span className="rb-end time">{word(s.max)}</span>
      </span>
    </span>
  );
}
