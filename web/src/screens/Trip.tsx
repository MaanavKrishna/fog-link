import { useEffect, useMemo, useRef, useState } from "react";
import type { Connection, Leg, Origin, PlanOption, TrainOption, TripAssessment, Verdict } from "../api/types";
import { api } from "../api/client";
import { useI18n } from "../i18n/i18n";
import type { StringKey } from "../i18n/strings";
import { Lamps } from "../components/Lamps";
import { PlaneIcon, ShareIcon, TrainIcon, VerdictMark, WatchIcon } from "../components/Icons";
import { RightsSheet, SourcesSheet, WatchSheet, WhySheet } from "../components/TripSheets";
import { applyWhatIf, bandWord, composeAnswer, dur, fogAt, mainConnection, stopName, vis, when } from "../lib/answer";
import { lampOpacity } from "../lib/lamps";
import { addDays, formatIST, istIso, toMs } from "../lib/time";
import type { SavedTrip } from "../lib/trip";
import { WHATIF_MAX, WHATIF_STEP } from "../lib/whatif";

/** An assessment, where it came from, and the language its own sentences are written in. */
export type Shown = { a: TripAssessment; origin: Origin; lang?: "en" | "hi" };
type SheetName = "why" | "rights" | "sources" | "watch" | null;

const VERDICT_WORD: Record<Verdict, StringKey> = { safe: "verdictSafe", tight: "verdictTight", risky: "verdictRisky", unknown: "verdictUnknown" };

