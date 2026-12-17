import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { AirportFog, Connection, ExampleTrip, Health, Lang, Leg, Origin, SourceRef, TripAssessment, Verdict } from "./api/types";
import { WatchTrip, watchEnabled } from "./components/WatchTrip";
import { whatIf } from "./lib/whatif";
import { ApiError, api, endpointOrigins, onOriginsChange, resetOrigins } from "./api/client";
import { I18nContext, makeT, useI18n } from "./i18n/i18n";
import type { StringKey } from "./i18n/strings";
import { useNow } from "./lib/hooks";
import { HOUR_MS, formatIST, toMs, tripWindow } from "./lib/time";
import { decodeTrip, legSpan, loadSavedTrip, saveTrip, shareUrl, tripFromHash, withScheduledFlight, type SavedTrip } from "./lib/trip";
import { ArrowIcon, BookIcon, Mark, MoonIcon, PlaneIcon, ShareIcon, SunIcon, TrainIcon } from "./components/Icons";
import { SourcesSheet } from "./components/SourcesSheet";
import { Timeline, type Deadline } from "./components/Timeline";
import { TripEditor } from "./components/TripEditor";
import { ActionsList, ConnectionMath, Explain, LegsList, SaferOptions, VerdictCard, orderFog } from "./components/TripParts";
import { Missing, Skeleton, UiContext } from "./components/ui";
import { PlanStage, PulseStage, RightsStage } from "./stages/OtherStages";

type Tab = "trip" | "plan" | "pulse" | "rights";
type Shown = { a: TripAssessment; origin: Origin; key: string };
type AssessState = { s: "idle" } | { s: "loading"; prev?: Shown } | ({ s: "ok" } & Shown) | { s: "error"; busy?: boolean };
/** Identity of a trip's legs, so a refresh can keep showing the last result but a new trip cannot. */
const tripKey = (tr: SavedTrip) => tr.legs.map((l) => `${l.id}@${l.scheduledDep}`).join("|");

function initialLang(): Lang {
  try {
    return localStorage.getItem("foglink.lang") === "hi" ? "hi" : "en";
  } catch {
    return "en";
  }
}

