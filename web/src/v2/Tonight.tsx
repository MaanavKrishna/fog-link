// Tonight's fog across the cities, worst first: proof that fog is not only Delhi's. One request serves the strip
// and the lamps on the Start screen.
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

/**
 * Halo size and softness for a visibility: thick fog is a big soft halo around a faint lamp, clear air a small crisp
 * dot. Drawing only; no rule uses it. Visibility on a log scale between 50 m and 5 km.
 */
export function lampLook(visibilityM: number): { halo: number; blur: number; core: number } {
  const v = Math.min(5000, Math.max(50, visibilityM));
  const k = 1 - (Math.log(v) - Math.log(50)) / (Math.log(5000) - Math.log(50)); // 1 dense, 0 clear
  return { halo: Math.round(24 + k * 120), blur: Math.round(k * 22), core: Math.round(14 - k * 4) };
}

/** Tonight's thickest cities as lamps seen through fog, each with its visibility and label. */
export function FogLamps({ list, max = 3 }: { list: AirportFog[]; max?: number }) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const all = worstFirst(list);
  const rows = all.slice(0, max);
  if (rows.length === 0) return null;
  const at = rows.map((r) => r.observedAt).filter((x): x is string => !!x).sort().pop();
  return (
    <section className="flamps" aria-labelledby="flamps-h">
      <h2 id="flamps-h" className="v3-h">
        {t("tonightTitle")}
      </h2>
      <ol className="flamps-list">
        {rows.map((f) => {
          const look = lampLook(f.visibilityM!);
          return (
            <li key={f.airport.iata} className={`flamp flamp-${f.band}`}>
              <span className="flamp-lamp" aria-hidden="true" style={{ ["--halo" as string]: `${look.halo}px`, ["--blur" as string]: `${look.blur}px`, ["--core" as string]: `${look.core}px` }} />
              <span className="flamp-city">{place(f.airport.city, lang)}</span>
              <span className="flamp-vis time">{vis(f.visibilityM!, lang)}</span>
              <span className="flamp-band">
                {bandWord(f.band, lang)} <Tag label={labelOf(f)} />
              </span>
            </li>
          );
        })}
      </ol>
      <p className="tonight-meta">
        {at && t("tonightAt", { time: clockText(at, lang) })} {t("tonightSource")}{" "}
        {all.length > max && (
          <a className="textbtn" href="/fog/">
            {t("tonightAll", { n: all.length })}
          </a>
        )}
      </p>
    </section>
  );
}
