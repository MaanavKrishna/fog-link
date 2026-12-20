// Station tonight: one station's trains in the next few hours as a departure board, the latest first.
// Columns: due | number and name | late by | platform. The board has no destination field, so the train's name
// (which carries its route) stands for it.
import { useEffect, useRef, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v3StationStrings } from "../i18n/pages/v3-station";
import { v2api } from "./api";
import { StationField } from "./Search";
import { sampleBoard } from "./sample";
import recordedBoard from "./recorded/board.json";
import type { Lang, StationBoard } from "./types";
import { Credits, Tag, clockText, dayText, minutesText } from "./ui";
import { Roll } from "../fx/motion";

type Train = StationBoard["trains"][number];
type Shown = { s: "idle" } | { s: "loading" } | { s: "ok"; b: StationBoard } | { s: "error" };

const DAY = 86_400_000;
const IST = 5.5 * 3600_000;
const istDate = (ms: number) => new Date(ms + IST).toISOString().slice(0, 10);

/** The scheduled moment of a row. An "HH:MM" without a date is put on the day that lands nearest the time checked. */
function dueAt(r: Train, checked: number): number | null {
  const iso = r.scheduledArrAt ?? r.scheduledDepAt;
  if (iso && !Number.isNaN(Date.parse(iso))) return Date.parse(iso);
  const hm = r.scheduledArr ?? r.scheduledDep;
  const m = hm ? /^(\d{1,2}):(\d{2})$/.exec(hm) : null;
  if (!m) return null;
  const base = Date.parse(`${istDate(checked)}T${m[1].padStart(2, "0")}:${m[2]}:00+05:30`);
  return [base - DAY, base, base + DAY].reduce((a, b) => (Math.abs(b - checked) < Math.abs(a - checked) ? b : a));
}

function weekday(ms: number, lang: Lang): string {
  return new Intl.DateTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", { weekday: "short", timeZone: "Asia/Kolkata" }).format(new Date(ms));
}

/** Cancelled first, then most late first; trains with no report last. */
function rank(r: Train): number {
  if (r.state === "cancelled") return 1e6;
  return r.delayMinutes ?? -1e6;
}

const isLate = (r: Train) => r.state === "cancelled" || (r.delayMinutes ?? 0) >= 15;

