import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { AirportFog, ExampleTrip, Health, Lang, Leg, Origin } from "./api/types";
import { ApiError, api, resetOrigins } from "./api/client";
import { I18nContext, makeT } from "./i18n/i18n";
import { LampMark, MoonIcon, SunIcon } from "./components/Icons";
import { useNow } from "./lib/hooks";
import { decodeTrip, loadSavedTrip, saveTrip, shareUrl, tripFromHash, type SavedTrip } from "./lib/trip";
import { Landing } from "./screens/Landing";
import { TripScreen, type Shown } from "./screens/Trip";
import type { View } from "./ClientApp";
import { Nav } from "./components/Nav";
import type { PageProps } from "./views/types";
import { PlanPage } from "./views/PlanPage";
import { FogNowPage } from "./views/FogNowPage";
import { RightsPage } from "./views/RightsPage";
import { HowPage } from "./views/HowPage";
import { V2Home } from "./v2/V2Home";
import { Receiver } from "./v2/Receiver";
import { StationTonight } from "./v2/Station";
import { RecordPage } from "./v2/Record";

type AssessState = { s: "idle" } | { s: "loading"; prev?: Shown & { key: string } } | ({ s: "ok"; key: string } & Shown) | { s: "error"; busy: boolean };
/** Identity of a trip's legs, so a refresh can keep showing the last result but a new trip cannot. */
const tripKey = (tr: SavedTrip) => tr.legs.map((l) => `${l.id}@${l.scheduledDep}`).join("|");

/** Watching is offered only when the API says it can send email. */
export function watchEnabled(h: Health | null): boolean {
  if (!h) return false;
  const x = h as Health & { features?: { watch?: boolean } };
  return x.features?.watch === true;
}

function initialLang(): Lang {
  try {
    return localStorage.getItem("foglink.lang") === "hi" ? "hi" : "en";
  } catch {
    return "en";
  }
}

