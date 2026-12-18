// How it works: for judges and the curious. The path from sources to answer, drawn as a journey line, each
// source with its live state from /health and its credit line from /sources, and the three promises.
// Every statement is taken from docs/architecture.md and data/FOG_MODEL_RESULT.md; live states come from the API.
import { useCallback, useEffect, useState } from "react";
import type { Health, Origin, SourceRef } from "../api/types";
import { api } from "../api/client";
import { dateLabel, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { howStrings, type HowKey } from "../i18n/pages/how";
import { safeUrl } from "../components/TripSheets";
import { Failed, Loading } from "../components/State";
import type { PageProps } from "./types";

/** /health as the API sends it (dataFiles v1.1, features v1.3). */
type HealthFull = Health & {
  dataFiles?: Record<string, "data/out" | "stand-in" | "missing">;
  features?: { watch?: boolean };
};

type T = (key: HowKey, vars?: Record<string, string | number>) => string;

/** Which health flag says whether a source is answering. */
const LIVE_KEY: Record<string, string> = { "noaa-awc": "aviationweather", railradar: "railradar", aerodatabox: "aerodatabox", adsbfi: "adsbfi" };
/** Which built data file a static source feeds. */
const FILE_KEY: Record<string, string> = {
  iem: "fog_climatology",
  "dgca-schedule": "schedule",
  "dgca-traffic": "on_time",
  "dgca-car-m4": "rules",
  "irctc-refund-rules": "rules",
  ourairports: "airports",
  osm: "stations",
};
const USED_FOR: Record<string, HowKey> = {
  "noaa-awc": "u_noaa",
  adsbfi: "u_adsb",
  railradar: "u_rail",
  aerodatabox: "u_adb",
  iem: "u_iem",
  "dgca-schedule": "u_sched",
  "dgca-traffic": "u_ontime",
  "dgca-car-m4": "u_carm4",
  "irctc-refund-rules": "u_irctc",
  ourairports: "u_oa",
  osm: "u_osm",
};

type Lit = "on" | "off" | "unknown" | null;

/** A source's state in words, from the health answer. Null when the health answer says nothing about it. */
export function sourceState(id: string, h: HealthFull | null | undefined): { lit: Lit; key: HowKey } | null {
  const live = LIVE_KEY[id];
  const file = FILE_KEY[id];
  if (!live && !file) return null;
  if (!h) return { lit: "unknown", key: "liveUnknown" };
  if (live) {
    const on = h.liveSources?.[live];
    if (on === undefined) return null;
    if (on) return { lit: "on", key: "live" };
    return { lit: "off", key: id === "railradar" ? "railOff" : id === "aerodatabox" ? "adbOff" : "liveOff" };
  }
  const f = h.dataFiles?.[file];
  if (!f) return null;
  return f === "data/out" ? { lit: "on", key: "fileOk" } : { lit: "off", key: f === "stand-in" ? "fileStandIn" : "fileMissing" };
}

/** Live feeds first, then the files built offline, then other credits; data order inside each. */
export function orderSources(list: SourceRef[]): SourceRef[] {
  const rank = (s: SourceRef) => (LIVE_KEY[s.id] ? 0 : FILE_KEY[s.id] ? 1 : 2);
  return list
    .map((s, i) => ({ s, i }))
    .sort((a, b) => rank(a.s) - rank(b.s) || a.i - b.i)
    .map(({ s }) => s);
}

type HealthLoad = { s: "loading" } | { s: "done"; h: HealthFull | null };
type SourcesLoad = { s: "loading" } | { s: "ok"; list: SourceRef[]; origin: Origin } | { s: "error" };

export function HowPage(_props: PageProps) {
  const { lang } = useI18n();
  const t = usePageT(howStrings);
  const [health, setHealth] = useState<HealthLoad>({ s: "loading" });
  const [sources, setSources] = useState<SourcesLoad>({ s: "loading" });

  const load = useCallback(() => {
    let live = true;
    setHealth({ s: "loading" });
    setSources({ s: "loading" });
    api.health().then((h) => live && setHealth({ s: "done", h: h as HealthFull | null }));
    api
      .sources()
      .then((r) => live && setSources({ s: "ok", list: orderSources([...new Map(r.data.map((x) => [x.id, x])).values()]), origin: r.origin }))
      .catch(() => live && setSources({ s: "error" }));
    return () => {
      live = false;
    };
  }, []);
  useEffect(load, [load]);

  const h = health.s === "done" ? health.h : undefined;
  const flag = (v: boolean | undefined): Lit => (h === undefined ? null : h === null || v === undefined ? "unknown" : v ? "on" : "off");
  const storeLine = h === undefined ? null : h === null ? t("healthDown") : h.store === "local-sqlite" ? t("storeLocal") : h.store === "dynamodb" ? t("storeDynamo") : t("storeOther", { store: h.store });
  const model = flag(h?.liveSources?.textModel);
  const watch = flag(h?.features?.watch);

  const stops: { title: HowKey; body: HowKey; aws?: HowKey; state?: { lit: Lit; text: string } | null; end?: boolean }[] = [
    { title: "s1Title", body: "s1Body", aws: "s1Aws" },
    { title: "s2Title", body: "s2Body", aws: "s2Aws", state: storeLine ? { lit: h ? "on" : "unknown", text: storeLine } : null },
    { title: "s3Title", body: "s3Body", aws: "s3Aws" },
    { title: "s4Title", body: "s4Body", aws: "s4Aws", state: model ? { lit: model, text: model === "on" ? t("modelOn") : model === "off" ? t("modelOff") : t("healthDown") } : null },
    { title: "s5Title", body: "s5Body", aws: "s5Aws", state: watch ? { lit: watch, text: watch === "on" ? t("watchOn") : watch === "off" ? t("watchOff") : t("healthDown") } : null },
    { title: "s6Title", body: "s6Body", end: true },
  ];

  return (
    <main id="main" className="page how" tabIndex={-1} aria-busy={health.s === "loading" || sources.s === "loading"}>
      <header className="how-head">
        <h1 className="page-title">{t("title")}</h1>
        <p className="page-lead">{t("lead")}</p>
        <nav className="how-jump" aria-label={t("jump")}>
          <a href="#how-path">{t("pathTitle")}</a>
          <a href="#how-sources">{t("sourcesTitle")}</a>
          <a href="#how-promises">{t("promisesTitle")}</a>
          <a href="#how-honest">{t("honestTitle")}</a>
        </nav>
      </header>

      <section className="how-section" id="how-path" aria-labelledby="how-path-h">
        <div className="how-section-head">
          <h2 id="how-path-h">{t("pathTitle")}</h2>
          <p className="note">{t("pathLead")}</p>
        </div>
        <div className="how-section-body">
          <ol className="how-line">
            {stops.map((s) => (
              <li key={s.title} className="how-stop" data-end={s.end || undefined}>
                <span className="how-node" aria-hidden="true" />
                <div className="how-stop-body">
                  <h3>{t(s.title)}</h3>
                  <p>{t(s.body)}</p>
                  {s.aws && (
                    <p className="how-aws">
                      <strong>{t("onAws")}: </strong>
                      {t(s.aws)}
                    </p>
                  )}
                  {s.state && <StateLine lit={s.state.lit} text={s.state.text} t={t} />}
                </div>
              </li>
            ))}
          </ol>
          <p className="note how-infra">{t("infra")}</p>
        </div>
      </section>

      <section className="how-section" id="how-sources" aria-labelledby="how-sources-h">
        <div className="how-section-head">
          <h2 id="how-sources-h">{t("sourcesTitle")}</h2>
          <p className="note">{t("sourcesLead")}</p>
        </div>
        <div className="how-section-body">
          {sources.s === "loading" && <Loading text={t("sourcesLoading")} />}
          {sources.s === "error" && <Failed text={t("sourcesFailed")} onRetry={load} />}
          {sources.s === "ok" && (
            <>
              {sources.origin !== "api" && <p className="notice how-origin">{t("sourcesSample")}</p>}
              <ul className="how-sources">
                {sources.list.map((src) => {
                  const st = health.s === "done" ? sourceState(src.id, h) : null;
                  const href = safeUrl(src.url);
                  const used = USED_FOR[src.id];
                  return (
                    <li key={src.id} className="how-source">
                      {st ? (
                        <StateLine lit={st.lit} text={t(st.key)} t={t} />
                      ) : src.asOf && /^\d{4}-\d{2}-\d{2}/.test(src.asOf) ? (
                        <p className="how-state" data-lit="none">
                          <span className="how-lamp" aria-hidden="true" />
                          <span>{t("dated", { date: dateLabel(src.asOf, lang) })}</span>
                        </p>
                      ) : null}
                      <p className="how-credit">
                        {href ? (
                          <a href={href} target="_blank" rel="noopener noreferrer">
                            {src.label}
                          </a>
                        ) : (
                          src.label
                        )}
                      </p>
                      {used && (
                        <p className="meta">
                          <span className="sr-only">{t("usedFor")}: </span>
                          {t(used)}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </div>
      </section>

      <section className="how-section" id="how-promises" aria-labelledby="how-promises-h">
        <div className="how-section-head">
          <h2 id="how-promises-h">{t("promisesTitle")}</h2>
        </div>
        <ol className="how-section-body how-promises">
          {(
            [
              ["p1Title", "p1Body"],
              ["p2Title", "p2Body"],
              ["p3Title", "p3Body"],
            ] as const
          ).map(([title, body], i) => (
            <li key={title} className="how-promise">
              <span className="how-promise-n" aria-hidden="true">
                {i + 1}
              </span>
              <div>
                <h3>{t(title)}</h3>
                <p>{t(body)}</p>
                {title === "p3Title" && <p className="how-promise-more">{t("p3Watch")}</p>}
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="how-section" id="how-honest" aria-labelledby="how-honest-h">
        <div className="how-section-head">
          <h2 id="how-honest-h">{t("honestTitle")}</h2>
        </div>
        <div className="how-section-body">
          <ul className="how-honest">
            <li>{t("h1")}</li>
            <li>{t("h2")}</li>
            <li>{t("h3")}</li>
          </ul>
          <p className="how-model">{t("fogModel")}</p>
          <p className="note how-foot">{t("disclaimer")}</p>
        </div>
      </section>
    </main>
  );
}

function StateLine({ lit, text, t }: { lit: Lit; text: string; t: T }) {
  const word = lit === "on" ? t("stateOn") : lit === "off" ? t("stateOff") : t("stateUnknown");
  return (
    <p className="how-state" data-lit={lit ?? "unknown"}>
      <span className="how-lamp" aria-hidden="true" />
      <span>
        <span className="sr-only">{word}: </span>
        {text}
      </span>
    </p>
  );
}