export function StationTonight({ now }: { now: number }) {
  const t = usePageT(v2Strings);
  const s = usePageT(v3StationStrings);
  const { lang } = useI18n();
  // Before a search the page shows the recorded Lucknow board, labelled, so it explains itself.
  const [code, setCode] = useState<string>(() => new URLSearchParams(location.search).get("code") ?? "recorded");
  const [picked, setPicked] = useState<{ name: string; nameHi?: string } | null>(null);
  const [board, setBoard] = useState<Shown>({ s: "idle" });
  const [attempt, setAttempt] = useState(0);
  const searchRef = useRef<HTMLDivElement>(null);
  const noneText = t("searchNone");

  // A search that finds nothing shakes the field once. The class is removed by a timer, not an animation event, so
  // nothing depends on the animation running (it does not under reduced motion).
  useEffect(() => {
    const box = searchRef.current;
    if (!box) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let wasNone = false;
    const check = () => {
      const note = box.querySelector(".combo-note");
      const none = !!note && note.textContent === noneText;
      if (none && !wasNone) {
        const field = box.querySelector<HTMLElement>(".field-in");
        if (field) {
          field.classList.remove("shake");
          void field.offsetWidth;
          field.classList.add("shake");
          clearTimeout(timer);
          timer = setTimeout(() => field.classList.remove("shake"), 420);
        }
      }
      wasNone = none;
    };
    const mo = new MutationObserver(check);
    mo.observe(box, { childList: true, subtree: true, characterData: true });
    return () => {
      mo.disconnect();
      clearTimeout(timer);
    };
  }, [noneText]);

  useEffect(() => {
    if (code !== "recorded") history.replaceState(null, "", `/station/?code=${encodeURIComponent(code)}`);
    if (code === "sample") return setBoard({ s: "ok", b: sampleBoard(now) });
    if (code === "recorded") return setBoard({ s: "ok", b: recordedBoard as StationBoard });
    let live = true;
    setBoard({ s: "loading" });
    v2api
      .board(code, 4)
      .then((b) => live && setBoard({ s: "ok", b }))
      .catch(() => live && setBoard({ s: "error" }));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code, attempt]);

  const b = board.s === "ok" ? board.b : null;
  const st = b?.station ?? (picked ? { code, ...picked } : null);
  const shownName = st ? (lang === "hi" && st.nameHi ? st.nameHi : place(st.name, lang)) : code;

  const checked = b ? Date.parse(b.fetchedAt) : now;
  const sorted = b ? [...b.trains].sort((x, y) => rank(y) - rank(x)) : [];
  const late = sorted.filter(isLate);
  // The rest read in time order, as a board does.
  const rest = sorted.filter((r) => !isLate(r)).sort((x, y) => (dueAt(x, checked) ?? 0) - (dueAt(y, checked) ?? 0));

  const focusSearch = () => searchRef.current?.querySelector("input")?.focus();

  return (
    <main id="main" className="v3-station" tabIndex={-1}>
      <div className="v3st-body">
        <header className="v3st-head">
          <h1 className="v3st-title">{t("stTitle")}</h1>
          <p className="v3st-lead">{t("stLead")}</p>
        </header>

        <div className="v3st-search" role="search" ref={searchRef}>
          <StationField
            label={s("searchLabel")}
            name={shownName === code ? undefined : shownName}
            code={code === "recorded" || code === "sample" ? "" : code}
            onPick={(h) => {
              setPicked({ name: h.name, nameHi: h.nameHi });
              setCode(h.code);
            }}
          />
          <p className="v3st-hint">{t("stSearch")}</p>
        </div>

        {board.s === "loading" && <BoardSkeleton words={s("loading", { station: shownName })} heads={s} />}

        {board.s === "error" && (
          <div className="v3st-state" role="alert">
            <p>{s("failed", { station: shownName })}</p>
            <button type="button" className="board v3st-action" onClick={() => setAttempt((n) => n + 1)}>
              {s("retry")}
            </button>
          </div>
        )}

        {b && (
          <section className="v3st-board" aria-labelledby="v3st-h">
            {b.label === "sample" && <p className="sample-banner">{t("sampleData")}</p>}
            {code === "recorded" && <p className="sample-banner">{t("recordedBoard", { day: dayText(b.fetchedAt, lang), time: clockText(b.fetchedAt, lang) })}</p>}

            <div className="v3st-top">
              <h2 id="v3st-h" className="v3st-name">
                {shownName}
                <span className="v3st-code">{b.station.code}</span>
              </h2>
              <p className="v3st-meta">
                {code !== "recorded" && <Tag label={b.label} />}
                <span>{s("checkedAt", { time: `${clockText(b.fetchedAt, lang)}, ${dayText(b.fetchedAt, lang)}` })}</span>
              </p>
              {b.worstDelayMinutes != null && b.worstDelayMinutes > 0 && late.length > 0 && (
                <p className="v3st-sum">
                  <span className="v3st-worst">
                    {b.worstDelayMinutes >= 15 && <span className={`v3st-shape lm-${b.worstDelayMinutes >= 60 ? "high" : "medium"}`} aria-hidden="true" />}
                    <Roll value={minutesText(b.worstDelayMinutes, lang)} />
                  </span>{" "}
                  <span className="v3st-sumw">{t("stWorst")}</span>
                </p>
              )}
              {late.length > 0 && <p className="v3st-count">{t("stCount", { late: b.lateCount, all: b.trains.length, h: b.windowHours })}</p>}
            </div>

            <div className="v3st-main">
              {late.length === 0 ? (
                <div className="v3st-state">
                  <p>{s("empty", { station: shownName, h: b.windowHours })}</p>
                  <button type="button" className="textbtn" onClick={focusSearch}>
                    {s("emptyAction")}
                  </button>
                </div>
              ) : (
                <Board rows={late} checked={checked} lang={lang} s={s} label={s("boardName", { station: shownName })} />
              )}

              {rest.length > 0 && (
                <details className="v3st-rest">
                  <summary>{rest.length === 1 ? s("oneMoreOnTime") : s("moreOnTime", { n: rest.length })}</summary>
                  <Board rows={rest} checked={checked} lang={lang} s={s} label={shownName} quiet />
                </details>
              )}

              <Credits sources={b.sources ?? [b.source]} />
            </div>
          </section>
        )}
      </div>
    </main>
  );
}

