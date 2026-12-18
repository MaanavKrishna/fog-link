// The fog forecast's own record: which method each city uses, and the December 2026 forward test on mornings the
// model never saw. Good, weak and too-few-to-say results get the same row, in a fixed order, so no win leads.
import { useEffect, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v2api } from "./api";
import type { FogModelCard, FogTrackRecord, FogTrackSummary } from "./types";
import { Tag, dayText } from "./ui";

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
    v2api.model().then(setCard, () => setCard("none"));
    v2api.fogRecord().then(setRec, () => setRec("none"));
  }, []);
  const city = (icao: string) => place(ICAO_CITY[icao] ?? icao, lang);

  // Airports shown: the model's, then any other with fog mornings in the period, in a fixed alphabetical order.
  const rows =
    rec && rec !== "none"
      ? Object.entries(rec.byAirport)
          .filter(([icao, v]) => rec.modelAirports.includes(icao) || v.summary.fogMornings > 0)
          .sort(([a], [b]) => city(a).localeCompare(city(b)))
      : [];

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
            <p className="rec-note" lang="en">
              {card.selectionNote}
            </p>
          </>
        ) : (
          <p>{t("recMethodsBody")}</p>
        )}
      </section>

      <section className="rec-fog" aria-labelledby="rec-f">
        <h2 id="rec-f" className="kicker">
          {rec && rec !== "none" ? t("recFogTitle", { from: dayText(rec.period.from, lang), to: dayText(rec.period.to, lang) }) : t("recFogTitleNone")}
        </h2>
        {rec === null && <p role="status">{t("working")}</p>}
        {rec === "none" && <p>{t("recFogNone")}</p>}
        {rec && rec !== "none" && (
          <>
            <p>
              {t("recFogLead")} <Tag label="history" />
            </p>
            <ul className="fogrec">
              {rows.map(([icao, v]) => (
                <li key={icao} className="fogrec-row">
                  <p className="fogrec-city">
                    {city(icao)} <span className="fogrec-method">{v.summary.productMethod === "model" ? t("recByModel") : t("recByHistory")}</span>
                  </p>
                  <p>{t("recMornings", { fog: v.summary.fogMornings, all: v.summary.morningsScored })}</p>
                  {v.summary.fogMornings > 0 && (
                    <p>
                      {t("recCaught", { hit: v.summary.outcomes[OUT.hit] ?? 0, fog: v.summary.fogMornings })}
                      {(v.summary.outcomes[OUT.miss] ?? 0) > 0 && <span className="rec-missword"> {t("recMissed", { n: v.summary.outcomes[OUT.miss] })}</span>}
                      {(v.summary.outcomes[OUT.falseAlarm] ?? 0) > 0 && <> {t("recFalse", { n: v.summary.outcomes[OUT.falseAlarm] })}</>}
                    </p>
                  )}
                  <Skill s={v.summary} />
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    </>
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
