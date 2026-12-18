// Words for fog figures, in the active language.
import type { FogBand, Lang } from "../api/types";
import { makeT } from "../i18n/i18n";

/** "600 m", "2.2 km", rounded the way people say distances. */
export function vis(metres: number, lang: Lang): string {
  const t = makeT(lang);
  if (metres >= 1000) {
    const km = Math.round(metres / 100) / 10;
    return t("km", { n: km.toLocaleString("en-IN", { maximumFractionDigits: 1 }) });
  }
  const r = metres < 100 ? Math.round(metres / 10) * 10 : Math.round(metres / 50) * 50;
  return t("m", { n: r.toLocaleString("en-IN") });
}

export function bandWord(b: FogBand, lang: Lang): string {
  const t = makeT(lang);
  return t(b === "clear" ? "bandClear" : b === "mist" ? "bandMist" : b === "fog" ? "bandFog" : "bandDense");
}
