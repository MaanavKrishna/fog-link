// If it goes wrong: what you are owed and what to do, grouped by situation. Each rule is a folded row titled by its
// entitlement, with the rule quote and its source inside. When a trip is saved on this device, the rules for its kinds
// of travel (train, flight) come first under "For your trip"; nothing here says a rule covers a given ticket.
import { useCallback, useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v3RightsStrings } from "../i18n/pages/v3-rights";
import { api } from "../api/client";
import type { Rule } from "../api/types";
import { PlaneIcon, TrainIcon } from "../components/Icons";
import type { JourneyLeg } from "./types";
import { Credits, dayText, placeName } from "./ui";
import { nth, useReveal } from "./FogRecord";

type GroupKey = "g_trainLate" | "g_flightDelay" | "g_flightCancel" | "g_missed" | "g_cancelSelf" | "g_other";
const GROUP_ORDER: GroupKey[] = ["g_trainLate", "g_flightDelay", "g_flightCancel", "g_missed", "g_cancelSelf", "g_other"];

/** The situation each rule's trigger belongs to; a trigger not listed here goes under "Other rules". */
const TRIGGER_GROUP: Record<string, GroupKey> = {
  "train-late-over-3h": "g_trainLate",
  "train-cancelled": "g_trainLate",
  "flight-delayed-over-6h": "g_flightDelay",
  "flight-delayed-2h": "g_flightDelay",
  "flight-delayed-hotel": "g_flightDelay",
  "flight-cancelled": "g_flightCancel",
  "train-missed-connection": "g_missed",
  "missed-onward-flight": "g_missed",
  "user-cancels": "g_cancelSelf",
};

type TravelLeg = Extract<JourneyLeg, { kind: "train" | "flight" }>;
type State = { rules: Rule[]; sample: boolean } | "loading" | "error";

function savedLegs(): JourneyLeg[] {
  try {
    const s = JSON.parse(localStorage.getItem("foglink.v2.trip") ?? "null");
    return Array.isArray(s?.legs) ? s.legs : [];
  } catch {
    return [];
  }
}

/** The first sentence of the entitlement is the row's title; the rest opens with it. Text is shown as sent. */
function splitFirst(s: string): [string, string] {
  const m = /^(.+?[.।])\s+(.+)$/s.exec(s);
  // A very short first sentence ("Nothing in the rules.") says too little alone, so the title keeps the whole text.
  return m && m[1].length >= 40 ? [m[1], m[2]] : [s, ""];
}

function groupRules(rules: Rule[]): [GroupKey, Rule[]][] {
  const by = new Map<GroupKey, Rule[]>();
  for (const r of rules) {
    const g = (r.trigger && TRIGGER_GROUP[r.trigger]) || "g_other";
    by.set(g, [...(by.get(g) ?? []), r]);
  }
  return GROUP_ORDER.filter((g) => by.has(g)).map((g) => [g, by.get(g)!]);
}

export function WhatYouCanDo() {
  const t = usePageT(v3RightsStrings);
  const t2 = usePageT(v2Strings);
  const { lang } = useI18n();
  const [state, setState] = useState<State>("loading");
  const load = useCallback(() => {
    setState("loading");
    api
      .rules("en") // each rule carries its Hindi text
      .then((r) => setState({ rules: r.data, sample: r.origin === "sample" }))
      .catch(() => setState("error"));
  }, []);
  useEffect(load, [load]);

  const legs = useMemo(savedLegs, []);
  const travel = legs.filter((l): l is TravelLeg => l.kind === "train" || l.kind === "flight");
  const modes = new Set(travel.map((l) => l.kind));
  const firstTrain = travel.find((l) => l.kind === "train");
  const rules = typeof state === "object" ? state.rules : [];
  // Rules for the trip's kinds of travel, except cancelling by choice, which is not something fog does to a trip.
  const forTrip = rules.filter((r) => modes.has(r.mode as "train" | "flight") && r.trigger !== "user-cancels");
  const rest = rules.filter((r) => !forTrip.includes(r));
  const legsRv = useReveal<HTMLUListElement>();
  const note = (r: Rule) => (r.id === "train-late-3h" && firstTrain ? t2("wyDeadlineFor", { number: firstTrain.number }) : undefined);

  return (
    <main id="main" className="page r3" tabIndex={-1}>
      <header className="r3-head">
        <h1 className="page-title">{t("rTitle")}</h1>
        <p className="page-lead">{t("rLead")}</p>
      </header>

      <div className="r3-grid">
        <aside className="r3-side">
          {travel.length > 0 ? (
            <div className="r3-trip">
              <p className="r3-k">{t("rLegs")}</p>
              <ul ref={legsRv.ref} className={`r3-legs ${legsRv.cls}`}>
                {travel.map((l, i) => (
                  <li key={i} style={nth(i)}>
                    <span className="r3-icon" aria-label={l.kind === "train" ? t("rTrainKind") : t("rFlightKind")}>
                      {l.kind === "train" ? <TrainIcon /> : <PlaneIcon />}
                    </span>
                    <span className="r3-num">{l.number}</span>
                    <span className="r3-route">
                      {t2("fromTo", {
                        from: placeName(l, "from", lang),
                        to: placeName(l, "to", lang),
                      })}
                    </span>
                    <span className="r3-day">{dayText(`${l.date}T12:00:00+05:30`, lang)}</span>
                  </li>
                ))}
              </ul>
              <a className="textbtn r3-link" href="/">
                {t("rBack")}
              </a>
            </div>
          ) : (
            <p className="r3-empty">
              {t("rNoTrip")}{" "}
              <a className="r3-inline" href="/">
                {t("rCheckTrip")}
              </a>
            </p>
          )}

          <section className="ann r3-first" aria-labelledby="r3-first-h">
            <h2 id="r3-first-h" className="ann-h">
              {t("rFirstH")}
            </h2>
            <ul className="r3-moves">
              <li>
                <strong>{t2("wyWait")}.</strong> {t2("wyWaitBody")}
              </li>
              {(modes.size === 0 || modes.has("train")) && (
                <li>
                  <strong>{t2("wySwitch")}.</strong> {t2("wySwitchBody")}
                </li>
              )}
              <li>
                <strong>{t2("wyTell")}.</strong> {t2("wyTellBody")}
              </li>
            </ul>
          </section>
        </aside>
        <div className="r3-main">
          {state === "loading" && <RulesSkeleton text={t("rLoading")} />}
          {state === "error" && (
            <p className="r3-empty" role="alert">
              {t("rFailed")}{" "}
              <button type="button" className="r3-inline" onClick={load}>
                {t("rRetry")}
              </button>
            </p>
          )}
          {typeof state === "object" && state.sample && <p className="r3-sample">{t2("sampleData")}</p>}

          {forTrip.length > 0 && (
            <section className="r3-part" aria-labelledby="r3-trip-h">
              <h2 id="r3-trip-h" className="r3-h">
                {t("rForTrip")}
              </h2>
              <p className="r3-note">{t("rForTripNote")}</p>
              <Groups rules={forTrip} note={note} idPrefix="trip" />
            </section>
          )}
          {rest.length > 0 && (
            <section className="r3-part" aria-labelledby="r3-rest-h">
              <h2 id="r3-rest-h" className="r3-h">
                {forTrip.length > 0 ? t("rOther") : t("rAll")}
              </h2>
              <Groups rules={rest} note={note} idPrefix="rest" />
            </section>
          )}
        </div>
      </div>

      <Credits sources={rules.map((r) => r.source)} />
    </main>
  );
}

