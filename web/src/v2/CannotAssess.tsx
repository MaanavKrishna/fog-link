// The answer when a train cannot be timed. No leave time and no "leave as planned": the API's sentence, plainly, and
// the next step for that cause. A station of the same city that the train does use is one tap away. Below, the legs
// that were read, as board rows without levels.
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v3bStrings } from "../i18n/pages/v3b";
import { Lamps } from "../components/Lamps";
import { BoardRow, ChangeRow, PointRow } from "../v3/parts";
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
  const tb = usePageT(v3bStrings);
  const { lang } = useI18n();
  const legs = a.journey.legs;
  const bad = a.legs.find((l) => l.problem) ?? a.legs[0];
  const p = bad?.problem;
  const leg = legs.find((l) => l.id === bad?.legId);
  const train = leg && (leg.kind === "train" || leg.kind === "flight") ? leg : undefined;
  const suggestions = p ? [...(p.suggestedStations ?? []), ...(p.suggestedStation ? [p.suggestedStation] : [])].filter((s, i, all) => all.findIndex((x) => x.code === s.code && x.role === s.role) === i) : [];
  const code = p?.reasonCode;
  const sentence = p?.text ?? a.recommendedMove.text;
  const firstAction = suggestions.length > 0 || code === "source-down";
  return (
    <main id="main" className="v3-answer v3b v3b-cannot" tabIndex={-1}>
      <div className="stage-wrap answer-stage v3-stage">
        <Lamps
          visibilityM={null}
          variant={train?.kind === "flight" ? "airport" : "station"}
          board={train ? { en: boardName(placeName(train, "from", "en")), hi: boardName(placeName(train, "from", "hi")) } : undefined}
          className="stage"
        />
      </div>
      <div className="v3-cols">
        <div className="v3-left">
          <section className="v3-verdict" aria-labelledby="answer-title">
            {train && (
              <p className="v3-kicker">
                {train.kind === "train" ? t("stepTrain", { number: train.number }) : t("stepFlight", { number: train.number })},{" "}
                {t("fromTo", { from: placeName(train, "from", lang), to: placeName(train, "to", lang) })}
              </p>
            )}
            <h1 id="answer-title" className="v3b-title v3-in" tabIndex={-1}>
              {tb("cvTitle")}
            </h1>
            <p className="v3b-reason" lang={a.journey.lang}>
              {sentence}
            </p>
            {p?.trainRoute && !p.text && suggestions.length === 0 && <p className="v3b-hint">{t("cannotRuns", { from: placeLabel(p.trainRoute.from, legs, lang), to: placeLabel(p.trainRoute.to, legs, lang) })}</p>}
            {code === "train-data-limit" && (
              <p className="v3b-hint">
                {p?.resetsAt
                  ? t("cannotLimitAt", { time: `${otherDay(p.resetsAt, Date.parse(a.generatedAt)) ? `${dayText(p.resetsAt, lang)}, ` : ""}${clockText(p.resetsAt, lang)}` })
                  : t("cannotLimit")}
              </p>
            )}
            {code === "train-not-found" && <p className="v3b-hint">{t("cannotNotFound")}</p>}
            {code === "train-does-not-run-that-day" && <p className="v3b-hint">{t("cannotDay")}</p>}
            {code === "train-does-not-run-this-way" && <p className="v3b-hint">{t("cannotWay")}</p>}
            {code === "station-not-on-route" && !p?.text && suggestions.length === 0 && <p className="v3b-hint">{t("cannotStation")}</p>}
          </section>

          <div className="v3b-acts">
            {suggestions.map((s) => (
              <button key={`${s.role}-${s.code}`} type="button" className="board" onClick={() => leg && onUseStation(leg.id, s)}>
                <span className="label">{t(s.role === "from" ? "cannotUseFrom" : "cannotUseTo", { name: lang === "hi" && s.nameHi ? s.nameHi : s.name })}</span>
              </button>
            ))}
            {code === "source-down" && (
              <button type="button" className="board" onClick={onRetry}>
                <span className="label">{t("retry")}</span>
              </button>
            )}
            {firstAction ? (
              <button type="button" className="v3b-second" onClick={onEdit}>
                {t("editTrip")}
              </button>
            ) : (
              <button type="button" className="board" onClick={onEdit}>
                <span className="label">{t("cannotFix")}</span>
              </button>
            )}
          </div>

          <section className="v3b-read" aria-labelledby="cv-read">
            <h2 id="cv-read" className="v3-h">
              {tb("cvRead")}
            </h2>
            <ReadBoard legs={legs} badId={leg?.id} />
          </section>

          <p className="privacy-line">{t("cannotNoGuess")}</p>
          <Credits sources={a.sources} />
        </div>
      </div>
    </main>
  );
}

/** The legs as they were read: time, number, from and to. No levels: nothing here was assessed. */
function ReadBoard({ legs, badId }: { legs: JourneyLeg[]; badId?: string }) {
  const t = usePageT(v2Strings);
  const tb = usePageT(v3bStrings);
  const { lang } = useI18n();
  let prevDay = "";
  const rows = legs.map((l, i) => {
    const style = { "--i": i } as React.CSSProperties;
    if (l.kind === "train" || l.kind === "flight") {
      const at = l.scheduledDep;
      const day = at ? at.slice(0, 10) : l.date;
      const showDay = day !== prevDay && i > 0;
      prevDay = day;
      const name = `${l.kind === "train" ? t("stepTrain", { number: l.number }) : t("stepFlight", { number: l.number })}, ${t("fromTo", { from: placeName(l, "from", lang), to: placeName(l, "to", lang) })}`;
      return (
        <BoardRow
          key={l.id}
          time={at ? clockText(at, lang) : "–"}
          day={showDay ? dayText(at ?? `${l.date}T00:00:00+05:30`, lang) : undefined}
          number={l.number}
          kind={l.kind}
          route={t("fromTo", { from: boardName(placeName(l, "from", lang)), to: boardName(placeName(l, "to", lang)) })}
          level={null}
          fact={l.id === badId ? <span className="v3b-bad">{tb("cvThisOne")}</span> : undefined}
          openLabel={name}
          style={style}
        />
      );
    }
    if (l.kind === "appointment") return <PointRow key={l.id} time={clockText(l.by, lang)} title={t("stepAppointment", { place: placeLabel(l.place, legs, lang), time: clockText(l.by, lang) })} style={style} />;
    return <ChangeRow key={l.id} level={null} title={l.note ? t("reachStation", { place: place(l.note, lang) }) : t("ground", { min: l.minutes })} line={l.note ? t("ground", { min: l.minutes }) : ""} style={style} />;
  });
  return <ol className="board-list">{rows}</ol>;
}

/** Put a suggested station into the leg: the code, and the name so the screen can show it. */
export function withStation(legs: JourneyLeg[], legId: string, s: Suggested): JourneyLeg[] {
  return legs.map((l) => {
    if (l.id !== legId || l.kind !== "train") return l;
    return s.role === "from" ? { ...l, from: s.code, fromName: s.name, fromNameHi: s.nameHi } : { ...l, to: s.code, toName: s.name, toNameHi: s.nameHi };
  });
}
