// Fog tonight: every city in the fog belt, thickest first. Per city the latest airport report, the worst hour in the
// official forecast up to 10 am, and (on opening) how often past winters had fog at 6 am, with the method a trip
// through that city would use. No city leads by default: the order is the fog.
import { useEffect, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { api } from "../api/client";
import { bandWord, vis } from "../lib/fogwords";
import { Lamps } from "../components/Lamps";
import type { AirportFog, FogClimatology } from "../api/types";
import { v2api } from "./api";
import type { FogModelCard } from "./types";
import { Credits, Tag, clockText, dayText, otherDay, Loading } from "./ui";
import { labelOf } from "./Tonight";

/** The fog belt, in two requests (the API takes up to 10 airports at once). */
const GROUPS = [
  ["ATQ", "IXC", "DEL", "AGR", "JAI", "LKO", "KNU", "VNS", "PAT", "GAY"],
  ["IXD", "GOP", "BEK", "DED", "GWL", "IXR", "CCU", "GAU"],
];

/** The worst forecast hour from now until 10 am tomorrow (IST), or null when the forecast does not reach. */
export function worstForecast(f: AirportFog, now: number): { at: string; m: number; band: AirportFog["band"] } | null {
  const ist = new Date(now + 5.5 * 3600_000);
  const until = Date.parse(`${ist.toISOString().slice(0, 10)}T10:00:00+05:30`) + (ist.getUTCHours() >= 10 ? 86_400_000 : 0);
  let best: { at: string; m: number; band: AirportFog["band"] } | null = null;
  for (const p of f.timeline) {
    const t = Date.parse(p.time);
    if (p.freshness !== "forecast" || p.visibilityM === null || t < now - 3600_000 || t > until) continue;
    if (!best || p.visibilityM < best.m) best = { at: p.time, m: p.visibilityM, band: p.band };
  }
  return best;
}

export function FogTonight({ now }: { now: number }) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const [cities, setCities] = useState<AirportFog[] | null | "error">(null);
  const [card, setCard] = useState<FogModelCard | null>(null);
  useEffect(() => {
    // Only real answers: a group that fell back to saved or sample data is left out, never mixed in with live cities.
    Promise.all(GROUPS.map((g) => api.fog(g).then((r) => (r.origin === "api" ? r.data : []), () => [] as AirportFog[])))
      .then((all) => {
        const seen = new Set<string>();
        const list = all.flat().filter((c) => !seen.has(c.airport.iata) && seen.add(c.airport.iata));
        setCities(list.length ? list : "error");
      });
    v2api.model(lang).then(setCard, () => setCard(null));
    // the model card's method list is the same in both languages
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const list = cities && cities !== "error" ? [...cities].sort((a, b) => (a.visibilityM ?? 1e9) - (b.visibilityM ?? 1e9)) : [];
  const worst = list.find((c) => c.visibilityM !== null);
  const modelAt = new Set(card?.modelAirports ?? []);
  return (
    <main id="main" className="v2-answer fogt" tabIndex={-1}>
      <div className="stage-wrap answer-stage">
        <Lamps visibilityM={worst?.visibilityM ?? null} variant="station" board={worst ? { en: worst.airport.city, hi: place(worst.airport.city, "hi") } : undefined} className="stage" />
      </div>
      <section className="leave">
        <h1 className="start-title">{t("ftTitle")}</h1>
        <p className="start-sub">{t("ftLead")}</p>
        {worst && (
          <p className="leave-range">
            {t("ftWorst", { city: place(worst.airport.city, lang), vis: vis(worst.visibilityM!, lang) })} <Tag label={labelOf(worst)} />
          </p>
        )}
      </section>
      <section className="door">
        {cities === null && <Loading text={t("loadFog")} rows={6} />}
        {cities === "error" && <p role="alert">{t("ftFailed")}</p>}
        <ol className="ft-list">
          {list.map((c) => (
            <City key={c.airport.iata} c={c} now={now} model={modelAt.has(c.airport.icao)} />
          ))}
        </ol>
        <Credits sources={list.map((c) => c.source)} />
      </section>
    </main>
  );
}

function City({ c, now, model }: { c: AirportFog; now: number; model: boolean }) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const [hist, setHist] = useState<FogClimatology | null | "none">(null);
  const fc = worstForecast(c, now);
  const at6 = hist && hist !== "none" ? hist.byHour.find((h) => h.hourIST === 6) : undefined;
  return (
    <li className={`ft-city ft-${c.band}`}>
      <div className="ft-head">
        <p className="ft-name">{place(c.airport.city, lang)}</p>
        <p className="ft-now">
          {c.visibilityM !== null ? (
            <>
              <span className="time">{vis(c.visibilityM, lang)}</span> {bandWord(c.band, lang)}
            </>
          ) : (
            t("ftNoReport")
          )}{" "}
          <Tag label={labelOf(c)} />
        </p>
      </div>
      {c.observedAt && (
        <p className="ft-sub">
          {t("ftReported", { time: `${otherDay(c.observedAt, now) ? `${dayText(c.observedAt, lang)}, ` : ""}${clockText(c.observedAt, lang)}` })}
        </p>
      )}
      <p className="ft-sub">
        {fc ? (
          <>
            {t("ftForecast", { vis: vis(fc.m, lang), band: bandWord(fc.band, lang), time: clockText(fc.at, lang) })} <Tag label="forecast" />
          </>
        ) : (
          t("ftNoForecast")
        )}
      </p>
      <details
        className="ft-more"
        onToggle={(e) => {
          if ((e.currentTarget as HTMLDetailsElement).open && hist === null)
            api
              .climatology(c.airport.icao)
              .then((r) => setHist(r.origin === "sample" ? "none" : r.data))
              .catch(() => setHist("none"));
        }}
      >
        <summary>{t("ftPast")}</summary>
        {hist === null && <p role="status">{t("loadHistory")}</p>}
        {hist === "none" && <p>{t("ftNoHistory")}</p>}
        {at6 && (
          <p>
            {t("ftAt6", { pct: Math.round(at6.pctBelow550), winters: hist !== "none" && hist ? hist.winters.join(", ") : "" })} <Tag label="history" />
          </p>
        )}
        <p className="ft-sub">{model ? t("ftMethodModel") : t("ftMethodHistory")}</p>
      </details>
    </li>
  );
}
