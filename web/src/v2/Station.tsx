// Station tonight: one station's late trains in the next few hours, worst delay first.
import { useEffect, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v2api } from "./api";
import { stationNote } from "./Search";
import { sampleBoard } from "./sample";
import recordedBoard from "./recorded/board.json";
import type { StationBoard, StationHit } from "./types";
import { Credits, Tag, boardTime, clockText, dayText, minutesText, Loading } from "./ui";

export function StationTonight({ now }: { now: number }) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<StationHit[]>([]);
  const [searchDown, setSearchDown] = useState(false);
  // Before a search the page shows the recorded Lucknow board, labelled, so it explains itself.
  const [code, setCode] = useState<string | null>(() => new URLSearchParams(location.search).get("code") ?? "recorded");
  const [board, setBoard] = useState<{ s: "idle" } | { s: "loading" } | { s: "ok"; b: StationBoard } | { s: "error" }>({ s: "idle" });

  useEffect(() => {
    if (q.trim().length < 2) return setHits([]);
    let live = true;
    const id = setTimeout(() => {
      v2api
        .stations(q.trim(), "en")
        .then((h) => {
          if (!live) return;
          setHits(h.slice(0, 6));
          setSearchDown(false);
        })
        .catch(() => {
          if (!live) return;
          setHits([]);
          setSearchDown(true);
        });
    }, 300);
    return () => {
      live = false;
      clearTimeout(id);
    };
  }, [q]);

  useEffect(() => {
    if (!code) return;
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
  }, [code]);

  const b = board.s === "ok" ? board.b : null;
  const rows = b ? [...b.trains].sort((x, y) => (y.delayMinutes ?? -1) - (x.delayMinutes ?? -1)) : [];
  return (
    <main id="main" className="page v2-page" tabIndex={-1}>
      <h1 className="page-title">{t("stTitle")}</h1>
      <p className="page-lead">{t("stLead")}</p>
      <form className="st-search" role="search" onSubmit={(e) => e.preventDefault()}>
        <label htmlFor="st-q" className="sr-only">
          {t("stSearch")}
        </label>
        <input id="st-q" className="field-in" value={q} placeholder={t("stSearch")} autoComplete="off" onChange={(e) => setQ(e.target.value)} />
        {hits.length > 0 && (
          <ul className="st-hits">
            {hits.map((h) => (
              <li key={h.code}>
                <button
                  type="button"
                  onClick={() => {
                    setCode(h.code);
                    setQ("");
                    setHits([]);
                  }}
                >
                  <span>
                    {lang === "hi" && h.nameHi ? h.nameHi : h.name}
                    {stationNote(h) && (
                      <span className="combo-hint" lang="en">
                        {stationNote(h)}
                      </span>
                    )}
                  </span>{" "}
                  <span className="st-code">{h.code}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {searchDown && <p role="alert">{t("stSearchDown")}</p>}
        {!code && (
          <button type="button" className="textbtn" onClick={() => setCode("recorded")}>
            {t("stRecorded")}
          </button>
        )}
      </form>

      {board.s === "loading" && <Loading text={t("loadBoard")} rows={6} />}
      {board.s === "error" && <p role="alert">{t("stFailed")}</p>}
      {b && (
        <section className="st-board" aria-labelledby="st-h">
          {b.label === "sample" && <p className="sample-banner">{t("sampleData")}</p>}
          {code === "recorded" && (
            <p className="sample-banner">{t("recordedBoard", { day: dayText(b.fetchedAt, lang), time: clockText(b.fetchedAt, lang) })}</p>
          )}
          <h2 id="st-h" className="st-name">
            {lang === "hi" && b.station.nameHi ? b.station.nameHi : place(b.station.name, lang)}
          </h2>
          <p className="st-sum">
            {b.worstDelayMinutes != null && b.worstDelayMinutes > 0 ? (
              <>
                <span className="st-worst time">{minutesText(b.worstDelayMinutes, lang)}</span> {t("stWorst")}
              </>
            ) : (
              t("stNoneLate")
            )}{" "}
            {code !== "recorded" && <Tag label={b.label} />}
          </p>
          <p className="st-count">{t("stCount", { late: b.lateCount, all: b.trains.length, h: b.windowHours })}</p>
          <ol className="st-rows">
            {rows.map((r) => (
              <li key={r.number + (r.scheduledArr ?? r.scheduledDep ?? "")} className={`st-row${(r.delayMinutes ?? 0) >= 60 ? " st-late" : ""}`}>
                <span className="st-num time">{r.number}</span>
                <span className="st-train">{r.name}</span>
                <span className="st-when time">
                  {boardTime(r.scheduledArrAt ?? r.scheduledDepAt ?? r.scheduledArr ?? r.scheduledDep, lang)}
                  {(r.expectedArr ?? r.expectedDep) && (r.delayMinutes ?? 0) >= 15 && <> {t("stExpected", { time: boardTime(r.expectedArr ?? r.expectedDep, lang) })}</>}
                </span>
                <span className="st-delay time">
                  {r.state === "cancelled" ? t("stCancelled") : r.delayMinutes == null ? "–" : r.delayMinutes >= 15 ? `+${minutesText(r.delayMinutes, lang)}` : t("onTimeNow")}
                </span>
              </li>
            ))}
          </ol>
          <p className="tonight-meta">{t("checked", { time: clockText(b.fetchedAt, lang) })}</p>
          <Credits sources={b.sources ?? [b.source]} />
        </section>
      )}
    </main>
  );
}