export function TripScreen({
  trip,
  shown,
  loading,
  failed,
  now,
  readOnly,
  watchAvailable,
  onRetry,
  onSwap,
  onShare,
  onWatchUnavailable,
  shareMsg,
}: {
  trip: SavedTrip;
  shown?: Shown;
  loading: boolean;
  failed: "busy" | "down" | null;
  now: number;
  readOnly: boolean;
  watchAvailable: boolean;
  onRetry: () => void;
  onSwap: (replacesLegId: string, leg: Leg) => void;
  onShare: () => void;
  onWatchUnavailable: () => void;
  shareMsg: string | null;
}) {
  const { t } = useI18n();
  const [sheet, setSheet] = useState<SheetName>(null);
  // What-if: minutes late on the leg into the first change. Kept when a safer option is swapped in, so the
  // traveller sees the same late train now making the new connection; reset for a different trip.
  const [delay, setDelay] = useState(0);
  const firstKey = trip.legs[0] ? `${trip.legs[0].id}@${trip.legs[0].scheduledDep}` : "";
  useEffect(() => setDelay(0), [firstKey]);

  if (!shown) {
    return (
      <div className="trip">
        <div className="trip-side">
          <Lamps visibilityM={null} variant="airport" className="trip-scene" />
          <div className="answer" aria-live="polite">
            {failed ? (
              <>
                <p className="answer-title">{t("ansUnknown")}</p>
                <p className="answer-detail" role="alert">
                  {failed === "busy" ? t("busy") : t("serviceDown")}
                </p>
                <div>
                  <button type="button" className="outline" onClick={onRetry}>
                    {t("tryAgain")}
                  </button>
                </div>
              </>
            ) : (
              <>
                <p id="answer-title" className="answer-title" role="status" tabIndex={-1}>
                  {t("checking")}
                </p>
                <p className="meta">{t("checkingSlow")}</p>
              </>
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <TripView
      trip={trip}
      a={shown.a}
      origin={shown.origin}
      apiLang={shown.lang}
      refreshing={loading}
      now={now}
      readOnly={readOnly}
      delay={delay}
      setDelay={setDelay}
      sheet={sheet}
      setSheet={setSheet}
      watchAvailable={watchAvailable}
      onSwap={onSwap}
      onShare={onShare}
      onWatchUnavailable={onWatchUnavailable}
      shareMsg={shareMsg}
    />
  );
}

function TripView({
  trip,
  a,
  origin,
  apiLang,
  refreshing,
  now,
  readOnly,
  delay,
  setDelay,
  sheet,
  setSheet,
  watchAvailable,
  onSwap,
  onShare,
  onWatchUnavailable,
  shareMsg,
}: {
  trip: SavedTrip;
  a: TripAssessment;
  origin: Origin;
  apiLang?: "en" | "hi";
  refreshing: boolean;
  now: number;
  readOnly: boolean;
  delay: number;
  setDelay: (n: number) => void;
  sheet: SheetName;
  setSheet: (s: SheetName) => void;
  watchAvailable: boolean;
  onSwap: (replacesLegId: string, leg: Leg) => void;
  onShare: () => void;
  onWatchUnavailable: () => void;
  shareMsg: string | null;
}) {
  const { t, lang } = useI18n();
  const ans = composeAnswer(a, delay, lang);
  const main = mainConnection(a);
  const { connections, arrivalOf, departureOf } = applyWhatIf(a, delay);
  const legs = useMemo(() => [...a.legs].sort((x, y) => toMs(x.scheduledDep) - toMs(y.scheduledDep)), [a.legs]);
  const legById = (id: string) => a.legs.find((l) => l.id === id);
  const illustrative = new Set(trip.illustrative ?? []);
  const nextLeg = main ? legById(main.toLegId) : undefined;
  const firstLeg = main ? legById(main.fromLegId) : undefined;
  const nextWord = t(nextLeg?.mode === "train" ? "wordTrain" : "wordFlight");
  const firstWord = t(firstLeg?.mode === "flight" ? "wordFlight" : "wordTrain");
  // The action follows the same change the answer is about (the worst one once the delay is applied).
  const shownVerdict = ans.verdict;

  // Safer options for the delay on the slider: the API's own list at the real delay, or a what-if request once
  // the slider settles (the API lists options only for a Tight or Risky change, each Safe at that delay).
  const safer = useSaferOptions(trip, a, main, delay, lang, origin);
  const showSafer = !readOnly && main && shownVerdict !== "safe";

  // Primary action and its countdown.
  const focusSafer = () => {
    const el = document.getElementById("safer-top");
    el?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
    el?.focus({ preventScroll: true });
  };
  const onward = nextLeg ? departureOf(nextLeg) : null;
  // Count down to the next departure still ahead; none once every leg has left.
  const firstDep = legs.map(departureOf).filter((x) => x > now).sort((x, y) => x - y)[0] ?? null;
  const count = (deadline: number | null, key: "actLeft" | "actLeaves") => {
    if (deadline === null) return "";
    const mins = Math.floor((deadline - now) / 60_000);
    // A countdown helps only within a day; further out the day and time in the label say it better.
    if (mins > 24 * 60) return key === "actLeaves" ? t("actLeavesOn", { when: when(deadline, now, lang) }) : "";
    return mins <= 0 ? t("actPast") : t(key, { dur: dur(mins, lang, true) });
  };
  let primary: { label: string; count: string; onClick: () => void; kind: "safer" | "watch" };
  const hasSafer = safer.options.length > 0;
  // Once the onward leg has left, a "be ready by" action no longer helps.
  if (!readOnly && (shownVerdict === "tight" || shownVerdict === "risky") && onward !== null && onward > now) {
    primary = {
      label: shownVerdict === "risky" && hasSafer ? t("actSafer", { next: nextWord }) : t("actBackup", { time: when(onward, now, lang) }),
      count: count(onward, "actLeft"),
      onClick: hasSafer ? focusSafer : () => setSheet("why"),
      kind: "safer",
    };
  } else {
    primary = { label: t("actWatch"), count: count(firstDep, "actLeaves"), onClick: () => setSheet("watch"), kind: "watch" };
  }

  const fp = ans.focus.fog?.point;
  const sceneText = fp && fp.visibilityM !== null
    ? t("sceneAt", { place: ans.focus.name, time: formatIST(ans.focus.at), vis: vis(fp.visibilityM, lang), band: bandWord(fp.band, lang) })
    : t("sceneNone", { place: ans.focus.name, time: formatIST(ans.focus.at) });
  const fresh = fp?.freshness === "live" ? "trustLive" : fp?.freshness === "forecast" ? "trustForecast" : fp?.freshness === "sample" ? "trustSample" : "trustOther";
  const boardName =
    ans.focus.variant === "station" ? { hi: stopName(ans.focus.code, undefined, "hi"), en: stopName(ans.focus.code, undefined, "en") } : undefined;
  const history = historyAt(a, ans.focus.code, ans.focus.at);
  const top = safer.options[0];

  return (
    <div className="trip">
      <div className="stage-wrap">
        <Lamps visibilityM={fp?.visibilityM ?? null} variant={ans.focus.variant} board={boardName} at={ans.focus.at} className="stage" />
        <p className="caption" aria-hidden="true">
          <span className="cap-place">{t("capWhen", { place: ans.focus.name, when: when(ans.focus.at, now, lang) })}</span>
          <span className="cap-vis">
            {fp && fp.visibilityM !== null
              ? t("capVis", { vis: vis(fp.visibilityM, lang), band: bandWord(fp.band, lang) })
              : history !== null && history > 0
                ? t("capHistory", { n: history })
                : t("noForecast")}
          </span>
          {!(fp && fp.visibilityM !== null) && history !== null && history > 0 && <span className="cap-meta">{t("capNoForecast")}</span>}
        </p>
      </div>

      <section className="hero" aria-labelledby="answer-title" aria-busy={refreshing}>
        <p className="verdict" data-v={ans.verdict}>
          <VerdictMark v={ans.verdict} />
          {!main && <span className="sr-only">{t(VERDICT_WORD[ans.verdict])}: </span>}
          <span>
            {main
              ? t(ans.verdict === "safe" ? "verdictAtSafe" : ans.verdict === "tight" ? "verdictAtTight" : ans.verdict === "risky" ? "verdictAtRisky" : "verdictAtUnknown", {
                  place: ans.focus.name,
                })
              : t("focusLeave", { place: ans.focus.name })}
          </span>
        </p>
        <h1 id="answer-title" className="answer-title" tabIndex={-1}>
          {ans.title}
        </h1>
        {ans.detail && <p className="answer-detail">{ans.detail}</p>}
        {/* Say whether fog is part of the problem, so the scene and the answer never seem to disagree. */}
        {main && ans.verdict !== "safe" && (
          <p className="answer-cause">
            {fp && fp.visibilityM !== null
              ? fp.band === "fog" || fp.band === "dense"
                ? t("causeFog", { vis: vis(fp.visibilityM, lang) })
                : t("causeClear", { vis: vis(fp.visibilityM, lang) })
              : history !== null && history > 0
                ? t("causeHistory", { n: history })
                : null}
          </p>
        )}
        <p className="sr-only">{sceneText}</p>
        <div className="trust">
          <span className="dot" aria-hidden="true" />
          <button type="button" className="textbtn" onClick={() => setSheet("sources")}>
            {fp ? t(fresh, { time: formatIST(a.generatedAt) }) : history !== null ? t("trustHistory") : t("trustNone")}
          </button>
          {trip.example && <span className="flag">{t("exampleTrip")}</span>}
        </div>
        {origin === "sample" && <p className="notice">{t("sampleData")}</p>}
        {origin === "fixture" && <p className="notice">{t("fixtureData")}</p>}

        {main && main.bufferMinutes !== null && !readOnly && <WhatIf c={main} delay={delay} setDelay={setDelay} first={firstWord} />}

        {showSafer && (
          <div id="safer-top" className="safer-top" tabIndex={-1} aria-live="polite" aria-busy={safer.loading}>
            {top ? (
              <SaferItem o={top} lead={t("saferOne", { next: nextWord })} onSwap={onSwap} />
            ) : (
              <p className="note">{safer.loading ? t("saferLoading") : safer.failed ? t("saferFailed") : t("saferNone", { next: nextWord })}</p>
            )}
          </div>
        )}

        <div className="actionbar">
          {/* Phones: the safer option rides in the bar, so the flip and the fix are on one screen. */}
          {showSafer && top && (
            <button
              type="button"
              className="bar-safer"
              onClick={() => onSwap(top.replacesLegId, top.leg)}
              aria-label={t("saferUseLabel", { number: top.leg.number, time: formatIST(top.leg.scheduledDep) })}
            >
              {t("barSafer", { number: top.leg.number, time: formatIST(top.leg.scheduledDep), spare: dur(top.spare, lang, true) })}
            </button>
          )}
          <button type="button" className="board" onClick={primary.onClick}>
            <span className="label">{primary.label}</span>
            {primary.count && <span className="count time">{primary.count}</span>}
          </button>
          {primary.kind !== "watch" && !readOnly && (
            <button type="button" className="tool" onClick={() => setSheet("watch")}>
              <WatchIcon />
              {t("watch")}
            </button>
          )}
          <button type="button" className="tool" onClick={onShare}>
            <ShareIcon />
            {t("share")}
          </button>
        </div>
      </section>

      <main className="more" id="main">
        <section aria-labelledby="journey-title" className="more-journey">
          <h2 id="journey-title" className="section-title">
            {t("journey")}
          </h2>
          <ol className="journey">
            {legs.map((l, i) => {
              const c = connections.find((x) => x.fromLegId === l.id);
              const next = legs[i + 1];
              const late = c === connections[0] && delay > 0;
              return (
                <JourneyLeg
                  key={l.id}
                  leg={l}
                  first={i === 0}
                  last={i === legs.length - 1}
                  dep={departureOf(l)}
                  arr={arrivalOf(l)}
                  lateFrom={late ? toMs(l.scheduledArr) : null}
                  a={a}
                  now={now}
                  illustrative={illustrative.has(l.id)}
                  change={c && next ? c : undefined}
                />
              );
            })}
          </ol>
        </section>

        <div className="more-side">
          {showSafer && safer.options.length > 1 && (
            <section id="safer" aria-labelledby="safer-title">
              <h2 id="safer-title" className="section-title">
                {t("saferMore", { next: nextWord })}
              </h2>
              <ul className="safer-list">
                {safer.options.slice(1, 4).map((o) => (
                  <li key={o.key}>
                    <SaferItem o={o} onSwap={onSwap} />
                  </li>
                ))}
              </ul>
              <p className="note" style={{ marginTop: "var(--s-3)" }}>
                {t(nextLeg?.mode === "train" ? "saferNoteTrain" : "saferNote")}
              </p>
            </section>
          )}
          <nav className="links" aria-label={t("more")}>
            <button type="button" className="textbtn" onClick={() => setSheet("why")}>
              {t("why")}
            </button>
            <button type="button" className="textbtn" onClick={() => setSheet("rights")}>
              {t("rights")}
            </button>
            <button type="button" className="textbtn" onClick={() => setSheet("sources")}>
              {t("sources")}
            </button>
          </nav>
          <footer className="foot">
            <p>{t("disclaimer")}</p>
          </footer>
        </div>
      </main>

      {shareMsg && (
        <p className="toast" role="status">
          {shareMsg}
        </p>
      )}

      <WhySheet open={sheet === "why"} onClose={() => setSheet(null)} a={a} trip={trip} apiLang={apiLang} />
      <RightsSheet open={sheet === "rights"} onClose={() => setSheet(null)} a={a} now={now} />
      <SourcesSheet open={sheet === "sources"} onClose={() => setSheet(null)} sources={a.sources} origin={origin} />
      <WatchSheet
        open={sheet === "watch"}
        onClose={() => setSheet(null)}
        legs={trip.legs}
        transferMinutes={trip.transferMinutes}
        available={watchAvailable}
        example={!!trip.illustrative?.length}
        onUnavailable={onWatchUnavailable}
      />
    </div>
  );
}

function SaferItem({ o, lead, onSwap }: { o: SaferOption; lead?: string; onSwap: (replacesLegId: string, leg: Leg) => void }) {
  const { t, lang } = useI18n();
  return (
    <div className="safer-item">
      <span className="time">{formatIST(o.leg.scheduledDep)}</span>
      <span className="safer-what">
        {lead && <span className="safer-lead">{lead}</span>}
        <span className="who">
          {o.leg.name ? `${o.leg.name} ` : ""}
          <span className="nowrap">{o.leg.number}</span>
        </span>
        <span className="spare">{t("saferSpare", { spare: dur(o.spare, lang, true) })}</span>
      </span>
      <button
        type="button"
        className="outline"
        aria-label={t("saferUseLabel", { number: o.leg.number, time: formatIST(o.leg.scheduledDep) })}
        onClick={() => onSwap(o.replacesLegId, o.leg)}
      >
        {t("saferUse")}
      </button>
    </div>
  );
}

/** In past winters, how many times in ten this place was foggy (below 550 m) in the hour of `at`, from the API's
 *  own per-leg figures; null when the API gave none for this place and time. */
function historyAt(a: TripAssessment, code: string, at: number): number | null {
  for (const l of a.legs) {
    const e = a.exposures.find((x) => x.legId === l.id)?.exposure;
    if (!e) continue;
    if (l.to === code && Math.abs(toMs(l.scheduledArr) - at) < 3 * 3600_000 && e.arrHourPctBelow550 !== null) return tenths(e.arrHourPctBelow550);
    if (l.from === code && Math.abs(toMs(l.scheduledDep) - at) < 3 * 3600_000 && e.depHourPctBelow550 !== null) return tenths(e.depHourPctBelow550);
  }
  return null;
}
/** A percentage as "times in ten", the way people say it; 0 means under 1 in 20. */
export function tenths(pct: number): number {
  return pct < 5 ? 0 : Math.max(1, Math.round(pct / 10));
}

// ---------- journey line ----------

function FogAtStop({ a, code, at, pct }: { a: TripAssessment; code: string; at: number; pct: number | null }) {
  const { t, lang } = useI18n();
  const f = fogAt(a.fog, code, at);
  const v = f?.point.visibilityM ?? null;
  return (
    <p className="j-fog">
      <span className="mini-lamps" aria-hidden="true">
        {[30, 240, 600, 1500, 4500].map((d) => (
          <i key={d} style={{ opacity: v === null ? 0.18 : Math.max(0.12, lampOpacity(d, v)) }} />
        ))}
      </span>
      {f && v !== null ? (
        <span>
          <b>{bandWord(f.point.band, lang)}</b> {vis(v, lang)}
        </span>
      ) : pct !== null ? (
        <span>{tenths(pct) === 0 ? t("stopHistoryRare") : t("stopHistory", { n: tenths(pct) })}</span>
      ) : (
        <span>{t("noForecast")}</span>
      )}
    </p>
  );
}

function JourneyLeg({
  leg,
  first,
  last,
  dep,
  arr,
  lateFrom,
  a,
  now,
  illustrative,
  change,
}: {
  leg: Leg;
  first: boolean;
  last: boolean;
  dep: number;
  arr: number;
  lateFrom: number | null;
  a: TripAssessment;
  now: number;
  illustrative: boolean;
  change?: Connection;
}) {
  const { t, lang } = useI18n();
  const e = a.exposures.find((x) => x.legId === leg.id)?.exposure;
  const day = (ms: number) => {
    const w = when(ms, now, lang);
    return w.length > 5 ? w.slice(0, -6) : null;
  };
  return (
    <>
      <li className={`stop ${first ? "first end" : ""}`}>
        <span className={`j-time time${illustrative ? " is-example" : ""}`}>
          {formatIST(dep)}
          {illustrative && <span className="j-ex">{t("exampleTime")}</span>}
        </span>
        <span className="j-rail">
          <span className="j-node" />
        </span>
        <div className="j-body">
          <p className="j-place">
            {stopName(leg.from, leg.fromName, lang)}
            {first && day(dep) && <span className="j-day"> {day(dep)}</span>}
          </p>
          <FogAtStop a={a} code={leg.from} at={dep} pct={e?.depHourPctBelow550 ?? null} />
        </div>
      </li>
      <li className="ride">
        <span />
        <span className="j-rail" />
        <div className="j-body">
          {leg.mode === "train" ? <TrainIcon /> : <PlaneIcon />}
          {illustrative ? (
            <span className="flag">{t("exampleLeg")}</span>
          ) : (
            <span>
              <strong>
                {t(leg.mode === "train" ? "modeTrain" : "modeFlight")} {leg.number}
              </strong>
              {leg.name ? ` ${leg.name}` : ""}
            </span>
          )}
        </div>
      </li>
      <li className={`stop ${last ? "last end" : ""}`}>
        <span className={`j-time time${illustrative ? " is-example" : ""}`}>
          {lateFrom !== null && <del>{formatIST(lateFrom)}</del>}
          {lateFrom !== null ? <ins>{formatIST(arr)}</ins> : formatIST(arr)}
          {illustrative && <span className="j-ex">{t("exampleTime")}</span>}
        </span>
        <span className="j-rail">
          <span className="j-node" />
        </span>
        <div className="j-body">
          <p className="j-place">{stopName(leg.to, leg.toName, lang)}</p>
          {lateFrom !== null && <p className="meta">{t("late", { min: Math.round((arr - lateFrom) / 60_000) })}</p>}
          <FogAtStop a={a} code={leg.to} at={arr} pct={lateFrom === null ? (e?.arrHourPctBelow550 ?? null) : null} />
        </div>
      </li>
      {change && (
        <li className="change" data-v={change.verdict}>
          <span />
          <span className="j-rail" />
          <div className="j-body">
            {change.bufferMinutes !== null && (
              <p className="change-text">
                {t("change", { have: dur(Math.max(0, change.bufferMinutes), lang, true), need: dur(change.neededMinutes, lang, true) })}
              </p>
            )}
            <p className="verdict" data-v={change.verdict}>
              <VerdictMark v={change.verdict} />
              <span>{t(VERDICT_WORD[change.verdict])}</span>
            </p>
          </div>
        </li>
      )}
    </>
  );
}

// ---------- what-if ----------

function WhatIf({ c, delay, setDelay, first }: { c: Connection; delay: number; setDelay: (n: number) => void; first: string }) {
  const { t } = useI18n();
  const th = c.delayThresholds;
  const pct = (m: number) => `${Math.min(100, Math.max(0, (m / WHATIF_MAX) * 100)).toFixed(2)}%`;
  const value = delay === 0 ? t("whatIfOnTime") : t("whatIfValue", { min: delay });
  const verdictAt = (d: number): Verdict => (!th ? c.verdict : d >= th.riskyAtMinutes ? "risky" : d >= th.tightAtMinutes ? "tight" : "safe");
  return (
    <section className="whatif" aria-labelledby="whatif-label">
      <div className="whatif-head">
        <label id="whatif-label" htmlFor="whatif">
          {t("whatIfLabel", { first })}
        </label>
        <span className="whatif-value time" aria-hidden="true">
          {value}
        </span>
      </div>
      <div
        className="range"
        style={
          th
            ? ({ ["--tight-at" as string]: pct(th.tightAtMinutes), ["--risky-at" as string]: pct(th.riskyAtMinutes) } as React.CSSProperties)
            : ({ ["--tight-at" as string]: "100%", ["--risky-at" as string]: "100%" } as React.CSSProperties)
        }
      >
        <input
          id="whatif"
          type="range"
          min={0}
          max={WHATIF_MAX}
          step={WHATIF_STEP}
          value={delay}
          aria-valuetext={`${value}. ${t(VERDICT_WORD[verdictAt(delay)])}`}
          aria-describedby="whatif-hint"
          onChange={(e) => setDelay(Number(e.target.value))}
        />
      </div>
      {th && (
        <div className="range-marks" aria-hidden="true">
          {[
            { key: "verdictSafe" as const, from: 0, to: th.tightAtMinutes },
            { key: "verdictTight" as const, from: th.tightAtMinutes, to: th.riskyAtMinutes },
            { key: "verdictRisky" as const, from: th.riskyAtMinutes, to: WHATIF_MAX },
          ]
            // Name a stretch of the track only when it is wide enough to hold its word.
            .filter((seg) => seg.from < WHATIF_MAX && (seg.to - seg.from) / WHATIF_MAX >= 0.16)
            .map((seg) => (
              <span key={seg.key} style={{ left: pct(seg.from), transform: "none" }}>
                {t(seg.key)}
              </span>
            ))}
        </div>
      )}
      <p id="whatif-hint" className="note">
        {t("whatIfHint", { first })}
      </p>
    </section>
  );
}

// ---------- safer options ----------

interface SaferOption {
  key: string;
  leg: Leg;
  spare: number;
  replacesLegId: string;
}

function planToLeg(o: PlanOption, replaced: Leg | undefined): Leg {
  const arrDate = o.flight.arrIST < o.flight.depIST ? addDays(o.date, 1) : o.date;
  return {
    id: `swap-${o.flight.flightNo.replace(/\W/g, "")}`,
    mode: "flight",
    number: o.flight.flightNo,
    name: o.flight.airlineName,
    from: o.flight.origin,
    to: o.flight.destination,
    fromName: replaced?.fromName,
    toName: replaced?.toName,
    scheduledDep: istIso(o.date, o.flight.depIST),
    scheduledArr: istIso(arrDate, o.flight.arrIST),
  };
}

function toOptions(a: TripAssessment, flights: PlanOption[], trains: TrainOption[]): SaferOption[] {
  const out: SaferOption[] = [
    ...flights
      .filter((o) => o.replacesLegId && o.spareMinutes !== undefined)
      .map((o) => ({
        key: `f-${o.flight.flightNo}-${o.date}`,
        leg: planToLeg(o, a.legs.find((l) => l.id === o.replacesLegId)),
        spare: o.spareMinutes!,
        replacesLegId: o.replacesLegId!,
      })),
    ...trains.map((o) => ({ key: `t-${o.leg.number}-${o.leg.scheduledDep}`, leg: { ...o.leg, id: `swap-${o.leg.number.replace(/\W/g, "")}` }, spare: o.spareMinutes, replacesLegId: o.replacesLegId })),
  ];
  return out;
}

function useSaferOptions(trip: SavedTrip, a: TripAssessment, main: Connection | undefined, delay: number, lang: "en" | "hi", origin: Origin) {
  const [whatIf, setWhatIf] = useState<{ delay: number; key: string; options: SaferOption[]; failed?: boolean } | null>(null);
  const [loading, setLoading] = useState(false);
  const key = a.legs.map((l) => `${l.id}@${l.scheduledDep}`).join("|");
  const seq = useRef(0);
  useEffect(() => {
    if (!main || delay === 0 || origin !== "api") {
      setLoading(false);
      return;
    }
    if (whatIf && whatIf.delay === delay && whatIf.key === key) {
      setLoading(false);
      return;
    }
    setLoading(true);
    const id = ++seq.current;
    const timer = setTimeout(async () => {
      try {
        const r = await api.assess({ legs: trip.legs, transferMinutes: trip.transferMinutes, assumeDelayMinutes: { [main.fromLegId]: delay } }, lang);
        if (id !== seq.current) return;
        // A saved or sample answer is not for this delay: never list its options as if they were.
        if (r.origin !== "api") setWhatIf({ delay, key, options: [], failed: true });
        else setWhatIf({ delay, key, options: toOptions(r.data, r.data.alternatives, r.data.trainAlternatives) });
      } catch {
        if (id === seq.current) setWhatIf({ delay, key, options: [], failed: true });
      } finally {
        if (id === seq.current) setLoading(false);
      }
    }, 450);
    return () => clearTimeout(timer);
  }, [delay, key, main, lang, origin]); // eslint-disable-line react-hooks/exhaustive-deps

  // Sample or saved answers cannot say there is no safer option: only the live schedule can.
  if (delay === 0) {
    const options = toOptions(a, a.alternatives, a.trainAlternatives);
    return { options, loading: false, failed: origin !== "api" && options.length === 0 };
  }
  if (whatIf && whatIf.delay === delay && whatIf.key === key) return { options: whatIf.options, loading, failed: !!whatIf.failed };
  // While the slider moves, keep the last list whose options are still Safe at this delay.
  // Without the API's own margin there is no honest way to say which options stay Safe: show none until it answers.
  const margin = a.assumptions.find((x) => x.id === "tight-margin")?.minutes;
  if (margin === undefined) return { options: [], loading: origin === "api", failed: origin !== "api" };
  const base = whatIf && whatIf.key === key ? whatIf : { delay: 0, options: toOptions(a, a.alternatives, a.trainAlternatives) };
  const options = base.options.map((o) => ({ ...o, spare: o.spare - (delay - base.delay) })).filter((o) => o.spare >= margin);
  return { options, loading: origin === "api", failed: origin !== "api" && options.length === 0 };
}
