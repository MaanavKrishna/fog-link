// Fog tonight: every city in the fog belt, thickest first, as rows on the board. Per city the latest airport report as
// the large figure, a five-step fog scale, the worst hour in the official forecast up to 10 am, and (on opening) how
// often past winters had fog at 6 am. Cities with no report in three hours fold away at the foot. The order is the fog.
import { useEffect, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v3FogStrings } from "../i18n/pages/v3-fog";
import { api } from "../api/client";
import { vis } from "../lib/fogwords";
import type { AirportFog, FogClimatology } from "../api/types";
import { v2api } from "./api";
import type { FogModelCard } from "./types";
import { Credits, clockText, dayText, otherDay } from "./ui";
import { labelOf, lampLook } from "./Tonight";
import { DataLabel, TenDots } from "../v3/parts";
import { Roll } from "../fx/motion";

/** The fog belt, in two requests (the API takes up to 10 airports at once). */
const GROUPS = [
  ["ATQ", "IXC", "DEL", "AGR", "JAI", "LKO", "KNU", "VNS", "PAT", "GAY"],
  ["IXD", "GOP", "BEK", "DED", "GWL", "IXR", "CCU", "GAU"],
];

/** A report older than this goes to the folded group at the foot. */
const STALE_MS = 3 * 3600_000;

/**
 * The five steps of the fog scale. Clear, mist and dense follow the API's bands (>=1000 m, 550-999, <200). The API's
 * single "fog" band (200-549 m) is split at 300 m, the DGCA CAT II runway visual range minimum, into fog (300-549 m)
 * and thick (200-299 m). This split is ours, for drawing only; no rule or verdict uses it.
 */
export const THICK_BELOW_M = 300;
export const STEPS = ["clear", "mist", "fog", "thick", "dense"] as const;
export type Step = (typeof STEPS)[number];
export function stepOf(m: number): Step {
  if (m >= 1000) return "clear";
  if (m >= 550) return "mist";
  if (m >= THICK_BELOW_M) return "fog";
  if (m >= 200) return "thick";
  return "dense";
}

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

/** Fresh: a visibility and a report from the last three hours. */
function isFresh(c: AirportFog, now: number): boolean {
  return c.visibilityM !== null && c.observedAt !== null && now - Date.parse(c.observedAt) <= STALE_MS;
}