export function App({ sharedCode, view = "home" }: { sharedCode?: string; view?: View }) {
  // ---------- language and theme ----------
  const [lang, setLangState] = useState<Lang>(initialLang);
  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try {
      localStorage.setItem("foglink.lang", l);
    } catch {
      /* ignore */
    }
  }, []);
  const i18n = useMemo(() => ({ lang, t: makeT(lang), setLang }), [lang, setLang]);
  const { t } = i18n;
  useEffect(() => {
    document.documentElement.lang = lang;
    document.title = t("appName");
  }, [lang, t]);

  const [theme, setTheme] = useState<"light" | "dark">(() => (document.documentElement.dataset.theme === "light" ? "light" : "dark"));
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? "#0A0E26" : "#E8ECEF");
  }, [theme]);
  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    try {
      localStorage.setItem("foglink.theme", next);
    } catch {
      /* ignore */
    }
  };

  // ---------- trip ----------
  const hashTrip = useMemo(() => (sharedCode && view !== "receiver" ? decodeTrip(sharedCode) : null) ?? tripFromHash(window.location.hash), [sharedCode, view]);
  const [readOnly, setReadOnly] = useState(!!hashTrip);
  const [trip, setTrip] = useState<SavedTrip | null>(() => hashTrip ?? loadSavedTrip());
  const [assess, setAssess] = useState<AssessState>({ s: "idle" });
  const now = useNow(1000);
  const reqId = useRef(0);
  const langRef = useRef(lang);
  langRef.current = lang;

  const runAssess = useCallback(async (tr: SavedTrip) => {
    const id = ++reqId.current;
    const key = tripKey(tr);
    setAssess((cur) => {
      const last = cur.s === "ok" ? cur : cur.s === "loading" ? cur.prev : undefined;
      return { s: "loading", prev: last && last.key === key ? { a: last.a, origin: last.origin, key, lang: last.lang } : undefined };
    });
    try {
      const r = await api.assess({ legs: tr.legs, transferMinutes: tr.transferMinutes }, langRef.current);
      if (id === reqId.current) setAssess({ s: "ok", a: r.data, origin: r.origin, key, lang: langRef.current });
    } catch (e) {
      if (id === reqId.current) setAssess({ s: "error", busy: e instanceof ApiError && e.status === 429 });
    }
  }, []);

  // Re-assess when the trip or the language changes: the API writes its sentences in the requested language.
  // Re-assess when the trip changes. Not on a language flip: the on-screen answer is composed here in either
  // language, and the API's own sentences (in the Why sheet) say which language they are in.
  useEffect(() => {
    if (trip) runAssess(trip);
    else setAssess({ s: "idle" });
    if (!readOnly) saveTrip(trip);
  }, [trip, readOnly, runAssess]);

  // Health: every 20 s; re-check the trip every five minutes and as soon as the service comes back.
  const [epoch, setEpoch] = useState(0);
  const [health, setHealth] = useState<Health | null>(null);
  const [healthChecked, setHealthChecked] = useState(false);
  const [watchOff, setWatchOff] = useState(false);
  const tripRef = useRef(trip);
  tripRef.current = trip;
  useEffect(() => {
    let wasDown = false;
    const tick = async () => {
      const h = await api.health();
      setHealth(h);
      setHealthChecked(true);
      if (h && wasDown) {
        resetOrigins();
        setEpoch((e) => e + 1);
        if (tripRef.current) runAssess(tripRef.current);
      }
      wasDown = !h;
    };
    tick();
    const hid = setInterval(tick, 20_000);
    const rid = setInterval(() => tripRef.current && runAssess(tripRef.current), 5 * 60_000);
    return () => {
      clearInterval(hid);
      clearInterval(rid);
    };
  }, [runAssess]);

  // ---------- landing data ----------
  const [examples, setExamples] = useState<{ list: ExampleTrip[]; origin: Origin } | null>(null);
  useEffect(() => {
    if (trip || view !== "home") return;
    let live = true;
    api
      .examples("en") // titles are composed here; nothing language-specific is used
      .then((r) => live && setExamples({ list: r.data, origin: r.origin }))
      .catch(() => live && setExamples({ list: [], origin: "sample" }));
    return () => {
      live = false;
    };
  }, [trip, epoch, view]);

  const [delhi, setDelhi] = useState<{ fog: AirportFog[]; origin: Origin } | null | "error">(null);
  useEffect(() => {
    if (trip || view !== "home") return;
    let live = true;
    api
      .fog(["DEL"])
      .then((r) => live && setDelhi({ fog: r.data, origin: r.origin }))
      .catch(() => live && setDelhi("error"));
    return () => {
      live = false;
    };
  }, [trip, epoch, view]);

  // ---------- navigation ----------
  // Focus the answer (or the "checking" line that stands in for it while the trip loads).
  const focusAnswer = () => setTimeout(() => (document.getElementById("answer-title") ?? document.getElementById("main"))?.focus({ preventScroll: true }), 60);
  const startTrip = (tr: SavedTrip) => {
    setReadOnly(false);
    history.replaceState(null, "", "/");
    setTrip(tr);
    window.scrollTo({ top: 0 });
    focusAnswer();
  };
  const newTrip = () => {
    setTrip(null);
    setReadOnly(false);
    history.replaceState(null, "", "/");
    window.scrollTo({ top: 0 });
  };
  const swap = (replacesLegId: string, leg: Leg) => {
    if (!trip || readOnly) return;
    const legs = trip.legs.map((l) => (l.id === replacesLegId ? leg : l));
    setTrip({ ...trip, legs, illustrative: trip.illustrative?.filter((x) => legs.some((l) => l.id === x)) });
    window.scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    focusAnswer();
  };

  // From Pick a flight: put the flight into the trip, replacing a flight on the same route, then open the trip.
  const useFlight = (leg: Leg) => {
    const base = readOnly ? null : trip;
    const legs = [...(base?.legs ?? []).filter((l) => !(l.mode === "flight" && l.from === leg.from && l.to === leg.to)), leg].sort(
      (a, b) => Date.parse(a.scheduledDep) - Date.parse(b.scheduledDep),
    );
    const next: SavedTrip = { legs, transferMinutes: base?.transferMinutes, illustrative: base?.illustrative?.filter((id) => legs.some((l) => l.id === id)) };
    saveTrip(next);
    window.location.assign("/");
  };

  const [shareMsg, setShareMsg] = useState<string | null>(null);
  const share = async () => {
    if (!trip) return;
    const url = shareUrl(trip);
    // Open the link once in the background, so the link preview is written while the forecast cache is warm.
    fetch(url, { credentials: "omit" }).catch(() => {});
    try {
      if (navigator.share && matchMedia("(pointer: coarse)").matches) await navigator.share({ title: t("appName"), url });
      else {
        await navigator.clipboard.writeText(url);
        setShareMsg(t("copied"));
      }
    } catch {
      setShareMsg(`${t("copyFailed")} ${url}`);
    }
    setTimeout(() => setShareMsg(null), 5000);
  };

  const shown: Shown | undefined = assess.s === "ok" ? assess : assess.s === "loading" ? assess.prev : undefined;

  return (
    <I18nContext.Provider value={i18n}>
      <a className="skip" href={trip ? "#answer-title" : "#main"}>
        {t("skip")}
      </a>
      <div className="app">
        <header className="topbar">
          <a
            className="wordmark"
            href="/"
            onClick={(e) => {
              if (view !== "home") return; // a real link to the start from other pages
              e.preventDefault();
              if (trip) newTrip();
            }}
            aria-label={trip && view === "home" ? t("home") : undefined}
          >
            <LampMark />
            <span>{t("appName")}</span>
          </a>
          <Nav view={view} hasTrip={!!trip && !readOnly} onNewTrip={newTrip} />
          {trip && !readOnly && view === "home" && (
            <button type="button" className="quiet wide-only" onClick={newTrip}>
              {t("newTrip")}
            </button>
          )}
          {trip && readOnly && view === "home" && (
            <button
              type="button"
              className="quiet"
              onClick={() => {
                setReadOnly(false);
                history.replaceState(null, "", "/");
                saveTrip(trip);
              }}
            >
              {t("makeMine")}
            </button>
          )}
          <button type="button" className="quiet" lang={lang === "en" ? "hi" : "en"} aria-label={t("langToggleLabel")} onClick={() => setLang(lang === "en" ? "hi" : "en")}>
            {t("langToggle")}
          </button>
          <button type="button" className="quiet" onClick={toggleTheme} aria-label={theme === "dark" ? t("themeToDay") : t("themeToNight")}>
            {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          </button>
        </header>
        {healthChecked && !health && (
          <p className="service-note" role="status">
            {t("serviceNote")}
          </p>
        )}

        {view === "receiver" && sharedCode ? (
          <Receiver code={sharedCode} now={now} />
        ) : view === "station" ? (
          <StationTonight now={now} />
        ) : view === "record" ? (
          <RecordPage />
        ) : view !== "home" && view !== "receiver" ? (
          <PageView
            view={view}
            props={{
              now,
              trip: readOnly ? null : trip,
              assessment: shown && !readOnly ? { a: shown.a, origin: shown.origin } : undefined,
              onUseFlight: useFlight,
            }}
          />
        ) : V2 ? (
          <V2Home now={now} />
        ) : trip ? (
          <>
            {readOnly && <p className="sr-only">{t("sharedTrip")}</p>}
            <TripScreen
              trip={trip}
              shown={shown}
              loading={assess.s === "loading"}
              failed={assess.s === "error" ? (assess.busy ? "busy" : "down") : null}
              now={now}
              readOnly={readOnly}
              watchAvailable={watchEnabled(health) && !watchOff}
              onRetry={() => runAssess(trip)}
              onSwap={swap}
              onShare={share}
              onWatchUnavailable={() => setWatchOff(true)}
              shareMsg={shareMsg}
            />
          </>
        ) : (
          <Landing delhi={delhi} examples={examples} onTrip={startTrip} now={now} />
        )}
      </div>
    </I18nContext.Provider>
  );
}

/** The whole-trip screens own the home route. */
const V2 = true;

function PageView({ view, props }: { view: Exclude<View, "home" | "station" | "record" | "receiver">; props: PageProps }) {
  if (view === "plan") return <PlanPage {...props} />;
  if (view === "fog") return <FogNowPage {...props} />;
  if (view === "rights") return <RightsPage {...props} />;
  return <HowPage {...props} />;
}