export function App({ sharedCode }: { sharedCode?: string }) {
  // ---------- language and theme ----------
  const [lang, setLangState] = useState<Lang>(initialLang);
  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    document.documentElement.lang = l;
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
    document.title = lang === "hi" ? "फ़ॉग लिंक" : "Fog Link";
  }, [lang]);

  const [theme, setTheme] = useState<"light" | "dark">(() => (document.documentElement.dataset.theme === "dark" ? "dark" : "light"));
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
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

  // ---------- announcer for countdowns ----------
  const [announcement, setAnnouncement] = useState("");
  const announce = useCallback((m: string) => {
    setAnnouncement("");
    requestAnimationFrame(() => setAnnouncement(m));
  }, []);

  // ---------- sources sheet ----------
  const [sheet, setSheet] = useState<{ open: boolean; focus?: SourceRef }>({ open: false });
  const ui = useMemo(() => ({ openSources: (focus?: SourceRef) => setSheet({ open: true, focus }), announce }), [announce]);

  // ---------- data origin ----------
  const [origins, setOrigins] = useState<Record<string, Origin>>({});
  useEffect(() => {
    const off = onOriginsChange(() => setOrigins({ ...endpointOrigins }));
    return () => {
      off();
    };
  }, []);
  const originList = Object.entries(origins);
  const sampleParts = originList.filter(([, o]) => o === "sample").map(([k]) => k);
  const allSample = originList.length > 0 && sampleParts.length === originList.length;
  const anyFixture = originList.some(([, o]) => o === "fixture");

  // ---------- trip ----------
  // A shared trip arrives in the path (/t/<code>); older links carried it in the fragment (#trip=<code>).
  const hashTrip = useMemo(() => (sharedCode ? decodeTrip(sharedCode) : null) ?? tripFromHash(window.location.hash), [sharedCode]);
  const [readOnly, setReadOnly] = useState(!!hashTrip);
  const [trip, setTrip] = useState<SavedTrip | null>(() => hashTrip ?? loadSavedTrip());
  const [editing, setEditing] = useState(false);
  // A shared link opened in a tab that already has the app: pick up the new trip.
  useEffect(() => {
    const on = () => {
      const tr = tripFromHash(window.location.hash);
      if (tr) {
        setTrip(tr);
        setReadOnly(true);
        setEditing(false);
        setTab("trip");
      }
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const [tab, setTab] = useState<Tab>("trip");
  const [assess, setAssess] = useState<AssessState>({ s: "idle" });
  const now = useNow(1000);
  const reqId = useRef(0);

  const langRef = useRef(lang);
  langRef.current = lang;
  const runAssess = useCallback(async (tr: SavedTrip) => {
    const id = ++reqId.current;
    const key = tripKey(tr);
    setAssess((cur) => {
      const last = cur.s === "ok" ? { a: cur.a, origin: cur.origin, key: cur.key } : cur.s === "loading" ? cur.prev : undefined;
      return { s: "loading", prev: last && last.key === key ? last : undefined };
    });
    try {
      const r = await api.assess({ legs: tr.legs, transferMinutes: tr.transferMinutes }, langRef.current);
      if (id === reqId.current) setAssess({ s: "ok", a: r.data, origin: r.origin, key });
    } catch (e) {
      // 429: the service asks clients to wait a minute; say so rather than a generic failure.
      if (id === reqId.current) setAssess({ s: "error", busy: e instanceof ApiError && e.status === 429 });
    }
  }, []);

  // Re-assess when the trip or the language changes: the API writes its sentences in the requested language.
  useEffect(() => {
    if (trip) runAssess(trip);
    else setAssess({ s: "idle" });
    if (!readOnly) saveTrip(trip);
  }, [trip, readOnly, runAssess, lang]);

  // Re-check every five minutes, and as soon as the live service comes back after being down.
  const [epoch, setEpoch] = useState(0);
  const [health, setHealth] = useState<Health | null>(null);
  const [watchOff, setWatchOff] = useState(false);
  const tripRef = useRef(trip);
  tripRef.current = trip;
  useEffect(() => {
    let wasDown = false;
    const tick = async () => {
      const h = await api.health();
      setHealth(h);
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

  // Example trips: real scheduled flights from the API, with illustrative train legs flagged.
  const [examples, setExamples] = useState<{ list: ExampleTrip[]; origin: Origin } | null>(null);
  useEffect(() => {
    if (trip) return;
    let live = true;
    api
      .examples(lang)
      .then((r) => live && setExamples({ list: r.data, origin: r.origin }))
      .catch(() => live && setExamples({ list: [], origin: "sample" }));
    return () => {
      live = false;
    };
  }, [trip, lang, epoch]);

  // Delhi fog for the first screen.
  const [delhi, setDelhi] = useState<{ fog: AirportFog[]; origin: Origin } | null | "error">(null);
  const loadDelhi = useCallback(() => {
    setDelhi(null);
    api
      .fog(["DEL"])
      .then((r) => setDelhi({ fog: r.data, origin: r.origin }))
      .catch(() => setDelhi("error"));
  }, []);
  useEffect(() => {
    if (!trip) loadDelhi();
  }, [trip, loadDelhi, epoch]);

  // When a control removes itself or swaps the view, put focus at the start of the new view.
  const focusMain = () => requestAnimationFrame(() => document.getElementById("main")?.focus());

  const startExample = async (src: ExampleTrip, origin: Origin) => {
    setReadOnly(false);
    history.replaceState(null, "", "/");
    setEditing(false);
    setTab("trip");
    let ex: SavedTrip = { legs: src.legs, example: src.id, illustrative: src.illustrativeLegIds };
    if (origin === "api") {
      setTrip(ex);
      requestAnimationFrame(() => document.getElementById("main")?.focus());
      return;
    }
    // Use a real scheduled flight for the example's flight leg; train times stay marked as examples.
    const fl = ex.legs.find((l) => l.mode === "flight");
    if (fl) {
      try {
        const p = await api.plan(fl.from, fl.to, fl.scheduledDep.slice(0, 10), lang);
        if (p.origin === "api") ex = withScheduledFlight(ex, p.data);
      } catch {
        /* keep the illustrative flight, which stays marked as an example */
      }
    }
    setTrip(ex);
    requestAnimationFrame(() => document.getElementById("main")?.focus());
  };

  const addFlightFromPlan = (l: Leg) => {
    if (readOnly) return; // a shared trip is never changed, and never overwrites the viewer's own
    const legs = [...(trip?.legs ?? []).filter((x) => x.id !== l.id), l].sort((a, b) => toMs(a.scheduledDep) - toMs(b.scheduledDep));
    setTrip({ legs, transferMinutes: trip?.transferMinutes });
  };
  const keepExample = (legs: Leg[]) =>
    trip?.example && legs.every((l) => trip.legs.some((x) => x.id === l.id && x.scheduledDep === l.scheduledDep)) ? trip.example : undefined;
  const keepIllustrative = (legs: Leg[]) => trip?.illustrative?.filter((id) => legs.some((l) => l.id === id));

  const [shareMsg, setShareMsg] = useState<string | null>(null);
  const share = async () => {
    if (!trip) return;
    const url = shareUrl(trip);
    // Open the link once in the background: the server writes its preview (with the verdict) while the
    // backend's forecast cache is warm, and keeps it for five minutes for whoever opens the link next.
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
    setTimeout(() => setShareMsg(null), 6000);
  };

  const shown: Shown | undefined = assess.s === "ok" ? assess : assess.s === "loading" ? assess.prev : undefined;
  const allSources = shown?.a.sources ?? [];

  return (
    <I18nContext.Provider value={i18n}>
      <UiContext.Provider value={ui}>
        <a className="skip" href="#main">
          {t("skip")}
        </a>
        <div className="shell">
          <header className="topbar">
            <a className="wordmark" href="/" onClick={(e) => { e.preventDefault(); setTab("trip"); }}>
              <Mark />
              <span>
                {t("appName")}
                <small>{t("tagline")}</small>
              </span>
            </a>
            <button type="button" className="chip-btn" onClick={() => setSheet({ open: true })}>
              <BookIcon />
              <span>{t("sourcesButton")}</span>
            </button>
            <button type="button" className="chip-btn" onClick={() => setLang(lang === "en" ? "hi" : "en")}>
              <span className="sr-only">{t("langToggleLabel")}: </span>
              <span lang={lang === "en" ? "hi" : "en"}>{t("langToggle")}</span>
            </button>
            <button type="button" className="chip-btn" onClick={toggleTheme} aria-label={t("themeDarkLabel")} aria-pressed={theme === "dark"} title={theme === "dark" ? t("themeLight") : t("themeDark")}>
              {theme === "dark" ? <SunIcon /> : <MoonIcon />}
            </button>
          </header>

          {allSample && (
            <div className="banner sample" role="status">
              <span>{t("apiOffline")}</span>
            </div>
          )}
          {!allSample && sampleParts.length > 0 && (
            <div className="banner sample" role="status">
              <span>{t("someSample", { parts: sampleParts.map((k) => t(`part_${k}` as StringKey)).join(", ") })}</span>
            </div>
          )}
          {!allSample && anyFixture && (
            <div className="banner sample" role="status">
              <span>{t("apiFixture")}</span>
            </div>
          )}
          {readOnly && trip && (
            <div className="banner" role="status">
              <span>{t("sharedBanner")}</span>
              <button type="button" className="chip-btn" onClick={() => { setReadOnly(false); history.replaceState(null, "", "/"); saveTrip(trip); }}>
                {t("makeCopy")}
              </button>
            </div>
          )}

          <nav
            className="tabs"
            role="tablist"
            aria-label={t("tabsLabel")}
            onKeyDown={(e) => {
              const order: Tab[] = ["trip", "plan", "pulse", "rights"];
              const i = order.indexOf(tab);
              const next = e.key === "ArrowRight" ? order[(i + 1) % 4] : e.key === "ArrowLeft" ? order[(i + 3) % 4] : null;
              if (next) {
                e.preventDefault();
                setTab(next);
                document.getElementById(`tab-${next}`)?.focus();
              }
            }}
          >
            {(["trip", "plan", "pulse", "rights"] as Tab[]).map((k) => (
              <button
                key={k}
                type="button"
                role="tab"
                id={`tab-${k}`}
                aria-selected={tab === k}
                tabIndex={tab === k ? 0 : -1}
                aria-controls="main"
                className="tab"
                onClick={() => setTab(k)}
              >
                {t(`tab${k[0].toUpperCase()}${k.slice(1)}` as StringKey)}
              </button>
            ))}
          </nav>

          <main id="main" tabIndex={-1} className="stage" role="tabpanel" aria-labelledby={`tab-${tab}`}>
            {tab === "trip" && (
              <>
                {!trip && !editing && <Hero delhi={delhi} examples={examples} now={now} onExample={startExample} onOwn={() => setEditing(true)} onRetry={loadDelhi} />}
                {(editing || (trip && editing)) && (
                  <TripEditor
                    initial={trip?.legs ?? []}
                    transferMinutes={trip?.transferMinutes}
                    busy={assess.s === "loading"}
                    onSubmit={(legs, tm) => {
                      setTrip(legs.length ? { legs, transferMinutes: tm, example: keepExample(legs), illustrative: keepIllustrative(legs) } : null);
                      setEditing(false);
                      setReadOnly(false);
                      focusMain();
                    }}
                  />
                )}
                {trip && !editing && (
                  <TripView
                    trip={trip}
                    state={assess}
                    shown={shown}
                    now={now}
                    readOnly={readOnly}
                    onRetry={() => runAssess(trip)}
                    onEdit={() => {
                      setEditing(true);
                      focusMain();
                    }}
                    onClear={() => {
                      setTrip(null);
                      setReadOnly(false);
                      history.replaceState(null, "", "/");
                      focusMain();
                    }}
                    onRemove={(id) => {
                      const legs = trip.legs.filter((l) => l.id !== id);
                      setTrip(legs.length ? { ...trip, legs, example: keepExample(legs), illustrative: keepIllustrative(legs) } : null);
                      focusMain();
                    }}
                    watch={watchEnabled(health) && !watchOff && !readOnly}
                    onWatchUnavailable={() => setWatchOff(true)}
                    onUseInstead={(replacesLegId, leg) => {
                      // Swap the onward leg for the safer option and re-assess.
                      const legs = trip.legs.map((l) => (l.id === replacesLegId ? leg : l));
                      setTrip({ ...trip, legs, example: keepExample(legs), illustrative: keepIllustrative(legs) });
                      focusMain();
                    }}
                    onShare={share}
                    shareMsg={shareMsg}
                    onRights={() => setTab("rights")}
                  />
                )}
              </>
            )}
            {tab === "plan" && <PlanStage now={now} onAddFlight={readOnly ? undefined : addFlightFromPlan} />}
            {tab === "pulse" && <PulseStage />}
            {tab === "rights" && <RightsStage applied={shown?.a.rights ?? []} now={now} />}
          </main>

          <footer className="foot">
            <p>
              <strong>{t("disclaimer")}</strong>
            </p>
            <p>
              <button type="button" className="linkish" onClick={() => setSheet({ open: true })}>
                {t("sourcesTitle")}
              </button>
            </p>
          </footer>
        </div>

        <SourcesSheet open={sheet.open} focus={sheet.focus} extra={allSources} extraOrigin={shown?.origin ?? "api"} onClose={() => setSheet({ open: false })} />
        <div className="sr-only" aria-live="polite" aria-atomic="true">
          {announcement}
        </div>
      </UiContext.Provider>
    </I18nContext.Provider>
  );
}

// ---------- first screen ----------

function Hero({
  delhi,
  examples,
  now,
  onExample,
  onOwn,
  onRetry,
}: {
  delhi: { fog: AirportFog[]; origin: Origin } | null | "error";
  examples: { list: ExampleTrip[]; origin: Origin } | null;
  now: number;
  onExample: (ex: ExampleTrip, origin: Origin) => void;
  onOwn: () => void;
  onRetry: () => void;
}) {
  const { t } = useI18n();
  const exampleTitle = (ex: ExampleTrip, origin: Origin) =>
    origin === "api" && ex.title ? ex.title : ex.legs.some((l) => l.mode === "flight") ? t("exampleTrainFlight") : t("exampleTwoTrains");
  const win = useMemo(() => ({ start: Math.floor(now / HOUR_MS) * HOUR_MS - HOUR_MS, end: Math.floor(now / HOUR_MS) * HOUR_MS + 30 * HOUR_MS }), [Math.floor(now / HOUR_MS)]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="stack-l">
      <div className="hero">
        <div className="stack">
          <h1>{t("heroTitle")}</h1>
          <p>{t("heroBody")}</p>
        </div>
        <div className="examples" role="group" aria-label={t("tryExample")}>
          {examples === null && (
            <>
              <Skeleton h={76} />
              <Skeleton h={76} />
            </>
          )}
          {examples?.list.map((ex) => (
            <button key={ex.id} type="button" className="example" onClick={() => onExample(ex, examples.origin)}>
              <span className="ex-icons" aria-hidden="true">
                {ex.legs.map((l) => (l.mode === "train" ? <TrainIcon key={l.id} /> : <PlaneIcon key={l.id} />))}
              </span>
              <span>
                <strong>{exampleTitle(ex, examples.origin)}</strong>
                <span className="sub">
                  {t("exampleLabel")}: {ex.legs.map((l) => `${l.from}→${l.to} ${formatIST(l.scheduledDep)}`).join(", ")}
                </span>
              </span>
              <span className="go" aria-hidden="true">
                <ArrowIcon />
              </span>
            </button>
          ))}
          <button type="button" className="btn btn-ghost" onClick={onOwn}>
            {t("addOwn")}
          </button>
        </div>
      </div>
      {delhi === null && <Skeleton h={180} />}
      {delhi === "error" && <Missing part={t("delhiFogNow")} onRetry={onRetry} />}
      {delhi && delhi !== "error" && <Timeline title={t("delhiFogNow")} window={win} now={now} fog={delhi.fog} origin={delhi.origin} />}
    </div>
  );
}


// ---------- trip view ----------

function TripView({
  trip,
  state,
  shown,
  now,
  readOnly,
  onRetry,
  onEdit,
  onClear,
  onRemove,
  onShare,
  onUseInstead,
  watch,
  onWatchUnavailable,
  shareMsg,
  onRights,
}: {
  trip: SavedTrip;
  state: AssessState;
  shown?: Shown;
  now: number;
  readOnly: boolean;
  onRetry: () => void;
  onEdit: () => void;
  onClear: () => void;
  onRemove: (id: string) => void;
  onShare: () => void;
  onUseInstead: (replacesLegId: string, leg: Leg) => void;
  watch: boolean;
  onWatchUnavailable: () => void;
  shareMsg: string | null;
  onRights: () => void;
}) {
  const { t, lang } = useI18n();
  const minute = Math.floor(now / 60_000);
  // What-if: minutes of delay assumed on the leg before each connection (keyed "from>to"). Reset per trip.
  const [delays, setDelays] = useState<Record<string, number>>({});
  const tripId = trip.legs.map((l) => l.id + l.scheduledDep).join("|");
  useEffect(() => setDelays({}), [tripId]);
  const win = useMemo(() => {
    const spans = (shown?.a.legs ?? trip.legs).map((l) => {
      const s = shown?.a.statuses.find((x) => x.legId === l.id);
      const base = legSpan(l);
      return { start: Math.min(base.start, s?.expectedDep ? toMs(s.expectedDep) : Infinity), end: Math.max(base.end, s?.expectedArr ? toMs(s.expectedArr) : 0) };
    });
    // Tight window around the trip so the whole trip fits a phone screen; "now" is drawn at the edge if outside.
    return tripWindow(spans, minute * 60_000, 1, 8, 3);
  }, [trip, shown, Math.floor(minute / 15)]); // eslint-disable-line react-hooks/exhaustive-deps

  if (state.s === "error" && !shown) {
    return (
      <div className="panel" role="alert">
        <p>{state.busy ? t("errorBusy") : t("errorGeneric")}</p>
        <div className="row mt-3">
          <button type="button" className="btn btn-primary" onClick={onRetry}>
            {t("retry")}
          </button>
          {!readOnly && (
            <button type="button" className="btn btn-ghost" onClick={onEdit}>
              {t("editTrip")}
            </button>
          )}
        </div>
      </div>
    );
  }
  if (!shown) {
    return (
      <div aria-busy="true" className="stack">
        <p role="status" className="muted">{t("checkingLong")}</p>
        <Skeleton h={120} />
        <Skeleton h={240} />
        <Skeleton h={160} />
      </div>
    );
  }

  const { a: real, origin } = shown;
  // Apply the what-if delays: the delayed leg arrives later, and each connection's verdict and buffer follow
  // the API's thresholds. Nothing is sent to the server while the slider moves.
  const key = (c: Connection) => `${c.fromLegId}>${c.toLegId}`;
  const anyWhatIf = Object.values(delays).some((d) => d > 0);
  const a: TripAssessment = anyWhatIf
    ? {
        ...real,
        connections: real.connections.map((c) => {
          const w = whatIf(c, delays[key(c)] ?? 0, real.assumptions);
          return { ...c, verdict: w.verdict, bufferMinutes: w.bufferMinutes };
        }),
        statuses: real.statuses.map((s) => {
          const c = real.connections.find((x) => x.fromLegId === s.legId);
          const d = c ? delays[key(c)] ?? 0 : 0;
          const leg = real.legs.find((l) => l.id === s.legId);
          if (!d || !leg) return s;
          return { ...s, expectedArr: new Date(toMs(leg.scheduledArr) + d * 60_000).toISOString(), delayMinutes: d };
        }),
      }
    : real;
  const order: Verdict[] = ["risky", "tight", "unknown", "safe"];
  const whatIfVerdict = anyWhatIf ? [...a.connections.map((c) => c.verdict)].sort((x, y) => order.indexOf(x) - order.indexOf(y))[0] : null;
  const deadlines: Deadline[] = [
    ...a.actions.filter((x) => x.deadline).map((x, i) => ({ id: `a-${x.id}-${i}`, time: x.deadline!, label: x.title })),
    ...a.rights.filter((r) => r.deadline && r.applies === "now").map((r, i) => ({ id: `r-${r.rule.id}-${i}`, time: r.deadline!, label: lang === "hi" && r.rule.hi ? r.rule.hi.action : r.rule.action })),
  ];

  return (
    <div aria-busy={state.s === "loading"} className="stack">
      <div className="trip-top">
        <VerdictCard
          a={real}
          origin={origin}
          example={!!trip.example}
          whatIf={whatIfVerdict ? { verdict: whatIfVerdict, minutes: Math.max(...Object.values(delays)) } : undefined}
        />
        <SaferOptions a={real} onUse={onUseInstead} readOnly={readOnly} />
      </div>

      <Timeline
        title={t("timelineTitle")}
        window={win}
        now={now}
        fog={orderFog(a.fog, a.legs)}
        origin={origin}
        legs={a.legs}
        statuses={a.statuses}
        connections={a.connections}
        deadlines={deadlines}
        illustrative={trip.illustrative}
        exposures={a.exposures}
        fit
      />

      {/* Share and edit come after the timeline, so on a phone the fog is in view on the first scroll. */}
      <div className="row align-center trip-actions">
          <button type="button" className="btn btn-ghost" onClick={onShare}>
            <ShareIcon />
            {t("share")}
          </button>
          {!readOnly && (
            <>
              <button type="button" className="btn btn-ghost" onClick={onEdit}>
                {t("editTrip")}
              </button>
              <button type="button" className="linkish small muted" onClick={onClear}>
                {t("clearTrip")}
              </button>
            </>
          )}
          {/* Kept mounted so screen readers hear the change of text. */}
          <span role="status" className="small break-all">
            {shareMsg ?? ""}
          </span>
        </div>


      <div className="grid-2 mt-0">
        <div className="stack">
          {a.connections.map((c) => (
            <ConnectionMath
              key={`${c.fromLegId}-${c.toLegId}`}
              c={real.connections.find((x) => key(x) === key(c)) ?? c}
              legs={a.legs}
              delay={delays[key(c)] ?? 0}
              onDelay={(d) => setDelays((cur) => ({ ...cur, [key(c)]: d }))}
              assumptions={(a.assumptions ?? []).filter((x) => x.id === "tight-margin" || x.id === `transfer:${c.fromLegId}:${c.toLegId}`)}
            />
          ))}
          {a.connections.length === 0 && <p className="panel muted">{t("noConnection")}</p>}
          <ActionsList actions={a.actions} now={now} />
          <Explain a={a} transferMinutes={trip.transferMinutes} />
        </div>
        <div className="stack">
          {/* Watching needs real train and flight numbers, so an example trip says why it cannot be watched. */}
          {watch && !trip.illustrative?.length && <WatchTrip legs={trip.legs} transferMinutes={trip.transferMinutes} onUnavailable={onWatchUnavailable} />}
          {watch && !!trip.illustrative?.length && <p className="panel small muted">{t("watchNeedsReal")}</p>}
          <LegsList a={a} origin={origin} onRemove={onRemove} readOnly={readOnly} illustrative={trip.illustrative} />
          {a.rights.length > 0 && (
            <section className="panel">
              <div className="panel-head">
                <h2>{t("tabRights")}</h2>
              </div>
              <ul className="small bullets after">
                {[...new Map(a.rights.map((r) => [r.rule.id, r])).values()].slice(0, 3).map((r) => (
                  <li key={r.rule.id}>{lang === "hi" && r.rule.hi ? r.rule.hi.situation : r.rule.situation}</li>
                ))}
              </ul>
              <button type="button" className="btn btn-ghost" onClick={onRights}>
                {t("seeAllRights")}
              </button>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
