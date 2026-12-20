// Fog along the route, stop by stop: when the train or flight passes, which figure is used (live report, forecast or
// past winters), and the reporting airport by name with its distance when it is not near the stop. Then how the
// arrival range was built, one line per input, in the order the API applied them.
import { useEffect, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { bandWord, vis } from "../lib/fogwords";
import type { JourneyAssessment, Lang, RouteFogStop } from "./types";
import { AIRPORT_CITY, Tag, clockText } from "./ui";

/** Beyond this the airport's report is named with its distance, so nobody takes it for the station itself. */
const NEAR_KM = 25;

export function RouteFog({ a }: { a: JourneyAssessment }) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const sample = a.sources.some((s) => s.freshness === "sample");
  const inputs = a.legs.flatMap((l) => l.inputs.map((x) => ({ leg: l.legId, x })));
  // On a phone the stop list folds (it is long); on a wide screen, or when the route link is followed, it is open.
  const [open, setOpen] = useState(() => typeof window !== "undefined" && (matchMedia("(min-width: 1024px)").matches || location.hash === "#route"));
  useEffect(() => {
    const on = () => location.hash === "#route" && setOpen(true);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  if (a.routeFog.length === 0) return null;
  return (
    <section className="route" id="route" aria-labelledby="route-h">
      <h2 id="route-h" className="kicker">
        {t("fogRoute")}
      </h2>
      <details className="stops-fold" open={open} onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}>
        <summary>{t("routeStops", { n: a.routeFog.length })}</summary>
        <ol className="stops">
          {a.routeFog.filter(hasNews).map((s) => (
            <Stop key={`${s.legId}-${s.code}`} s={s} lang={lang} apiLang={a.journey.lang} sample={sample} />
          ))}
        </ol>
        {a.routeFog.some((s) => !hasNews(s)) && (
          <details className="stops-quiet">
            <summary>{t("routeQuiet", { n: a.routeFog.filter((s) => !hasNews(s)).length })}</summary>
            <ol className="stops">
              {a.routeFog.filter((s) => !hasNews(s)).map((s) => (
                <Stop key={`${s.legId}-${s.code}`} s={s} lang={lang} apiLang={a.journey.lang} sample={sample} />
              ))}
            </ol>
          </details>
        )}
      </details>
      {inputs.length > 0 && (
        <details className="options built">
          <summary>{t("howBuilt")}</summary>
          <ul>
            {inputs.map(({ leg, x }, i) => (
              <li key={`${leg}-${i}`}>
                <span lang={a.journey.lang}>{x.text}</span> <Tag label={x.label} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

/** A stop worth showing at once: a report or forecast below 1 km, fog odds of at least 1 morning in 10, or a past
 *  winters' share of at least 5%. The rest fold under one line. */
export function hasNews(s: RouteFogStop): boolean {
  const v = s.method === "live" ? s.live?.visibilityM : s.method === "forecast" ? s.forecast?.visibilityM : null;
  if (v != null && v < 1000) return true;
  const fp = s.fogProbability;
  if (fp && (fp.supersededBy || Math.round(fp.probability * 10) >= 1)) return true;
  return s.method === "climatology" && (s.historicalPctBelow550 ?? 0) >= 5;
}

/** Chance of fog in the passing hour, in words, always with the method that produced it. */
function Odds({ fp, lang, apiLang, sample }: { fp: NonNullable<RouteFogStop["fogProbability"]>; lang: Lang; apiLang: Lang; sample: boolean }) {
  const t = usePageT(v2Strings);
  // An official forecast or a report with fog at that hour outranks the odds: the stop's figure above says it, and
  // the API's sentence says why.
  if (fp.supersededBy)
    return (
      <p className="stop-odds" lang={apiLang}>
        {fp.text}
      </p>
    );
  const n = Math.round(fp.probability * 10);
  const words = n <= 0 ? t("oddsUnder1") : n >= 10 ? t("oddsAll") : t("oddsN", { n });
  return (
    <p className="stop-odds">
      {t("oddsLead", { words })} <Tag label={sample ? "sample" : fp.label} />
      <br />
      <span className="stop-src">
        {fp.method === "model" ? t("oddsModel") : t("oddsHistory")}
        {fp.blend && <> {t("oddsBlend", { time: clockText(fp.blend.liveObservedAt, lang) })}</>}
      </span>
    </p>
  );
}

function Stop({ s, lang, apiLang, sample }: { s: RouteFogStop; lang: Lang; apiLang: Lang; sample: boolean }) {
  const t = usePageT(v2Strings);
  const label = sample ? "sample" : s.method === "live" ? "live" : s.method === "forecast" ? "forecast" : "history";
  const fig =
    s.method === "live" && s.live?.visibilityM != null
      ? `${vis(s.live.visibilityM, lang)}, ${bandWord(s.live.band, lang)}`
      : s.method === "forecast" && s.forecast?.visibilityM != null
        ? `${vis(s.forecast.visibilityM, lang)}, ${bandWord(s.forecast.band, lang)}`
        : s.method === "climatology" && s.historicalPctBelow550 != null
          ? Math.round(s.historicalPctBelow550) < 1
            ? t("histRare")
            : t("histOdds", { pct: Math.round(s.historicalPctBelow550) })
          : t("noFogFigure");
  const band = s.method === "live" ? s.live?.band : s.method === "forecast" ? s.forecast?.band : undefined;
  const far = s.distanceKm != null && s.distanceKm > NEAR_KM;
  const apName = s.airport ? place(s.airport.city ?? AIRPORT_CITY[s.airport.iata] ?? s.airport.name, lang) : null;
  return (
    <li className={`stop${band ? ` stop-${band}` : ""}`}>
      <span className="stop-time time">{s.passAt ? clockText(s.passAt.likely, lang) : "–"}</span>
      <span className="stop-dot" aria-hidden="true" />
      <div className="stop-body">
        <p className="stop-name">{place(s.name ?? s.code, lang)}</p>
        {/* Past winters' share and the odds are the same fact: when the odds are shown, the share is not. */}
        {!(s.fogProbability && !s.fogProbability.supersededBy && (s.method === "climatology" || s.method === "none")) && (
          <p className="stop-fog">
            {fig} <Tag label={label} />
          </p>
        )}
        {s.fogProbability && <Odds fp={s.fogProbability} lang={lang} apiLang={apiLang} sample={sample} />}
        {s.airportText ? (
          <p className="stop-src" lang={apiLang}>
            {s.airportText} {(s.caveatTexts ?? []).join(" ")}
          </p>
        ) : apName && (
          <p className="stop-src">
            {far ? t("airportFar", { airport: apName, km: Math.round(s.distanceKm!) }) : t("airportNear", { airport: apName })}
            {s.caveats.includes("airport-reports-rarely") && <> {t("rc_airport-reports-rarely")}</>}
          </p>
        )}
      </div>
    </li>
  );
}
