// The home route: Start until there is a trip, then the Answer. The trip stays on this device only.
import { useCallback, useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n/i18n";
import { pageT, usePageT } from "../i18n/page";
import { clockText, dayText } from "./ui";
import { v2Strings } from "../i18n/pages/v2";
import { Start, type StartInput } from "./Start";
import { AnswerV3 as AnswerScreen } from "../v3/AnswerV3";
import { CannotAssess, withStation } from "./CannotAssess";
import { makeReader, v2api } from "./api";
import { sampleAnswer, sampleParse, samplePartial } from "./sample";
import type { Journey, JourneyAssessment, JourneyLeg, TripSummary } from "./types";
import type { AirportFog } from "../api/types";
import { api } from "../api/client";
import { STRIP_AIRPORTS } from "./Tonight";
import { appointmentTime, watchOpensAt } from "./journey";
import recordedEn from "./recorded/assess_en.json";
import recordedHi from "./recorded/assess_hi.json";
import { ShareSheet, WatchSheet } from "./Keep";

const KEY = "foglink.v2.trip";
/** The saved trip's leave time, for "Your last trip" on Start and the chip beside "Your trip" in the menu. */
export const LEAVE_KEY = "foglink.v3.leave";

function rememberLeave(a: JourneyAssessment) {
  const lh = a.leaveHome;
  const move = a.recommendedMove;
  const at = move.kind === "wait-at-home" && move.until ? move.until : lh ? lh.range.latest : null;
  const risks = a.risks ?? [];
  const level = (a as JourneyAssessment & { verdict?: { level?: string } }).verdict?.level ?? (risks.some((r) => r.level === "high") ? "high" : risks.some((r) => r.level === "medium") ? "medium" : "low");
  const day = a.trips?.find((x) => x.state === "now")?.start ?? at;
  try {
    if (at) localStorage.setItem(LEAVE_KEY, JSON.stringify({ at, level, day }));
    else localStorage.removeItem(LEAVE_KEY);
    window.dispatchEvent(new Event("foglink-leave"));
  } catch {
    /* ignore */
  }
}

/** "Leave by 6:55 am, Sat 9 Jan" from the saved leave time, or null. */
export function lastLine(lang: "en" | "hi"): string | null {
  try {
    const v = JSON.parse(localStorage.getItem(LEAVE_KEY) ?? "null") as { at?: string } | null;
    if (!v?.at) return null;
    const time = clockText(v.at, lang);
    return `${pageT(v2Strings, lang)("leaveChip", { time })}, ${dayText(v.at, lang)}`;
  } catch {
    return null;
  }
}

type Saved = StartInput & { at: number };

function load(): Saved | null {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) ?? "null") as Saved | null;
    return s && Array.isArray(s.legs) ? s : null;
  } catch {
    return null;
  }
}

/** The journey the API assesses: the legs as given, then the fixed "be there by" point, if any. */
export function toJourney(s: StartInput, lang: "en" | "hi"): Journey {
  const legs: JourneyLeg[] = [...s.legs];
  if (s.mustBe) legs.push({ kind: "appointment", id: "must-be", place: s.mustBe.place, by: appointmentTime(s.legs, s.mustBe.by) });
  return { legs, homeToFirstMinutes: s.homeMinutes, lang };
}

type State = { s: "idle" } | { s: "loading" } | { s: "ok"; a: JourneyAssessment } | { s: "error" };

