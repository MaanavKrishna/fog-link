// Tonight's fog across the cities, worst first: proof that fog is not only Delhi's. One request serves the strip
// and the scene behind the Start screen.
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { bandWord, vis } from "../lib/fogwords";
import type { AirportFog, Label } from "../api/types";
import { Tag, clockText } from "./ui";

export const STRIP_AIRPORTS = ["ATQ", "DEL", "LKO", "VNS", "PAT", "JAI", "IXC", "CCU"];

export function labelOf(f: AirportFog): Label {
  const fr = f.source.freshness;
  return fr === "live" || fr === "forecast" || fr === "history" || fr === "sample" ? fr : "schedule";
}

/** Cities with a visibility now, worst first. */
export function worstFirst(list: AirportFog[]): AirportFog[] {
  return list.filter((f) => f.visibilityM !== null).sort((a, b) => (a.visibilityM ?? 1e9) - (b.visibilityM ?? 1e9));
}

export function TonightStrip({ list, max }: { list: AirportFog[]; max?: number }) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const all = worstFirst(list);
  const rows = max ? all.slice(0, max) : all;
  if (rows.length === 0) return null;
  const at = rows.map((r) => r.observedAt).filter((x): x is string => !!x).sort().pop();
  return (
    <section className="tonight" aria-labelledby="tonight-h">
      <h2 id="tonight-h" className="kicker">
        {t("tonightTitle")}
      </h2>
      <ol className="tonight-list">
        {rows.map((f) => (
          <li key={f.airport.iata} className={`tn tn-${f.band}`}>
            <span className="tn-city">{place(f.airport.city, lang)}</span>
            <span className="tn-bar" aria-hidden="true">
              <span style={{ width: `${barWidth(f.visibilityM!)}%` }} />
            </span>
            <span className="tn-vis time">{vis(f.visibilityM!, lang)}</span>
            <span className="tn-band">{bandWord(f.band, lang)}</span>
          </li>
        ))}
      </ol>
      {max && all.length > max && (
        <a className="textbtn tonight-more" href="/fog/">
          {t("tonightAll", { n: all.length })}
        </a>
      )}
      <p className="tonight-meta">
        <Tag label={labelOf(rows[0])} /> {at && t("tonightAt", { time: clockText(at, lang) })} {t("tonightSource")}
      </p>
    </section>
  );
}

/** Thicker bar for thicker fog: full at 50 m or less, none at 5 km and over (log scale). */
function barWidth(m: number): number {
  const v = Math.max(50, Math.min(5000, m));
  return Math.round((1 - Math.log(v / 50) / Math.log(100)) * 100);
}
