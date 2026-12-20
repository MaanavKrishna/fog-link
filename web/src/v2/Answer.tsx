// Answer: the time to leave home, very large, over the scene of the station tonight. Then the one move, the other
// options, and the door-to-door timeline with the weakest link first. Every number carries its source label.
// Wording comes from the API's codes, so a language flip needs no new request; the API's own sentences (which
// carry numbers the codes do not) are shown with their language marked.
import { Fragment, useRef, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { Lamps } from "../components/Lamps";
import { PlaneIcon, ShareIcon, TrainIcon, WatchIcon } from "../components/Icons";
import type { TimeRange, Handover, JourneyAssessment, JourneyLeg, Lang, LegEstimate, Move, TripSummary } from "./types";
import { RouteFog } from "./RouteFog";
import { ChangeAbsorb, LaterTrains, LegRecord, LevelWord, RiskBlock, RiskList } from "./RiskViews";
import { riskSummaryOf, risksOf, topLevel } from "./risk";
import { answeredLegs, handoverKind, headlineAndMove, isPoint, spareAfterAllowance, timetableCause } from "./journey";
import { AIRPORT_CITY, Credits, Tag, boardName, placeLabel, clock, clockText, dayText, otherDay, minutesText, placeName, rangeText } from "./ui";

/** A temperature older than this is not "outside now", so it is not shown. */
const TEMP_MAX_AGE = 3 * 3600_000;

type T = ReturnType<typeof usePageT<typeof v2Strings.en>>;

export function AnswerScreen({
  a,
  audioUrl,
  onEdit,
  onWatch,
  onShare,
  onRoute,
  onWatchTrip,
  recorded,
}: {
  /** A recorded answer: shown with its time, never as live, and judged against the time it was made. */
  recorded?: boolean;
  a: JourneyAssessment;
  /** Spoken answer for the active language, or null when the API has none. */
  audioUrl: string | null;
  onEdit: () => void;
  onWatch: () => void;
  onShare: () => void;
  onRoute?: () => void;
  /** A later trip of a longer plan: watch its legs (only offered once the API says a watch can start). */
  onWatchTrip?: (trip: TripSummary) => void;
}) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const sample = a.sources.some((s) => s.freshness === "sample");
  // A plan of several trips is answered one trip at a time: the timeline shows only the trip being answered.
  const legs = answeredLegs(a);
  const nowTrip = a.trips?.find((x) => x.state === "now");
  const first = legs.find((l): l is Extract<JourneyLeg, { kind: "train" | "flight" }> => l.kind === "train" || l.kind === "flight");
  const scene = first?.kind === "flight" ? "airport" : "station";
  const board = first ? { en: boardName(placeName(first, "from", "en")), hi: boardName(placeName(first, "from", "hi")) } : undefined;
  const lh = a.leaveHome;
  const weakH = a.weakestLink?.handover ? a.handovers.find((h) => h.fromLegId === a.weakestLink!.handover!.fromLegId && h.toLegId === a.weakestLink!.handover!.toLegId) : undefined;
  const firstStop = a.routeFog[0];
  const vis = firstStop?.live?.visibilityM ?? firstStop?.forecast?.visibilityM ?? null;

  const { headline, move } = headlineAndMove(a);
  const moveEst = a.legs.find((l) => l.legId === (move.legId ?? first?.id));
  const noLive = !!moveEst && !moveEst.inputs.some((i) => i.label === "live");
  const moveLeg = legs.find((l) => l.id === (move.legId ?? first?.id));
  const state = headline.state;
  const leaveAt = headline.state === "wait" || headline.state === "planned" ? headline.at : null;
  const leave = leaveAt ? clock(leaveAt, lang) : null;
  // One time, not a range, when the window's ends are the same: then it is a "leave by".
  const point = !!lh && isPoint(lh.range);
  const span = (r: { earliest: string; latest: string; likely: string }) =>
    isPoint(r) ? t("atTime", { time: clockText(r.likely, lang) }) : t("rangeLine", rangeText(r as TimeRange, lang));
  const now = recorded ? Date.parse(a.generatedAt) : Date.now();

  return (
    <main id="main" className="v2-answer" tabIndex={-1}>
      <div className="stage-wrap answer-stage">
        <Lamps visibilityM={vis} variant={scene} board={board} at={lh ? Date.parse(lh.range.likely) : undefined} className="stage" />
      </div>

      <section className="leave" aria-labelledby="answer-title">
        {recorded && (
          <p className="sample-banner">
            <span>{t("recordedBanner", { day: dayText(a.generatedAt, lang), time: clockText(a.generatedAt, lang) })}</span>
            <button type="button" className="textbtn" onClick={onEdit}>
              {t("sampleUse")}
            </button>
          </p>
        )}
        {sample && (
          <p className="sample-banner">
            <span>{t("sampleBanner")}</span>
            <button type="button" className="textbtn" onClick={onEdit}>
              {t("sampleUse")}
            </button>
          </p>
        )}
        {nowTrip && a.trips && (
          <p className="trip-of">
            {nowTrip.start ? t("tripOf", { n: nowTrip.index, total: a.trips.length, day: dayText(nowTrip.start, lang) }) : t("tripOf", { n: nowTrip.index, total: a.trips.length, day: "" }).replace(/,\s*$/, "")}
          </p>
        )}
        {!sample && !recorded && first && (
          <p className="trip-line">
            <span>
              {first.kind === "train" ? t("stepTrain", { number: first.number }) : t("stepFlight", { number: first.number })},{" "}
              {t("fromTo", { from: placeName(first, "from", lang), to: placeName(first, "to", lang) })}
            </span>
            <button type="button" className="textbtn" onClick={onEdit}>
              {t("editTrip")}
            </button>
          </p>
        )}
        <h1 id="answer-title" className="leave-title" tabIndex={-1}>
          {state === "wait" && <span className="leave-not">{t("notYet")}</span>}
          {/* A leave time on another day says which day: 12:25 am is tomorrow night, not an hour ago. */}
          {leaveAt && otherDay(leaveAt, now) && <span className="leave-day">{dayText(leaveAt, lang)}</span>}
          {state === "unknown" ? (
            <span className="leave-not">{t("noLeave")}</span>
          ) : state === "now" ? (
            <span className="leave-big">{t("leaveNow")}</span>
          ) : headline.state === "by" ? (
            <>
              <span className="leave-big">{t("leaveNow")}</span>
              <span className="leave-not">{t("leaveByLine", { time: clockText(headline.at, lang) })}</span>
            </>
          ) : !leave ? (
            <span className="leave-big">{t("mk_leave-as-planned")}</span>
          ) : lang === "hi" ? (
            <span className="leave-big">
              <span className="leave-part">{leave.part}</span> <span className="leave-time time">{leave.time}</span>{" "}
              <span className="leave-word">{point ? "तक निकलिए" : "पर निकलिए"}</span>
            </span>
          ) : (
            <span className="leave-big">
              <span className="leave-word">{point ? "Leave by" : "Leave at"}</span> <span className="leave-time time">{leave.time}</span>
              <span className="leave-part">{leave.part}</span>
            </span>
          )}
        </h1>
        {headline.state === "wait" && headline.by && (
          <p className="leave-range">{t("noLaterThan", { time: clockText(headline.by, lang) })}</p>
        )}
        {first?.kind === "train" && <TimetableLine est={a.legs.find((l) => l.legId === first.id)} t={t} lang={a.journey.lang} />}
        {lh && !point && (
          <p className="leave-range">
            {t("rangeLine", rangeText(lh.range, lang))} <Tag label={lh.range.label} />
          </p>
        )}
        {lh && point && (
          <p className="leave-range">
            <Tag label={lh.range.label} />
          </p>
        )}

        <div className="leave-meta">
          {a.temperature && Math.abs(now - Date.parse(a.temperature.observedAt)) <= TEMP_MAX_AGE && (
            <p className="temp">
              <span className="temp-c time">{t("outside", { c: Math.round(a.temperature.celsius) })}</span>{" "}
              <span className="temp-at">{t("outsideAt", { place: place(AIRPORT_CITY[a.temperature.airportIata] ?? a.temperature.airportIata, lang) })}</span>{" "}
              <Tag label={a.temperature.label} />
            </p>
          )}
          {a.temperatureNote && (
            <p className="temp-note" lang={a.journey.lang}>
              {a.temperatureNote.text}
            </p>
          )}
          <Speak url={audioUrl} lang={lang} />
        </div>
      </section>

      <section className="move" aria-labelledby="move-h">
        <h2 id="move-h" className="kicker">
          {t("doThis")}
        </h2>
        <MoveBlock m={move} t={t} lang={lang} big noLive={noLive} flightFrom={moveLeg?.kind === "flight" ? placeName(moveLeg, "from", lang) : undefined} />
        {move.check?.text && (
          <div className="mv-check">
            <p lang={a.journey.lang}>{move.check.text}</p>
            {move.check.ruleId && (
              <a className="mv-rule" href="/rights/">
                {t("rule")}
              </a>
            )}
          </div>
        )}
        {a.otherMoves.length > 0 && (
          <details className="options">
            <summary>
              {t("otherOptions")} <span className="count">{a.otherMoves.length}</span>
            </summary>
            <ul>
              {a.otherMoves.map((m) => (
                <li key={`${m.kind}-${m.rank}`}>
                  <MoveBlock m={m} t={t} lang={lang} />
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      {/* The actions follow the move (on a phone too, so the bar never covers the page). */}
      <div className="actionbar">
        <button type="button" className="board" onClick={onWatch}>
          <WatchIcon />
          <span className="label">{t("keepWatching")}</span>
        </button>
        <button type="button" className="tool" onClick={onShare} aria-label={t("shareReceiver")}>
          <ShareIcon />
          {t("shareShort")}
        </button>
      </div>

      {/* What could go wrong on this trip: the API's ranked risks, after the move and before the detail. */}
      <RiskBlock risks={risksOf(a)} present={Array.isArray(a.risks)} apiLang={a.journey.lang} summary={a.riskSummary} />

      {/* The rest of a longer plan comes straight after the move, before the detail of this trip. */}
      {a.trips && a.trips.length > 1 && <LaterTrips a={a} now={now} t={t} lang={lang} onWatchTrip={onWatchTrip} />}

      {/* On wide screens the door-to-door line and fog along the route sit side by side. */}
      <div className="answer-more">
      <section className="door" aria-labelledby="door-h">
        <h2 id="door-h" className="kicker">
          {t("doorToDoor")}
        </h2>
        {weakH && (
          <div className={`weak weak-${weakH.verdict}`}>
            <p className="weak-k">{t("weakest")}</p>
            <p className="weak-what">
              {handoverTitle(weakH, legs, t, lang)} <VerdictWord v={weakH.verdict} t={t} />
            </p>
            {/* The API's sentence: the spare time after the allowance, and the allowance itself. */}
            {weakH.text ? (
              <p className="weak-sub" lang={a.journey.lang}>
                {weakH.text}
              </p>
            ) : (
              <p className="weak-sub">{t(`rc_${weakH.reasonCode}` as keyof typeof v2Strings.en)}</p>
            )}
          </div>
        )}
        <ol className="line">
          {lh && (
            <li className="ln ln-home">
              <span className="ln-dot" aria-hidden="true" />
              <div>
                <p className="ln-title">{t("leaveHome")}</p>
                <p className="ln-time time">
                  {otherDay(lh.range.likely, now) && <>{dayText(lh.range.likely, lang)}: </>}
                  {span(lh.range)} <Tag label={lh.range.label} />
                </p>
                <p className="ln-sub">{t("ground", { min: lh.homeToFirstMinutes })}</p>
              </div>
            </li>
          )}
          {legs.map((l) => {
            const est = a.legs.find((x) => x.legId === l.id);
            const hs = a.handovers.filter((h) => h.toLegId === l.id);
            return (
              <Fragment key={l.id}>
                {hs.map((h) => (
                  <HandoverRow key={`${h.fromLegId}-${h.toLegId}`} h={h} legs={legs} weak={h === weakH} t={t} lang={lang} sample={sample} apiLang={a.journey.lang} />
                ))}
                {/* A fixed time reached through a handover is already named by it ("Reach X by T"). */}
                {!(l.kind === "appointment" && hs.length > 0) && <StepRow l={l} est={est} t={t} lang={lang} legs={legs} apiLang={a.journey.lang} a={a} />}
              </Fragment>
            );
          })}
        </ol>
        {a.waitAvoided && a.waitAvoided.minutes > 0 && (
          <p className="avoided">
            {t("waitAvoided", { dur: minutesText(a.waitAvoided.minutes, lang) })} <Tag label={a.waitAvoided.label} />
          </p>
        )}
        {a.routeFog.length > 0 && (
          <a className="textbtn route-link" href="#route" onClick={onRoute}>
            {t("fogRoute")}
          </a>
        )}
        <p className="checked">
          {t("checked", { time: clockText(a.generatedAt, lang) })}{" "}
          <button type="button" className="textbtn" onClick={onEdit}>
            {t("editTrip")}
          </button>
        </p>
      </section>

      <RouteFog a={a} />
      <section className="route">
        <Credits sources={[...a.sources, ...a.routeFog.flatMap((s) => s.sources)]} />
      </section>
      </div>

    </main>
  );
}

/** "Reach Exam centre, Lucknow by 10:00 am" into a fixed time; "Change at Lucknow" between trains and flights. */
export function handoverTitle(h: Handover, legs: JourneyLeg[], t: T, lang: Lang): string {
  const k = handoverKind(h, legs);
  if (k.kind === "reach") return t("reachBy", { place: placeLabel(k.place, legs, lang), time: clockText(k.by, lang) });
  const from = legs.find((l) => l.id === h.fromLegId);
  const to = legs.find((l) => l.id === h.toLegId);
  // Flight to flight at the same airport: "Change at Bengaluru airport".
  if (from?.kind === "flight" && to?.kind === "flight" && from.to === to.from) return t("handoverAirport", { place: placeName(to, "from", lang) });
  return t("handover", { place: handoverPlace(h, legs, lang) });
}

export function TimetableLine({ est, t, lang }: { est: LegEstimate | undefined; t: T; lang?: Lang }) {
  const cause = timetableCause(est);
  if (!cause) return null;
  // The allowance sentence from the API also says when it opens again, so it is shown as sent (in the asked language).
  const limitText = cause === "limit" ? est?.inputs.find((i) => i.reasonCode === "train-data-limit")?.text : undefined;
  if (limitText) return <p className="leg-timetable" lang={lang}>{limitText}</p>;
  return <p className="leg-timetable">{t(cause === "notStarted" ? "ttNotStarted" : cause === "limit" ? "ttLimit" : cause === "readFailed" ? "ttReadFailed" : "ttNoLive")}</p>;
}

function handoverPlace(h: Handover, legs: JourneyLeg[], lang: Lang): string {
  const from = legs.find((l) => l.id === h.fromLegId);
  const to = legs.find((l) => l.id === h.toLegId);
  if (to && (to.kind === "train" || to.kind === "flight")) return placeName(to, "from", lang);
  if (to?.kind === "appointment") return placeLabel(to.place, legs, lang);
  return from && (from.kind === "train" || from.kind === "flight") ? placeName(from, "to", lang) : "";
}

export function Speak({ url, lang }: { url: string | null; lang: Lang }) {
  const t = usePageT(v2Strings);
  const ref = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  if (!url)
    return (
      <p className="speak speak-off">
        <SpeakerIcon />
        <span>{t("hearOff")}</span>
      </p>
    );
  return (
    <>
      <button
        type="button"
        className="speak"
        aria-pressed={playing}
        onClick={() => {
          const el = ref.current;
          if (!el) return;
          setFailed(false);
          if (el.paused) el.play().catch(() => setPlaying(false));
          else el.pause();
        }}
      >
        {playing ? <PauseIcon /> : <PlayIcon />}
        <span>{t("hear")}</span>
      </button>
      <audio ref={ref} src={url} preload="none" lang={lang} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)} onError={() => {
        setPlaying(false);
        setFailed(true);
      }} />
      {failed && (
        <p className="speak-fail" role="alert">
          {t("hearFailed")}
        </p>
      )}
    </>
  );
}

function MoveBlock({ m, t, lang, big, noLive, flightFrom }: { m: Move; t: T; lang: Lang; big?: boolean; noLive?: boolean; flightFrom?: string }) {
  const alt = m.alternative;
  return (
    <div className={`mv${big ? " mv-big" : ""}`}>
      <p className="mv-title">
        {m.kind === "fix-handover" && <AlertIcon />}
        {moveTitle(m, t, lang)}
      </p>
      <p className="mv-reason">
        {/* "On time so far" needs a live position; without one the answer rests on the timetable, and says so. */}
        {noLive && m.reasonCode === "on-time-so-far"
          ? flightFrom !== undefined
            ? t("rcNoLiveFlight", { place: flightFrom })
            : t("rcNoLiveYet")
          : t(`rc_${m.reasonCode}` as keyof typeof v2Strings.en)}
        {alt?.spareMinutes != null && (
          <>
            {" "}
            <span className="time">{t("altSpare", { min: alt.spareMinutes })}</span> <Tag label={alt.label} />
          </>
        )}
      </p>
      {m.ruleId && (
        <a className="mv-rule" href="/rights/">
          {t("rule")}
        </a>
      )}
    </div>
  );
}

export function moveTitle(m: Move, t: T, lang: Lang): string {
  const k = `mk_${m.kind}` as keyof typeof v2Strings.en;
  if (m.kind === "wait-at-home") return t(k, { time: m.until ? clockText(m.until, lang) : "" });
  if (m.kind === "leave-by") return t(k, { time: m.deadline ? clockText(m.deadline, lang) : "" });
  if (m.kind === "take-alternative-train") return t(k, { number: m.alternative?.number ?? "", time: m.alternative?.depart ? clockText(m.alternative.depart.likely, lang) : "" });
  if (m.kind === "cancel-and-refund") return t(k, { time: m.deadline ? clockText(m.deadline, lang) : "" });
  return t(k);
}

function VerdictWord({ v, t }: { v: Handover["verdict"]; t: T }) {
  if (v === "unknown") return null;
  return (
    <span className={`vw vw-${v}`}>
      <span className="vw-shape" aria-hidden="true" />
      {v === "safe" ? t("vSafe") : v === "tight" ? t("vTight") : t("vMiss")}
    </span>
  );
}

function HandoverRow({ h, legs, weak, t, lang, sample, apiLang }: { h: Handover; legs: JourneyLeg[]; weak: boolean; t: T; lang: Lang; sample: boolean; apiLang: Lang }) {
  const s = spareAfterAllowance(h);
  return (
    <li className={`ln ln-hand ln-${h.verdict}${weak ? " ln-weak" : ""}`}>
      <span className="ln-dot" aria-hidden="true" />
      <div>
        <p className="ln-title">
          {handoverTitle(h, legs, t, lang)} <VerdictWord v={h.verdict} t={t} />
        </p>
        {s && (
          <p className="ln-sub">
            {t("spare", { min: s.likely })}; {s.min < 0 ? t("spareWorstNeg", { min: -s.min }) : t("spareWorstPos", { min: s.min })} <Tag label={sample ? "sample" : "estimate"} />
          </p>
        )}
        {/* The weakest change already shows this sentence in its card above. */}
        {h.text && !weak && (
          <p className="ln-src" lang={apiLang}>
            {h.text}
          </p>
        )}
        <ChangeAbsorb h={h} apiLang={apiLang} />
      </div>
    </li>
  );
}

function StepRow({ l, est, t, lang, legs, apiLang, a }: { l: JourneyLeg; est?: LegEstimate; t: T; lang: Lang; legs: JourneyLeg[]; apiLang?: Lang; a?: JourneyAssessment }) {
  if (l.kind === "ground")
    return (
      <li className="ln ln-ground">
        <span className="ln-dot" aria-hidden="true" />
        <div>
          <p className="ln-title">{l.note ? t("reachStation", { place: place(l.note, lang) }) : t("ground", { min: l.minutes })}</p>
          {l.note && <p className="ln-sub">{t("ground", { min: l.minutes })}</p>}
          {est?.arrive && (
            <p className="ln-time time">
              {isPoint(est.arrive) ? t("arrAt", { time: clockText(est.arrive.likely, lang) }) : t("arrRange", rangeText(est.arrive, lang))} <Tag label={est.arrive.label} />
            </p>
          )}
        </div>
      </li>
    );
  if (l.kind === "appointment")
    return (
      <li className="ln ln-appt">
        <span className="ln-dot" aria-hidden="true" />
        <p className="ln-title">{t("stepAppointment", { place: placeLabel(l.place, legs, lang), time: clockText(l.by, lang) })}</p>
      </li>
    );
  return (
    <li className={`ln ln-${l.kind}`}>
      <span className="ln-dot" aria-hidden="true">
        {l.kind === "train" ? <TrainIcon /> : <PlaneIcon />}
      </span>
      <div>
        <p className="ln-title">
          {l.kind === "train" ? t("stepTrain", { number: l.number }) : t("stepFlight", { number: l.number })}{" "}
          <span className="ln-route">{t("fromTo", { from: placeName(l, "from", lang), to: placeName(l, "to", lang) })}</span>
        </p>
        {est && (est.state === "delayed" || est.state === "on-time") && (
          <p className="ln-sub">{est.state === "on-time" ? t("onTimeNow") : t("delayedNow")}</p>
        )}
        {/* The timetable lines speak of trains; a flight says where its times come from instead. */}
        {l.kind === "train" && <TimetableLine est={est} t={t} />}
        {est?.depart && (
          <p className="ln-time time">
            {isPoint(est.depart) ? t("depAt", { time: clockText(est.depart.likely, lang) }) : t("depRange", rangeText(est.depart, lang))}
            {likelyInside(est.depart) && <span className="ln-likely">, {t("rLikely", { time: clockText(est.depart.likely, lang) })}</span>} <Tag label={est.depart.label} />
          </p>
        )}
        {est?.arrive && (
          <p className="ln-time time">
            {isPoint(est.arrive) ? t("arrAt", { time: clockText(est.arrive.likely, lang) }) : t("arrRange", rangeText(est.arrive, lang))}
            {likelyInside(est.arrive) && <span className="ln-likely">, {t("rLikely", { time: clockText(est.arrive.likely, lang) })}</span>} <Tag label={est.arrive.label} />
          </p>
        )}
        {a && <LegRecord l={l} est={est} a={a} lang={lang} lead={l.kind === "flight" ? <FlightSource est={est} t={t} apiLang={apiLang} /> : undefined} />}
        {a && <LaterTrains a={a} legId={l.id} lang={lang} />}
      </div>
    </li>
  );
}

const ic = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;
const PlayIcon = () => (
  <svg {...ic}>
    <path d="M8 5.5v13l10-6.5z" fill="currentColor" />
  </svg>
);
const PauseIcon = () => (
  <svg {...ic}>
    <path d="M8 5v14M16 5v14" strokeWidth="3" />
  </svg>
);
const SpeakerIcon = () => (
  <svg {...ic}>
    <path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" />
    <path d="M15.5 9a4 4 0 0 1 0 6" />
  </svg>
);

/** A flight timed from the seasonal schedule says so, and why there is no live status (the API's sentence). */
export function FlightSource({ est, t, apiLang }: { est?: LegEstimate; t: T; apiLang?: Lang }) {
  if (!est) return null;
  const fromSchedule = est.inputs.some((i) => i.source?.id === "dgca-schedule");
  const noLive = est.inputs.find((i) => i.kind === "live-delay" && i.label !== "live" && i.reasonCode === "no-live-data");
  if (!fromSchedule && !noLive) return null;
  return (
    <>
      {fromSchedule && <p className="ln-src">{t("flightSched")}</p>}
      {noLive && (
        <p className="ln-src" lang={apiLang}>
          {noLive.text}
        </p>
      )}
    </>
  );
}

/** The other trips of a longer plan: done ones quietly, later ones with when watching can start. */
function LaterTrips({ a, now, t, lang, onWatchTrip }: { a: JourneyAssessment; now: number; t: T; lang: Lang; onWatchTrip?: (trip: TripSummary) => void }) {
  const others = (a.trips ?? []).filter((x) => x.state !== "now");
  if (others.length === 0) return null;
  const all = a.journey.legs;
  return (
    <section className="later" aria-labelledby="later-h">
      <h2 id="later-h" className="kicker">
        {t("laterTitle")}
      </h2>
      <ol className="later-list">
        {others.map((trip) => {
          const legs = all.filter((l) => trip.legIds.includes(l.id));
          const head = trip.start ? t("tripHead", { n: trip.index, day: dayText(trip.start, lang) }) : t("tripHead", { n: trip.index, day: "" }).replace(/,\s*$/, "");
          const open = !!trip.watchFrom && Date.parse(trip.watchFrom) <= now;
          return (
            <li key={trip.index} className={`later-trip later-${trip.state}`}>
              {/* One row per trip with its level; legs, risks and watching open on tap. */}
              <details className="later-fold">
              <summary className="later-h">
                <span className="later-head">{head}</span>
                {trip.state === "done" && <span className="later-badge">, {t("tripDone")}</span>}
                {trip.state === "later" && topLevel(risksOf(trip)) && <LevelWord level={topLevel(risksOf(trip))!} t={t} />}
              </summary>
              <ul className="later-legs">
                {legs.map((l) =>
                  l.kind === "train" || l.kind === "flight" ? (
                    <li key={l.id}>
                      <span className="later-icon" aria-hidden="true">
                        {l.kind === "train" ? <TrainIcon /> : <PlaneIcon />}
                      </span>
                      <span className="later-num">{l.number}</span> <span className="later-route">{t("fromTo", { from: boardName(placeName(l, "from", lang)), to: boardName(placeName(l, "to", lang)) })}</span>
                      {l.scheduledDep && <span className="later-time time">{clockText(l.scheduledDep, lang)}</span>}
                    </li>
                  ) : null,
                )}
              </ul>
              {trip.state === "later" && (
                <>
                  {riskSummaryOf(trip) ? (
                    <p className="later-sub" lang={a.journey.lang}>
                      {riskSummaryOf(trip)}
                    </p>
                  ) : (
                    risksOf(trip).length > 0 && <RiskList risks={risksOf(trip)} apiLang={a.journey.lang} max={topLevel(risksOf(trip)) === "low" ? 1 : 2} compact />
                  )}
                  <p className="later-sub">{t("tripLater")}</p>
                  {open && onWatchTrip ? (
                    <button type="button" className="textbtn later-watch" onClick={() => onWatchTrip(trip)}>
                      <WatchIcon />
                      {t("tripWatch")}
                    </button>
                  ) : trip.watchFrom ? (
                    <p className="later-opens">{t("tripWatchOpens", { day: dayText(trip.watchFrom, lang) })}</p>
                  ) : null}
                </>
              )}
              </details>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
const AlertIcon = () => (
  <svg {...ic} className="mv-icon">
    <path d="M12 3 2.5 20h19z" />
    <path d="M12 10v4.5M12 17.2v.3" />
  </svg>
);

/** A likely time worth saying beside its range: strictly between the two ends. */
function likelyInside(r: TimeRange): boolean {
  const l = Date.parse(r.likely);
  return l > Date.parse(r.earliest) && l < Date.parse(r.latest);
}