type S = ReturnType<typeof usePageT<typeof v3StationStrings.en>>;

function Heads({ s }: { s: S }) {
  return (
    <div className="v3st-heads" aria-hidden="true">
      <span>{s("colDue")}</span>
      <span>{s("colTrain")}</span>
      <span>{s("colLate")}</span>
      <span>{s("colPf")}</span>
    </div>
  );
}

function Board({ rows, checked, lang, s, label, quiet }: { rows: Train[]; checked: number; lang: Lang; s: S; label: string; quiet?: boolean }) {
  return (
    <div className={`v3st-table${quiet ? " v3st-quiet" : ""}`}>
      <Heads s={s} />
      <ol className="v3st-rows" aria-label={label}>
        {rows.map((r, i) => (
          <Row key={`${r.number}-${r.scheduledArr ?? r.scheduledDep ?? i}`} r={r} i={i} checked={checked} lang={lang} s={s} />
        ))}
      </ol>
    </div>
  );
}

/** Rows flip in like a board's flaps, 35 ms apart; the delay stops growing after the eighth so the whole board lands
 *  in about 600 ms. */
const flip = (i: number) => ({ animationDelay: `${Math.min(i, 8) * 35}ms` });

function Row({ r, i, checked, lang, s }: { r: Train; i: number; checked: number; lang: Lang; s: S }) {
  const due = dueAt(r, checked);
  const otherDay = due != null && istDate(due) !== istDate(checked);
  const cancelled = r.state === "cancelled";
  const d = r.delayMinutes;
  const level = cancelled || d == null || d < 15 ? null : d >= 60 ? "high" : "medium";
  const expIso = r.expectedArr ?? r.expectedDep;
  const exp = expIso && !Number.isNaN(Date.parse(expIso)) ? Date.parse(expIso) : null;
  const expDay = exp != null && due != null && istDate(exp) !== istDate(due);

  let lateText: string;
  if (cancelled) lateText = s("cancelled");
  else if (d == null) lateText = s("noReport");
  else if (d >= 15) lateText = s("late", { m: minutesText(d, lang) });
  else lateText = s("onTime");

  return (
    <li className={`v3st-row${cancelled ? " is-cancelled" : ""}${level ? ` lv-${level}` : ""}`} style={flip(i)}>
      <span className="v3st-due time">
        <span className="v3st-t">{due != null ? clockText(new Date(due).toISOString(), lang) : "–"}</span>
        {otherDay && due != null && <span className="v3st-day">{dayText(new Date(due).toISOString(), lang)}</span>}
      </span>
      <span className="v3st-train">
        <span className="v3st-num">{r.number}</span>
        {r.name && (
          <span className="v3st-tname" lang="en">
            {r.name}
          </span>
        )}
      </span>
      <span className="v3st-late">
        <span className="v3st-ltext">
          {level && <span className={`v3st-shape lm-${level}`} aria-hidden="true" />}
          <Roll value={lateText} />
        </span>
        {level && exp != null && (
          <span className="v3st-exp">
            {s("expected", { time: clockText(new Date(exp).toISOString(), lang) })}
            {expDay && `, ${weekday(exp, lang)}`}
          </span>
        )}
      </span>
      <span className="v3st-pf">{r.platform ? s("pf", { p: r.platform }) : s("pfNone")}</span>
    </li>
  );
}

function BoardSkeleton({ words, heads }: { words: string; heads: S }) {
  return (
    <div className="v3st-skel" role="status" aria-live="polite">
      <p className="v3st-skel-words shimmer">{words}</p>
      <div className="v3st-table" aria-hidden="true">
        <Heads s={heads} />
        {Array.from({ length: 6 }, (_, i) => (
          <div key={i} className="v3st-skrow">
            <span className="sk sk-a" />
            <span className="sk sk-b" />
            <span className="sk sk-c" />
            <span className="sk sk-d" />
          </div>
        ))}
      </div>
    </div>
  );
}