function Groups({ rules, note, idPrefix }: { rules: Rule[]; note: (r: Rule) => string | undefined; idPrefix: string }) {
  const t = usePageT(v3RightsStrings);
  return (
    <>
      {groupRules(rules).map(([g, list]) => (
        <section key={g} className="r3-group" aria-labelledby={`r3-${idPrefix}-${g}`}>
          <h3 id={`r3-${idPrefix}-${g}`} className="r3-gh">
            {t(g)}
          </h3>
          <ul className="r3-rows">
            {list.map((r) => (
              <RuleRow key={r.id} r={r} note={note(r)} />
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

function RuleRow({ r, note }: { r: Rule; note?: string }) {
  const t = usePageT(v3RightsStrings);
  const t2 = usePageT(v2Strings);
  const { lang } = useI18n();
  const h = lang === "hi" && r.hi ? r.hi : r;
  const [title, more] = splitFirst(h.entitlement);
  return (
    <li>
      <details className="r3-row">
        <summary>
          <span className="r3-icon" aria-hidden="true">
            {r.mode === "flight" ? <PlaneIcon /> : <TrainIcon />}
          </span>
          <span className="r3-title">{title}</span>
          {r.status === "unsettled" && <span className="r3-tag">{t("rUnsettledTag")}</span>}
          <span className="r3-chev" aria-hidden="true" />
        </summary>
        <div className="r3-acc">
          <div className="r3-body">
            {more && <p className="r3-more">{more}</p>}
            <dl className="r3-facts">
              <div>
                <dt>{t("rWhen")}</dt>
                <dd>{h.situation}</dd>
              </div>
              <div>
                <dt>{t("rDo")}</dt>
                <dd>{h.action}</dd>
              </div>
            </dl>
            {note && <p className="r3-deadline">{note}</p>}
            {r.status === "unsettled" && <p className="r3-unsettled">{t2("wyUnsettled")}</p>}
            {h.caveat && (
              <div className="r3-caveat">
                <p className="r3-k">{t("rWhy")}</p>
                <p>{h.caveat}</p>
              </div>
            )}
            <blockquote className="r3-quote" lang="en">
              “{r.quote}”
            </blockquote>
            <p className="r3-src">
              {t("rRule")}:{" "}
              <a href={r.source.url} target="_blank" rel="noreferrer" lang="en">
                {r.source.label}
                {r.source.asOf ? ` (${r.source.asOf})` : ""}
              </a>
            </p>
          </div>
        </div>
      </details>
    </li>
  );
}

/** This page's own outline while the rules load: two group headings and their folded rows. */
function RulesSkeleton({ text }: { text: string }) {
  return (
    <div className="r3-skel" role="status" aria-live="polite">
      <p className="r3-skel-text">{text}</p>
      <div aria-hidden="true">
        {[3, 2].map((n, g) => (
          <div key={g} className="r3-skel-group">
            <span className="r3-skel-h" />
            {Array.from({ length: n }, (_, i) => (
              <span key={i} className="r3-skel-row" />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
