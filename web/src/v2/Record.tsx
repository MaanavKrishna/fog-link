// Track record, in three bands: our leave-time answers against what happened, the fog model in plain words, and
// December so far per city. Each band leads with one number and a sentence; misses are listed, not hidden.
import { useEffect, useState } from "react";
import { useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v3RecordStrings } from "../i18n/pages/v3-record";
import { v2api } from "./api";
import type { TimeRange, TrackRecord, TrackRecordEntry } from "./types";
import { clockText, dayText, rangeText } from "./ui";
import { DataLabel } from "../v3/parts";
import { Band, BandError, BandSkeleton, CountUp, FogRecordSection, nth, useReveal } from "./FogRecord";

type Load<T> = { s: "loading" } | { s: "ok"; v: T } | { s: "error" };

export function RecordPage() {
  const t = usePageT(v3RecordStrings);
  const { lang } = useI18n();
  const [r, setR] = useState<Load<TrackRecord>>({ s: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    v2api
      .record(lang)
      .then((v) => setR({ s: "ok", v }))
      .catch(() => setR({ s: "error" }));
  }, [lang, attempt]);
  return (
    <main id="main" className="page v3-record" tabIndex={-1}>
      <header className="v3r-head">
        <h1 className="page-title">{t("title")}</h1>
        <p className="page-lead">{t("lead")}</p>
      </header>
      <Band
        id="v3r-b1"
        title={t("b1H")}
        left={
          r.s === "loading" ? (
            <BandSkeleton text={t("loading")} />
          ) : r.s === "error" ? (
            <BandError
              text={t("b1Failed")}
              retry={() => {
                setR({ s: "loading" });
                setAttempt((n) => n + 1);
              }}
            />
          ) : (
            <AnswersLead r={r.v} lang={lang} />
          )
        }
        right={r.s === "ok" ? <AnswersChecks r={r.v} lang={lang} /> : null}
      />
      <FogRecordSection />
    </main>
  );
}

/** The misses first, then the rest of the latest checks, each once. */
function checkedRows(r: TrackRecord): TrackRecordEntry[] {
  const ids = new Set<string>();
  return [...r.recentMisses, ...r.recent].filter((e) => e.outcome !== "pending" && !ids.has(e.id) && ids.add(e.id));
}

/** The band's one number and sentence. */
function AnswersLead({ r, lang }: { r: TrackRecord; lang: "en" | "hi" }) {
  const t = usePageT(v3RecordStrings);
  if (r.settled === 0)
    return (
      <div className="v3r-lead">
        <p className="v3r-num">
          <span className="time">0</span>
        </p>
        <p className="v3r-sent">{t("b1None")}</p>
      </div>
    );
  return (
    <div className="v3r-lead">
      <p className="v3r-num">
        <span className="time">
          <CountUp value={r.settled} />
        </span>{" "}
        <span className="v3r-unit">{t("b1Checked")}</span>
      </p>
      <p className="v3r-sent">
        {t("b1Line", { within: r.within, misses: r.misses })}
        {r.medianOutsideMinutes != null && r.misses > 0 && <> {t("b1Typical", { n: r.medianOutsideMinutes })}</>} <DataLabel label="history" source={r.note} />
      </p>
      {r.note && (
        <p className="v3r-note" lang={lang}>
          {r.note}
        </p>
      )}
    </div>
  );
}

/** The detail beside it: the latest checks, misses first. */
function AnswersChecks({ r, lang }: { r: TrackRecord; lang: "en" | "hi" }) {
  const t = usePageT(v3RecordStrings);
  const rows = r.settled === 0 ? [] : checkedRows(r);
  const rv = useReveal<HTMLUListElement>();
  if (rows.length === 0) return null;
  return (
    <div className="v3r-checks">
      <h3 className="v3r-sub">{t("b1Latest")}</h3>
      <ul ref={rv.ref} className={`v3r-list ${rv.cls}`}>
        {rows.map((e, i) => (
          <Check key={e.id} e={e} lang={lang} i={i} />
        ))}
      </ul>
    </div>
  );
}

/** One checked answer: what, when we said it, what we said, what happened, and inside or missed by how much. */
function Check({ e, lang, i }: { e: TrackRecordEntry; lang: "en" | "hi"; i: number }) {
  const t = usePageT(v3RecordStrings);
  const missed = e.outcome === "late" || e.outcome === "early" || e.outcome === "miss";
  const said = "probability" in e.said ? t("b1SaidFog", { n: Math.round(e.said.probability * 10) }) : t("b1Said", rangeText(e.said as TimeRange, lang));
  const out = e.outsideMinutes ?? Math.abs(e.errorMinutes ?? 0);
  const came =
    e.actual === null
      ? e.outcome === "unchecked"
        ? t("b1NoArrival")
        : t("b1Pending")
      : e.actual === "fog"
        ? t("b1Fog")
        : e.actual === "no-fog"
          ? t("b1NoFog")
          : t("b1Came", { time: clockText(e.actual, lang) });
  // How far outside the range we gave, not how late the train was against its timetable.
  const got = e.outcome === "late" && out > 0 ? `${came}, ${t("b1After", { n: out })}` : e.outcome === "early" && out > 0 ? `${came}, ${t("b1Before", { n: out })}` : came;
  const word =
    e.outcome === "late" || e.outcome === "early"
      ? t("oOutside", { n: out })
      : e.outcome === "miss"
        ? t("oMiss")
        : e.outcome === "pending"
          ? t("oPending")
          : e.outcome === "unchecked"
            ? t("oUnchecked")
            : t("oInside");
  return (
    <li className={`v3r-check${missed ? " v3r-missed" : ""}`} style={nth(i)}>
      <span className="v3r-what">
        <span className="v3r-subject" lang="en">
          {e.subject}
        </span>
        <span className="v3r-day">{dayText(e.saidAt, lang)}</span>
      </span>
      <span className="v3r-said">
        {said}; {got}
      </span>
      <span className={`v3r-out ${missed ? "lm lm-high" : e.outcome === "unchecked" ? "lm v3r-quiet" : "lm lm-low"}`}>
        {e.outcome !== "unchecked" && <span className="lm-shape" aria-hidden="true" />}
        <span className="lm-word">{word}</span>
      </span>
    </li>
  );
}
