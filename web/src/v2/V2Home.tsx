// The home route: Start until there is a trip, then the Answer. The trip stays on this device only.
import { useCallback, useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { Start, type StartInput } from "./Start";
import { AnswerScreen } from "./Answer";
import { makeReader, v2api } from "./api";
import { sampleAnswer, sampleParse, samplePartial } from "./sample";
import type { Journey, JourneyAssessment, JourneyLeg } from "./types";
import type { AirportFog } from "../api/types";
import { api } from "../api/client";
import { STRIP_AIRPORTS } from "./Tonight";
import { ShareSheet, WatchSheet } from "./Keep";

const KEY = "foglink.v2.trip";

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
  if (s.mustBe) {
    const last = [...s.legs].reverse().find((l) => l.kind === "train" || l.kind === "flight");
    const date = last && "date" in last ? last.date : new Date(Date.now() + 5.5 * 3600_000).toISOString().slice(0, 10);
    legs.push({ kind: "appointment", id: "must-be", place: s.mustBe.place, by: `${date}T${s.mustBe.by}:00+05:30` });
  }
  return { legs, homeToFirstMinutes: s.homeMinutes, lang };
}

type State = { s: "idle" } | { s: "loading" } | { s: "ok"; a: JourneyAssessment } | { s: "error" };

export function V2Home({ now }: { now: number }) {
  const { lang } = useI18n();
  const t = usePageT(v2Strings);
  const reader = useMemo(() => makeReader(lang), [lang]);
  // ?sample shows the sample answer; ?sample=read shows the "here is what I got" state of a half-read voice note.
  const sampleMode = new URLSearchParams(location.search).get("sample");
  const [trip, setTrip] = useState<Saved | null>(() =>
    sampleMode !== null && sampleMode !== "read" ? { legs: sampleParse(Date.now()).legs, homeMinutes: 35, mustBe: null, sample: true, at: Date.now() } : load(),
  );
  const [editing, setEditing] = useState(false);
  const [answer, setAnswer] = useState<State>({ s: "idle" });
  const [sheet, setSheet] = useState<"watch" | "share" | null>(null);
  const [cities, setCities] = useState<AirportFog[] | null>(null);
  const showStart = !trip || editing;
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

  const assess = useCallback(
    async (tr: Saved) => {
      if (tr.sample) return setAnswer({ s: "ok", a: sampleAnswer(tr.at, tr.homeMinutes) });
      setAnswer({ s: "loading" });
      try {
        setAnswer({ s: "ok", a: await v2api.assess(toJourney(tr, lang)) });
      } catch {
        setAnswer({ s: "error" });
      }
    },
    // The language a trip was first asked in is enough: the screen words the answer from its codes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  useEffect(() => {
    if (trip) assess(trip);
    else setAnswer({ s: "idle" });
  }, [trip, assess]);

  useEffect(() => {
    window.scrollTo({ top: 0 });
    setTimeout(() => document.getElementById(trip && !editing ? "answer-title" : "main")?.focus({ preventScroll: true }), 60);
  }, [trip, editing]);

  if (!trip || editing)
    return (
      <Start
        reader={reader}
        initial={
          sampleMode === "read" && !trip
            ? { r: samplePartial(now), sample: true }
            : trip && editing
            ? { r: { legs: trip.legs.filter((l) => l.kind !== "appointment"), fields: [], missing: [], discarded: [], notes: [], input: "text", sources: [] }, sample: trip.sample, homeMinutes: trip.homeMinutes }
            : undefined
        }
        onSample={() => sampleParse(now)}
        cities={cities}
        onGo={(input) => {
          setEditing(false);
          setTrip({ ...input, at: Date.now() });
        }}
      />
    );
  if (answer.s === "ok") {
    const journey = toJourney(trip, lang);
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
          onWatch={() => setSheet("watch")}
          onShare={() => setSheet("share")}
        />
        <WatchSheet open={sheet === "watch"} onClose={() => setSheet(null)} journey={journey} sample={trip.sample} />
        <ShareSheet
          open={sheet === "share"}
          onClose={() => setSheet(null)}
          journey={journey}
          sample={trip.sample}
          arrivalPlace={answer.a.receiver?.place ?? ""}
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
        <p className="v2-state" role="status">
          {t("working")}
        </p>
      )}
    </main>
  );
}
