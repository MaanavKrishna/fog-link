// Track record: what we said against what happened, misses shown, and which method each city's fog uses.
import { useEffect, useState } from "react";
import { useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v2api } from "./api";
import type { TimeRange, TrackRecord, TrackRecordEntry } from "./types";
import { clockText, dayText, rangeText } from "./ui";

export function RecordPage() {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const [r, setR] = useState<{ s: "loading" } | { s: "ok"; r: TrackRecord } | { s: "error" }>({ s: "loading" });
  useEffect(() => {
    v2api
      .record()
      .then((x) => setR({ s: "ok", r: x }))
      .catch(() => setR({ s: "error" }));
  }, []);
  const said = (e: TrackRecordEntry) =>
    "probability" in e.said ? t("recProb", { pct: Math.round(e.said.probability * 100) }) : t("rangeLine", rangeText(e.said as TimeRange, lang));
  const got = (e: TrackRecordEntry) => (e.actual === null ? t("recPending") : e.actual === "fog" ? t("recFog") : e.actual === "no-fog" ? t("recNoFog") : clockText(e.actual, lang));
  return (
    <main id="main" className="page v2-page" tabIndex={-1}>
      <h1 className="page-title">{t("recTitle")}</h1>
      <p className="page-lead">{t("recLead")}</p>
      {r.s === "loading" && <p role="status">{t("working")}</p>}
      {r.s === "error" && <p role="alert">{t("recFailed")}</p>}
      {r.s === "ok" && (
        <>
          <dl className="rec-sum">
            <div>
              <dt>{t("recSettled")}</dt>
              <dd className="time">{r.r.settled}</dd>
            </div>
            <div>
              <dt>{t("recWithin")}</dt>
              <dd className="time">{r.r.within}</dd>
            </div>
            <div>
              <dt>{t("recMisses")}</dt>
              <dd className="time">{r.r.misses}</dd>
            </div>
            {r.r.medianErrorMinutes != null && (
              <div>
                <dt>{t("recMedian")}</dt>
                <dd className="time">{t("minutes", { n: r.r.medianErrorMinutes })}</dd>
              </div>
            )}
          </dl>
          {r.r.settled === 0 && <p className="rec-empty">{t("recEmpty")}</p>}
          {r.r.note && <p lang="en">{r.r.note}</p>}
          {r.r.recentMisses.length > 0 && <Table title={t("recMissTitle")} rows={r.r.recentMisses} said={said} got={got} lang={lang} />}
          {r.r.recent.length > 0 && <Table title={t("recRecent")} rows={r.r.recent} said={said} got={got} lang={lang} />}
        </>
      )}
      <section className="rec-methods" aria-labelledby="rec-m">
        <h2 id="rec-m" className="kicker">
          {t("recMethods")}
        </h2>
        <p>{t("recMethodsBody")}</p>
      </section>
    </main>
  );
}

function Table({ title, rows, said, got, lang }: { title: string; rows: TrackRecordEntry[]; said: (e: TrackRecordEntry) => string; got: (e: TrackRecordEntry) => string; lang: "en" | "hi" }) {
  const t = usePageT(v2Strings);
  return (
    <section className="rec-table">
      <h2 className="kicker">{title}</h2>
      <table>
        <thead>
          <tr>
            <th scope="col">{t("recWhat")}</th>
            <th scope="col">{t("recSaid")}</th>
            <th scope="col">{t("recHappened")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((e) => (
            <tr key={e.id} className={e.outcome === "miss" || e.outcome === "late" || e.outcome === "early" ? "rec-miss" : undefined}>
              <td>
                <span className="time">{e.subject}</span>
                <br />
                <span className="rec-day">{dayText(e.saidAt, lang)}</span>
              </td>
              <td>{said(e)}</td>
              <td>
                {got(e)}
                {e.errorMinutes != null && e.errorMinutes !== 0 && <span className="rec-err"> ({t("recOff", { n: Math.abs(e.errorMinutes) })})</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
