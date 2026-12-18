// The answer when a train cannot be timed. No leave time and no "leave as planned": the API's sentence, plainly, and
// the next step for that cause. A station of the same city that the train does use is one tap away.
import { useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { Lamps } from "../components/Lamps";
import type { JourneyAssessment, JourneyLeg, LegEstimate } from "./types";
import { Credits, boardName, clockText, dayText, otherDay, placeLabel, placeName } from "./ui";

export type Suggested = NonNullable<NonNullable<LegEstimate["problem"]>["suggestedStation"]>;

export function CannotAssess({
  a,
  onEdit,
  onRetry,
  onUseStation,
}: {
  a: JourneyAssessment;
  onEdit: () => void;
  onRetry: () => void;
  /** Put this station into the leg (as boarding or alighting station) and ask again. */
  onUseStation: (legId: string, s: Suggested) => void;
}) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const legs = a.journey.legs;
  const bad = a.legs.find((l) => l.problem) ?? a.legs[0];
  const p = bad?.problem;
  const leg = legs.find((l) => l.id === bad?.legId);
  const train = leg && (leg.kind === "train" || leg.kind === "flight") ? leg : undefined;
  const suggestions = p ? [...(p.suggestedStations ?? []), ...(p.suggestedStation ? [p.suggestedStation] : [])].filter((s, i, all) => all.findIndex((x) => x.code === s.code && x.role === s.role) === i) : [];
  const code = p?.reasonCode;
  const sentence = p?.text ?? a.recommendedMove.text;
  return (
    <main id="main" className="v2-answer v2-cannot" tabIndex={-1}>
      <div className="stage-wrap answer-stage">
        <Lamps
          visibilityM={null}
          variant={train?.kind === "flight" ? "airport" : "station"}
          board={train ? { en: boardName(placeName(train, "from", "en")), hi: boardName(placeName(train, "from", "hi")) } : undefined}
          className="stage"
        />
      </div>
      <section className="leave" aria-labelledby="answer-title">
        {train && (
          <p className="trip-line">
            <span>
              {train.kind === "train" ? t("stepTrain", { number: train.number }) : t("stepFlight", { number: train.number })},{" "}
              {t("fromTo", { from: placeName(train, "from", lang), to: placeName(train, "to", lang) })}
            </span>
          </p>
        )}
        <p className="kicker">{t("cannotKicker")}</p>
        <h1 id="answer-title" className="cannot-title" tabIndex={-1} lang={a.journey.lang}>
          {sentence}
        </h1>
        {p?.trainRoute && suggestions.length === 0 && <p className="leave-range">{t("cannotRuns", { from: placeLabel(p.trainRoute.from, legs, lang), to: placeLabel(p.trainRoute.to, legs, lang) })}</p>}

        <div className="cannot-next">
          {suggestions.map((s) => (
            <button key={`${s.role}-${s.code}`} type="button" className="board" onClick={() => leg && onUseStation(leg.id, s)}>
              <span className="label">{t(s.role === "from" ? "cannotUseFrom" : "cannotUseTo", { name: lang === "hi" && s.nameHi ? s.nameHi : s.name })}</span>
            </button>
          ))}
          {code === "train-data-limit" && (
            <p>
              {p?.resetsAt
                ? t("cannotLimitAt", { time: `${otherDay(p.resetsAt, Date.parse(a.generatedAt)) ? `${dayText(p.resetsAt, lang)}, ` : ""}${clockText(p.resetsAt, lang)}` })
                : t("cannotLimit")}
            </p>
          )}
          {code === "source-down" && (
            <button type="button" className="board" onClick={onRetry}>
              <span className="label">{t("retry")}</span>
            </button>
          )}
          {code === "train-not-found" && <p>{t("cannotNotFound")}</p>}
          {code === "train-does-not-run-that-day" && <p>{t("cannotDay")}</p>}
          {code === "train-does-not-run-this-way" && <p>{t("cannotWay")}</p>}
          {code === "station-not-on-route" && suggestions.length === 0 && <p>{t("cannotStation")}</p>}
          <button type="button" className={suggestions.length || code === "source-down" ? "textbtn" : "board"} onClick={onEdit}>
            {suggestions.length || code === "source-down" ? t("editTrip") : <span className="label">{t("cannotFix")}</span>}
          </button>
        </div>
        <p className="privacy-line">{t("cannotNoGuess")}</p>
        <Credits sources={a.sources} />
      </section>
    </main>
  );
}

/** Put a suggested station into the leg: the code, and the name so the screen can show it. */
export function withStation(legs: JourneyLeg[], legId: string, s: Suggested): JourneyLeg[] {
  return legs.map((l) => {
    if (l.id !== legId || l.kind !== "train") return l;
    return s.role === "from" ? { ...l, from: s.code, fromName: s.name, fromNameHi: s.nameHi } : { ...l, to: s.code, toName: s.name, toNameHi: s.nameHi };
  });
}
