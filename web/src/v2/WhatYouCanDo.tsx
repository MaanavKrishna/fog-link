// What you can do: the moves open to someone whose trip is hit by fog, in the order they help. Waiting at home and
// another train come first; refunds and rebooking are options among several, each with its rule and source. When a
// trip is saved on this device, only its kinds of travel are shown and the trip is named.
import { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { api } from "../api/client";
import type { Rule } from "../api/types";
import type { JourneyLeg } from "./types";
import { Credits, dayText, placeName, Loading } from "./ui";

const GROUPS: { key: "gTrain" | "gFlight" | "gNotOwed"; mode: "train" | "flight"; ids: string[] }[] = [
  { key: "gTrain", mode: "train", ids: ["train-late-3h", "train-cancelled", "train-missed-connection"] },
  { key: "gFlight", mode: "flight", ids: ["flight-delay-6h", "flight-cancel-refund", "flight-cancel-compensation"] },
  { key: "gNotOwed", mode: "flight", ids: ["flight-delay-meals", "flight-delay-hotel", "flight-separate-tickets"] },
];

function savedLegs(): JourneyLeg[] {
  try {
    const s = JSON.parse(localStorage.getItem("foglink.v2.trip") ?? "null");
    return Array.isArray(s?.legs) ? s.legs : [];
  } catch {
    return [];
  }
}

export function WhatYouCanDo() {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const [rules, setRules] = useState<Rule[] | null | "error">(null);
  useEffect(() => {
    api
      .rules("en") // each rule carries its Hindi text
      .then((r) => setRules(r.data))
      .catch(() => setRules("error"));
  }, []);
  const legs = useMemo(savedLegs, []);
  const travel = legs.filter((l): l is Extract<JourneyLeg, { kind: "train" | "flight" }> => l.kind === "train" || l.kind === "flight");
  const modes = new Set(travel.map((l) => l.kind));
  const show = (m: "train" | "flight") => modes.size === 0 || modes.has(m);
  const byId = (id: string) => (rules && rules !== "error" ? rules.find((r) => r.id === id) : undefined);
  const cancelYourself = rules && rules !== "error" ? rules.filter((r) => r.trigger === "user-cancels" && r.mode === "train") : [];
  const firstTrain = travel.find((l) => l.kind === "train");

  return (
    <main id="main" className="page v2-page wycd" tabIndex={-1}>
      <h1 className="page-title">{t("wyTitle")}</h1>
      <p className="page-lead">{t("wyLead")}</p>
      {travel.length > 0 ? (
        <p className="trip-line">
          <span>
            {t("wyForTrip")}{" "}
            {travel
              .map((l) => `${l.kind === "train" ? t("stepTrain", { number: l.number }) : t("stepFlight", { number: l.number })} (${t("fromTo", { from: placeName(l, "from", lang), to: placeName(l, "to", lang) })}, ${dayText(`${l.date}T12:00:00+05:30`, lang)})`)
              .join("; ")}
          </span>
          <a className="textbtn" href="/">
            {t("wyBack")}
          </a>
        </p>
      ) : (
        <p className="trip-line">{t("wyNoTrip")}</p>
      )}

      <section className="wy-group" aria-labelledby="wy-first">
        <h2 id="wy-first" className="wy-h">
          {t("gFirst")}
        </h2>
        <div className="wy-card">
          <p className="mv-title">{t("wyWait")}</p>
          <p className="mv-reason">{t("wyWaitBody")}</p>
        </div>
        {show("train") && (
          <div className="wy-card">
            <p className="mv-title">{t("wySwitch")}</p>
            <p className="mv-reason">{t("wySwitchBody")}</p>
          </div>
        )}
        <div className="wy-card">
          <p className="mv-title">{t("wyTell")}</p>
          <p className="mv-reason">{t("wyTellBody")}</p>
        </div>
      </section>

      {rules === null && <Loading text={t("loadRules")} rows={3} />}
      {rules === "error" && <p role="alert">{t("wyFailed")}</p>}
      {GROUPS.filter((g) => show(g.mode)).map((g) => (
        <section key={g.key} className="wy-group" aria-labelledby={`wy-${g.key}`}>
          <h2 id={`wy-${g.key}`} className="wy-h">
            {t(g.key)}
          </h2>
          {g.ids.map((id) => {
            const r = byId(id);
            return r ? <RuleCard key={id} r={r} note={id === "train-late-3h" && firstTrain ? t("wyDeadlineFor", { number: firstTrain.number }) : undefined} /> : null;
          })}
        </section>
      ))}

      {show("train") && cancelYourself.length > 0 && (
        <details className="options wy-cancel">
          <summary>{t("gCancel")}</summary>
          <ul>
            {cancelYourself.map((r) => (
              <li key={r.id}>
                <RuleCard r={r} />
              </li>
            ))}
          </ul>
        </details>
      )}
      <Credits sources={rules && rules !== "error" ? rules.map((r) => r.source) : []} />
    </main>
  );
}

function RuleCard({ r, note }: { r: Rule; note?: string }) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const h = lang === "hi" && r.hi ? r.hi : r;
  return (
    <div className="wy-card">
      <p className="wy-when">{h.situation}</p>
      <p className="wy-ent">{h.entitlement}</p>
      <p className="mv-reason">{h.action}</p>
      {note && <p className="wy-note">{note}</p>}
      {r.status === "unsettled" && <p className="wy-unsettled">{t("wyUnsettled")}</p>}
      {h.caveat && (
        <details className="wy-why">
          <summary>{t("why")}</summary>
          <p>{h.caveat}</p>
        </details>
      )}
      <p className="wy-src">
        {t("rule")}:{" "}
        <a href={r.source.url} target="_blank" rel="noreferrer" lang="en">
          {r.source.label}
          {r.source.asOf ? ` (${r.source.asOf})` : ""}
        </a>
      </p>
      <blockquote className="wy-quote" lang="en">
        “{r.quote}”
      </blockquote>
    </div>
  );
}