export function V2Home({ now }: { now: number }) {
  const { lang } = useI18n();
  const t = usePageT(v2Strings);
  const reader = useMemo(() => makeReader(lang), [lang]);
  // ?sample shows the sample answer; ?sample=read shows the "here is what I got" state of a half-read voice note.
  const sampleMode = new URLSearchParams(location.search).get("sample");
  // ?recorded shows a real answer worked out from recorded train data (Lucknow Mail 12230, 19 Dec 00:15 IST).
  const recordedMode = new URLSearchParams(location.search).has("recorded");
  const [trip, setTrip] = useState<Saved | null>(() =>
    sampleMode !== null && sampleMode !== "read" ? { legs: sampleParse(Date.now()).legs, homeMinutes: 35, mustBe: null, sample: true, at: Date.now() } : load(),
  );
  const [editing, setEditing] = useState(false);
  /** The plan before "Check this instead", to go back to. */
  const [prevTrip, setPrevTrip] = useState<Saved | null>(null);
  const [answer, setAnswer] = useState<State>({ s: "idle" });
  const [sheet, setSheet] = useState<"watch" | "share" | null>(null);
  /** The trip of a longer plan the watch sheet is for; null is the trip being answered. */
  const [watchTrip, setWatchTrip] = useState<TripSummary | null>(null);
  const [cities, setCities] = useState<AirportFog[] | null>(null);
  const showStart = !trip || editing;
  // One journey object per trip, so sheets that depend on it do not refire on every clock tick.
  const journey = useMemo(() => (trip ? toJourney(trip, lang) : null), [trip, lang]);
  useEffect(() => {
    if (!showStart || cities) return;
    let live = true;
    api
      .fog(STRIP_AIRPORTS)
      .then((r) => live && setCities(r.data))
      .catch(() => live && setCities([]));
    return () => {
      live = false;
    };
  }, [showStart, cities]);

  useEffect(() => {
    if (!trip || trip.sample) return;
    try {
      localStorage.setItem(KEY, JSON.stringify(trip));
    } catch {
      /* ignore */
    }
  }, [trip]);

  // Asked again on a language flip: the API writes the route and caveat sentences in the asked language. The answer
  // in the other language is reused from the short-lived cache when flipping back. The old answer stays on screen
  // while the new one loads.
  const assess = useCallback(
    async (tr: Saved) => {
      if (tr.sample) return setAnswer({ s: "ok", a: sampleAnswer(tr.at, tr.homeMinutes) });
      setAnswer((cur) => (cur.s === "ok" ? cur : { s: "loading" }));
      try {
        const got = await v2api.assess(toJourney(tr, lang));
        setAnswer({ s: "ok", a: got });
        rememberLeave(got);
      } catch {
        setAnswer({ s: "error" });
      }
    },
    [lang],
  );

  // A plan of several trips: watching and sharing cover one trip, sent as only its legs. Memoised: the sheets
  // reset when their journey object changes.
  const assessed = answer.s === "ok" ? answer.a : null;
  const { watchJourney, shareJourney, opensAt } = useMemo(() => {
    const trips = assessed?.trips;
    const tripJourney = (tr: TripSummary | undefined): Journey | null =>
      tr && journey && assessed ? { ...journey, legs: assessed.journey.legs.filter((l) => tr.legIds.includes(l.id)) } : journey;
    const nowTrip = trips?.find((x) => x.state === "now");
    const watchFor = watchTrip ?? nowTrip;
    return {
      watchJourney: tripJourney(watchFor),
      shareJourney: tripJourney(nowTrip),
      opensAt: watchFor ? (watchFor.watchFrom ?? watchOpensAt(watchFor.start)) : null,
    };
  }, [assessed, journey, watchTrip]);

  useEffect(() => {
    if (trip) assess(trip);
    else setAnswer({ s: "idle" });
  }, [trip, assess]);

  useEffect(() => {
    window.scrollTo({ top: 0 });
    setTimeout(() => document.getElementById(trip && !editing ? "answer-title" : "main")?.focus({ preventScroll: true }), 60);
  }, [trip, editing]);

  if (recordedMode && !editing)
    return (
      <>
      <AnswerScreen
        a={(lang === "hi" ? recordedHi : recordedEn) as unknown as JourneyAssessment}
        recorded
        audioUrl={null}
        onEdit={() => {
          history.replaceState(null, "", "/");
          location.reload();
        }}
        onWatch={() => setSheet("watch")}
        onShare={() => setSheet("share")}
      />
      <WatchSheet open={sheet === "watch"} onClose={() => setSheet(null)} journey={null} sample />
      <ShareSheet open={sheet === "share"} onClose={() => setSheet(null)} journey={null} fixedCode="recorded" arrivalPlace="LKO" />
      </>
    );
  if (!trip || editing)
    return (
      <Start
        reader={reader}
        initial={
          sampleMode === "read" && !trip
            ? { r: samplePartial(now), sample: true }
            : trip && editing
            ? { r: { legs: trip.legs, fields: [], missing: [], discarded: [], notes: [], input: "text", sources: [] }, sample: trip.sample, homeMinutes: trip.homeMinutes, mustBe: trip.mustBe }
            : undefined
        }
        onSample={() => sampleParse(now)}
        cities={cities}
        last={trip && editing ? lastLine(lang) : null}
        onOpenLast={() => setEditing(false)}
        onGo={(input) => {
          setEditing(false);
          setTrip({ ...input, at: Date.now() });
        }}
      />
    );
  if (answer.s === "ok" && answer.a.recommendedMove.kind === "cannot-assess")
    return (
      <CannotAssess
        a={answer.a}
        onEdit={() => setEditing(true)}
        onRetry={() => assess(trip)}
        onUseStation={(legId, s) => setTrip({ ...trip, legs: withStation(trip.legs, legId, s), at: Date.now() })}
      />
    );
  if (answer.s === "ok") {
    return (
      <>
        <AnswerScreen
          a={answer.a}
          audioUrl={v2api.speakUrl(answer.a.spoken.audioKey, lang)}
          onEdit={() => {
            if (trip.sample) {
              setTrip(null);
              history.replaceState(null, "", "/");
            } else setEditing(true);
          }}
          onWatch={() => {
            setWatchTrip(null);
            setSheet("watch");
          }}
          prevLegs={prevTrip?.legs}
          onUseJourney={(j) => {
            setPrevTrip(trip);
            setTrip({ ...trip, legs: j.legs.filter((l) => l.id !== "must-be"), at: Date.now() });
          }}
          onBackToPlan={
            prevTrip
              ? () => {
                  setTrip(prevTrip);
                  setPrevTrip(null);
                }
              : undefined
          }
          onWatchTrip={(tr) => {
            setWatchTrip(tr);
            setSheet("watch");
          }}
          onShare={() => setSheet("share")}
        />
        <WatchSheet open={sheet === "watch"} onClose={() => setSheet(null)} journey={watchJourney} sample={trip.sample} opensAt={opensAt} />
        <ShareSheet
          open={sheet === "share"}
          onClose={() => setSheet(null)}
          journey={shareJourney}
          fixedCode={trip.sample ? "sample" : undefined}
          arrivalPlace={answer.a.receiver?.place ?? ""}
          arrivalPlaceName={answer.a.receiver?.placeName}
        />
      </>
    );
  }
  return (
    <main id="main" className="v2-answer v2-wait" tabIndex={-1}>
      {answer.s === "error" ? (
        <div className="v2-state" role="alert">
          <h1>{t("answerFailed")}</h1>
          <p>{t("answerFailedSub")}</p>
          <div className="v2-state-acts">
            <button type="button" className="board" onClick={() => assess(trip)}>
              <span className="label">{t("retry")}</span>
            </button>
            <button type="button" className="textbtn" onClick={() => setEditing(true)}>
              {t("editTrip")}
            </button>
          </div>
        </div>
      ) : (
        <div className="v3-skel" role="status">
          <p className="v3-skel-words">{t("working")}</p>
          <span className="sk sk-time" aria-hidden="true" />
          <span className="sk sk-line" aria-hidden="true" />
          <ol className="board-list" aria-hidden="true">
            {[0, 1, 2].map((i) => (
              <li key={i} className="br-li">
                <span className="sk sk-row" />
              </li>
            ))}
          </ol>
        </div>
      )}
    </main>
  );
}