export function FogTonight({ now }: { now: number }) {
  const t = usePageT(v3FogStrings);
  const { lang } = useI18n();
  const [cities, setCities] = useState<AirportFog[] | null | "error">(null);
  const [card, setCard] = useState<FogModelCard | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    // Only real answers: a group that fell back to saved or sample data is left out, never mixed in with live cities.
    Promise.all(GROUPS.map((g) => api.fog(g).then((r) => (r.origin === "api" ? r.data : []), () => [] as AirportFog[]))).then((all) => {
      const seen = new Set<string>();
      const list = all.flat().filter((c) => !seen.has(c.airport.iata) && seen.add(c.airport.iata));
      setCities(list.length ? list : "error");
    });
    v2api.model(lang).then(setCard, () => setCard(null));
    // the model card's airport list is the same in both languages
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt]);

  const all = cities && cities !== "error" ? cities : [];
  const fresh = all.filter((c) => isFresh(c, now)).sort((a, b) => a.visibilityM! - b.visibilityM!);
  const stale = all.filter((c) => !isFresh(c, now)).sort((a, b) => a.airport.city.localeCompare(b.airport.city));
  const worst = fresh[0];
  const modelAt = new Set(card?.modelAirports ?? []);
  const retry = () => {
    setCities(null);
    setAttempt((n) => n + 1);
  };
  return (
    <main id="main" className="v3-fog" tabIndex={-1}>
      <header className="v3f-head">
        <h1 className="v3f-title">{t("title")}</h1>
        <p className="v3f-lead">{t("lead")}</p>
        {worst && (
          <p className="v3f-worst">
            {worst.visibilityM! < 1000 ? t(labelOf(worst) === "live" ? "thickest" : "thickestForecast", { city: place(worst.airport.city, lang), vis: vis(worst.visibilityM!, lang) }) : t("allClear")}{" "}
            <DataLabel label={labelOf(worst)} source={worst.source.label} />
          </p>
        )}
      </header>
      <section className="v3f-body" aria-label={t("title")}>
        {cities === null && <FogSkeleton text={t("loading")} />}
        {cities === "error" && (
          <div className="v3f-empty" role="alert">
            <p>{t("failed")}</p>
            <button type="button" className="v3-retry" onClick={retry}>
              {t("retry")}
            </button>
          </div>
        )}
        {fresh.length > 0 && (
          <ol className="v3f-list">
            {fresh.map((c, i) => (
              <City key={c.airport.iata} c={c} rank={i + 1} now={now} model={modelAt.has(c.airport.icao)} />
            ))}
          </ol>
        )}
        <div className="v3f-side">
          {fresh.length > 0 && <p className="v3f-key">{t("scaleKey")}</p>}
          {stale.length > 0 && (
            <details className="v3f-stale">
              <summary>{t("staleTitle", { n: stale.length })}</summary>
              <ul>
                {stale.map((c) => (
                  <li key={c.airport.iata}>
                    <span className="v3f-stale-city">{place(c.airport.city, lang)}</span>
                    <span className="v3f-stale-at">{c.observedAt ? t("lastReport", { time: when(c.observedAt, now, lang) }) : t("noReport")}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <Credits sources={all.map((c) => c.source)} />
        </div>
      </section>
    </main>
  );
}

function when(iso: string, now: number, lang: "en" | "hi"): string {
  return `${otherDay(iso, now) ? `${dayText(iso, lang)}, ` : ""}${clockText(iso, lang)}`;
}

/** This page's own outline while loading: rows with a large figure and the five blocks. */
function FogSkeleton({ text }: { text: string }) {
  return (
    <div className="v3f-skel" role="status" aria-live="polite">
      <p className="v3-skel-words">{text}</p>
      <div className="v3f-skel-rows" aria-hidden="true">
        {Array.from({ length: 6 }, (_, i) => (
          <div key={i} className="v3f-skel-row">
            <span className="sk v3f-sk-city" />
            <span className="sk v3f-sk-vis" />
            <span className="v3f-sk-scale">
              {STEPS.map((s) => (
                <span key={s} className="sk" />
              ))}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Five blocks, the current step filled; its word follows. The accessible name is the sentence. */
function Scale({ step }: { step: Step }) {
  const t = usePageT(v3FogStrings);
  const n = STEPS.indexOf(step) + 1;
  return (
    <span className={`v3f-scale v3f-s-${step}`} role="img" aria-label={t("scaleName", { step: t(`s_${step}`), n })}>
      <span className="v3f-blocks" aria-hidden="true">
        {STEPS.map((s) => (
          <span key={s} className={s === step ? "v3f-b on" : "v3f-b"} />
        ))}
      </span>
      <span className="v3f-step" aria-hidden="true">
        {t(`s_${step}`)}
      </span>
    </span>
  );
}

function City({ c, rank, now, model }: { c: AirportFog; rank: number; now: number; model: boolean }) {
  const t = usePageT(v3FogStrings);
  const { lang } = useI18n();
  const [hist, setHist] = useState<FogClimatology | null | "none">(null);
  const fc = worstForecast(c, now);
  const at6 = hist && hist !== "none" ? hist.byHour.find((h) => h.hourIST === 6) : undefined;
  const step = stepOf(c.visibilityM!);
  // The lamp: thick fog a big soft halo around a dim lamp, clear air a small crisp dot. Drawing only.
  const look = lampLook(c.visibilityM!);
  const dim = (look.halo - 24) / 120;
  const lamp = { ["--halo" as string]: `${look.halo}px`, ["--blur" as string]: `${look.blur}px`, ["--core" as string]: `${look.core}px`, ["--glow" as string]: `${(1 - dim * 0.4).toFixed(2)}` };
  return (
    <li className={`v3f-row v3f-r-${step}`} style={{ animationDelay: `${Math.min(rank - 1, 10) * 40}ms` }}>
      <span className="v3f-lamp" aria-hidden="true" style={lamp} />
      <span className="v3f-tip" aria-hidden="true" data-tip={t("lampTip", { vis: vis(c.visibilityM!, lang), step: t(`s_${step}`) })} />
      <div className="v3f-top">
        <h2 className="v3f-city">
          <span className="v3f-rank" aria-label={t("rank", { n: rank })}>
            {rank}
          </span>
          {place(c.airport.city, lang)}
        </h2>
        <p className="v3f-now">
          <Roll className="v3f-vis time" value={vis(c.visibilityM!, lang)} />
          <DataLabel label={labelOf(c)} source={c.source.label} />
        </p>
        <p className="v3f-at">{t(labelOf(c) === "live" ? "reported" : "fromForecast", { time: when(c.observedAt!, now, lang) })}</p>
      </div>
      <Scale step={step} />
      <p className="v3f-line">
        {fc ? (
          <>
            {t("worst", { vis: vis(fc.m, lang), step: t(`s_${stepOf(fc.m)}`), time: clockText(fc.at, lang) })} <DataLabel label="forecast" source={c.source.label} />
          </>
        ) : (
          t("noWorst")
        )}
      </p>
      {model && <p className="v3f-line v3f-model">{t("modelHere")}</p>}
      <details
        className="v3f-more"
        onToggle={(e) => {
          if ((e.currentTarget as HTMLDetailsElement).open && hist === null)
            api
              .climatology(c.airport.icao)
              .then((r) => setHist(r.origin === "sample" ? "none" : r.data))
              .catch(() => setHist("none"));
        }}
      >
        <summary>{t("past")}</summary>
        {hist === null && <p role="status">{t("pastLoading")}</p>}
        {(hist === "none" || (hist && !at6)) && <p>{t("pastNone")}</p>}
        {at6 && hist && hist !== "none" && (
          <div className="v3f-past">
            <span className="v3f-past-dots">
              <TenDots n={Math.round(at6.pctBelow550 / 10)} /> <DataLabel label="history" source={hist.source?.label} />
            </span>
            <p>{t("pastLine", { winters: hist.winters.join(", ") })}</p>
          </div>
        )}
      </details>
    </li>
  );
}
