// The fog forecast's own record: which method each city uses, and the December 2026 forward test on mornings the
// model never saw. Good, weak and too-few-to-say results get the same row, in a fixed order, so no win leads.
import { useEffect, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v2api } from "./api";
import type { FogModelCard, FogTrackRecord, FogTrackSummary } from "./types";
import { Tag, dayText, Loading } from "./ui";

/** City names for the reporting airports the forecast covers in North and East India. */
const ICAO_CITY: Record<string, string> = {
  VIDP: "Delhi",
  VILK: "Lucknow",
  VIAR: "Amritsar",
  VEPT: "Patna",
  VEGY: "Gaya",
  VIJP: "Jaipur",
  VEBN: "Varanasi",
  VECC: "Kolkata",
  VEBS: "Bhubaneswar",
  VERC: "Ranchi",
  VICG: "Chandigarh",
  VIAG: "Agra",
  VIKA: "Kanpur",
  VOBL: "Bengaluru",
  VOHS: "Hyderabad",
};

/** The product's area: North and East India, where winter fog stops trains and flights. Others are listed apart. */
const AREA = new Set(["VIDP", "VILK", "VIAR", "VEPT", "VEGY", "VIJP", "VEBN", "VECC", "VERC", "VICG", "VIAG", "VIKA"]);

/** The plain verdict, from the API's skill: a sentence means too few mornings; a number is judged by its range. */
export function verdictOf(s: FogTrackSummary): "better" | "notShown" | "tooFew" {
  if (typeof s.skill === "string") return "tooFew";
  return s.skill.vsClimatologyCi95[0] > 0 ? "better" : "notShown";
}

const OUT = {
  hit: "fog forecast, fog seen",
  miss: "fog not forecast, fog seen (miss)",
  falseAlarm: "fog forecast, not seen (false alarm)",
} as const;

export function FogRecordSection() {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const [card, setCard] = useState<FogModelCard | null | "none">(null);
  const [rec, setRec] = useState<FogTrackRecord | null | "none">(null);
  useEffect(() => {
    v2api.model(lang).then(setCard, () => setCard("none"));
    v2api.fogRecord(lang).then(setRec, () => setRec("none"));
  }, [lang]);
  const city = (icao: string) => place(ICAO_CITY[icao] ?? icao, lang);

  // Airports shown: the model's, then any other with fog mornings in the period, in a fixed alphabetical order.
  const rows =
    rec && rec !== "none"
      ? Object.entries(rec.byAirport)
          .filter(([icao, v]) => rec.modelAirports.includes(icao) || v.summary.fogMornings > 0)
          .sort(([a], [b]) => (ICAO_CITY[a] ?? a).localeCompare(ICAO_CITY[b] ?? b))
      : [];
  const inArea = rows.filter(([icao]) => AREA.has(icao));
  const elsewhere = rows.filter(([icao]) => !AREA.has(icao));

  return (
    <>
      <section className="rec-methods" aria-labelledby="rec-m">
        <h2 id="rec-m" className="kicker">
          {t("recMethods")}
        </h2>
        {card && card !== "none" ? (
          <>
            <p>
              {t("recModelAt", { cities: card.modelAirports.map(city).join(", ") })} {t("recElsewhere")}
            </p>
            {!card.gatePassed && <p>{t("recGateFailed")}</p>}
            {card.selectionNoteShort ? (
              <p className="rec-note">{card.selectionNoteShort}</p>
            ) : (
              <p className="rec-note" lang="en">
                {card.selectionNote}
              </p>
            )}
          </>
        ) : (
          <p>{t("recMethodsBody")}</p>
        )}
      </section>

      <section className="rec-fog" aria-labelledby="rec-f">
        <h2 id="rec-f" className="kicker">
          {rec && rec !== "none" ? t("recFogTitle", { from: dayText(rec.period.from, lang), to: dayText(rec.period.to, lang) }) : t("recFogTitleNone")}
        </h2>
        {rec === null && <Loading text={t("loadFogRecord")} rows={3} />}
        {rec === "none" && <p>{t("recFogNone")}</p>}
        {rec && rec !== "none" && (
          <>
            <p>
              {t("recFogLead")} <Tag label="history" />
            </p>
            {rec.note && <p className="rec-note">{rec.note}</p>}
            <h3 className="fogrec-group">{t("recArea")}</h3>
            <Cards rows={inArea} city={city} />
            {elsewhere.length > 0 && (
              <>
                <h3 className="fogrec-group">{t("recOther")}</h3>
                <Cards rows={elsewhere} city={city} />
              </>
            )}
          </>
        )}
      </section>
    </>
  );
}

function Cards({ rows, city }: { rows: [string, FogTrackRecord["byAirport"][string]][]; city: (icao: string) => string }) {
  const t = usePageT(v2Strings);
  return (
    <ul className="fogrec">
      {rows.map(([icao, v]) => {
        const verdict = verdictOf(v.summary);
        const miss = v.summary.outcomes[OUT.miss] ?? 0;
        const fa = v.summary.outcomes[OUT.falseAlarm] ?? 0;
        return (
          <li key={icao} className={`fogrec-row fogrec-${verdict}`}>
            <p className="fogrec-city">
              {city(icao)} <span className="fogrec-method">{v.summary.productMethod === "model" ? t("recByModel") : t("recByHistory")}</span>
            </p>
            <p className="fogrec-verdict">{verdict === "better" ? t("recVBetter") : verdict === "notShown" ? t("recVNotShown") : t("recVTooFew")}</p>
            <p className="fogrec-counts">
              {t("recMornings", { fog: v.summary.fogMornings, all: v.summary.morningsScored })}
              {v.summary.fogMornings > 0 && <> {t("recCaught", { hit: v.summary.outcomes[OUT.hit] ?? 0, fog: v.summary.fogMornings })}</>}
              {miss > 0 && <span className="rec-missword"> {t("recMissed", { n: miss })}</span>}
              {fa > 0 && <> {t("recFalse", { n: fa })}</>}
            </p>
            {verdict !== "tooFew" && (v.summary.skillText ? <p className="fogrec-skill">{v.summary.skillText}</p> : <Skill s={v.summary} />)}
          </li>
        );
      })}
    </ul>
  );
}

function Skill({ s }: { s: FogTrackSummary }) {
  const t = usePageT(v2Strings);
  if (typeof s.skill === "string")
    return (
      <p className="fogrec-skill" lang="en">
        {s.skill}
      </p>
    );
  const r = (x: number) => x.toFixed(2);
  return (
    <p className="fogrec-skill">
      {t("recSkill", { v: r(s.skill.vsClimatology), lo: r(s.skill.vsClimatologyCi95[0]), hi: r(s.skill.vsClimatologyCi95[1]) })}
    </p>
  );
}
