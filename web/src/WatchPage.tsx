"use client";
// Pages the watch emails link to. The id and token arrive in the query string; they are read once in the
// browser, removed from the address bar straight away, and kept only in memory. Nothing happens until the
// person presses the button, so mail scanners that open links cannot confirm or stop a watch on their own.
import { useEffect, useMemo, useRef, useState } from "react";
import type { Lang, WatchView } from "./api/types";
import { ApiError, api } from "./api/client";
import { I18nContext, dateLabel, makeT, useI18n } from "./i18n/i18n";
import { pageT } from "./i18n/page";
import { watchStrings } from "./i18n/pages/watch";
import { formatIST, istDate } from "./lib/time";
import { Mark, VerdictMark } from "./components/Icons";
import { Loading } from "./components/State";

const ID = /^[A-Za-z0-9_-]{6,80}$/;
const TOKEN = /^[A-Za-z0-9_.~-]{16,200}$/;

type Phase =
  | { p: "loading" }
  | { p: "bad-link" }
  | { p: "ready" }
  | { p: "working" }
  | { p: "confirmed"; view: WatchView }
  | { p: "stopped" }
  | { p: "error"; kind: "gone" | "busy" | "other" };

export function WatchPage({ mode }: { mode: "confirm" | "stop" }) {
  const [lang, setLang] = useState<Lang>("en");
  const [cred, setCred] = useState<{ id: string; token: string } | null>(null);
  const [phase, setPhase] = useState<Phase>({ p: "loading" });
  const read = useRef(false);

  useEffect(() => {
    // Read the link once: the first read strips it, so a second effect run (development) must not re-read.
    if (read.current) return;
    read.current = true;
    try {
      if (localStorage.getItem("foglink.lang") === "hi") setLang("hi");
      const theme = localStorage.getItem("foglink.theme");
      if (theme) document.documentElement.dataset.theme = theme;
    } catch {
      /* ignore */
    }
    // The fragment (#id=..&token=..) is preferred because browsers never send it to any server; the query
    // string is still accepted for links already sent.
    const hash = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const q = hash.get("token") ? hash : new URLSearchParams(window.location.search);
    const id = q.get("id") ?? "";
    const token = q.get("token") ?? "";
    // Remove the token from the address bar and history before anything else.
    history.replaceState(null, "", window.location.pathname);
    if (!ID.test(id) || !TOKEN.test(token)) {
      setPhase({ p: "bad-link" });
      return;
    }
    setCred({ id, token });
    setPhase({ p: "ready" });
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const i18n = useMemo(() => ({ lang, t: makeT(lang), setLang }), [lang]);

  const fail = (e: unknown) =>
    setPhase({ p: "error", kind: e instanceof ApiError && e.status === 404 ? "gone" : e instanceof ApiError && e.status === 429 ? "busy" : "other" });

  const confirm = async () => {
    if (!cred) return;
    setPhase({ p: "working" });
    try {
      const view = await api.watchConfirm(cred.id, cred.token);
      if (view.lang === "hi" || view.lang === "en") setLang(view.lang);
      setPhase({ p: "confirmed", view });
    } catch (e) {
      fail(e);
    }
  };
  const stop = async () => {
    if (!cred) return;
    setPhase({ p: "working" });
    try {
      await api.watchStop(cred.id, cred.token);
      setCred(null);
      setPhase({ p: "stopped" });
    } catch (e) {
      fail(e);
    }
  };

  return (
    <I18nContext.Provider value={i18n}>
      <header className="watch-top">
        <a className="wordmark" href="/" aria-label={pageT(watchStrings, lang)("home")}>
          <Mark />
          <span>{i18n.t("appName")}</span>
        </a>
      </header>
      <main id="main" className="page watch" tabIndex={-1} aria-busy={phase.p === "loading" || phase.p === "working"}>
        <div className="watch-lamps" aria-hidden="true">
          {[0, 1, 2, 3, 4, 5, 6].map((i) => (
            <i key={i} />
          ))}
        </div>
        <Body mode={mode} phase={phase} onConfirm={confirm} onStop={stop} />
      </main>
    </I18nContext.Provider>
  );
}

function Body({ mode, phase, onConfirm, onStop }: { mode: "confirm" | "stop"; phase: Phase; onConfirm: () => void; onStop: () => void }) {
  const { lang } = useI18n();
  const t = pageT(watchStrings, lang);
  const when = (iso: string | null) => (iso ? `${dateLabel(istDate(iso), lang)}, ${formatIST(iso)}` : "");
  const home = (
    <p className="watch-links">
      <a href="/">{t("open")}</a>
    </p>
  );
  switch (phase.p) {
    case "loading":
      return <Loading text={t("loading")} />;
    case "bad-link":
      return (
        <div className="watch-body">
          <h1 className="page-title watch-title">{t("badLink")}</h1>
          <div className="state" data-kind="error" role="alert">
            <p>{t("badLinkBody")}</p>
          </div>
          {home}
        </div>
      );
    case "ready":
    case "working":
      return (
        <div className="watch-body">
          <h1 className="page-title watch-title">{mode === "confirm" ? t("confirmTitle") : t("stopTitle")}</h1>
          <p className="page-lead">{mode === "confirm" ? t("confirmBody") : t("stopBody")}</p>
          <button type="button" className="board watch-action" onClick={mode === "confirm" ? onConfirm : onStop} disabled={phase.p === "working"}>
            {phase.p === "working" ? t("sending") : mode === "confirm" ? t("confirmButton") : t("stopButton")}
          </button>
          <p className="note" role="status">
            {phase.p === "working" ? "" : t("confirmNote")}
          </p>
        </div>
      );
    case "confirmed": {
      const v = phase.view;
      return (
        <>
          <div className="watch-body" role="status">
            <h1 className="page-title watch-title">{t("active")}</h1>
            <p className="page-lead">{t("activeBody")}</p>
            {v.lastVerdict ? (
              <p className="watch-verdict" data-v={v.lastVerdict}>
                <VerdictMark v={v.lastVerdict} />
                <span>
                  <span className="sr-only">{t("lastCheck")}: </span>
                  {t(`verdict_${v.lastVerdict}`)}
                </span>
              </p>
            ) : (
              <p className="note">{t("notChecked")}</p>
            )}
            <div className="watch-facts">
              {v.nextCheckAt && <p>{t("nextCheck", { time: when(v.nextCheckAt) })}</p>}
              <p>{t("ends", { time: when(v.endsAt) })}</p>
            </div>
            <div>
              <button type="button" className="outline" onClick={onStop}>
                {t("stopInstead")}
              </button>
            </div>
          </div>
          {v.legs.length > 0 && (
            <section className="watch-body" aria-labelledby="watch-trip-h">
              <h2 id="watch-trip-h" className="watch-trip-h">
                {t("yourTrip")}
              </h2>
              <ol className="watch-legs">
                {v.legs.map((l) => (
                  <li key={l.id} className="watch-leg">
                    <span className="how-node" aria-hidden="true" />
                    <div>
                      <p className="watch-leg-num">{l.number}</p>
                      <p className="watch-leg-times">
                        {l.from} <span className="time">{formatIST(l.scheduledDep)}</span>
                        <span aria-hidden="true"> – </span>
                        <span className="sr-only"> to </span>
                        {l.to} <span className="time">{formatIST(l.scheduledArr)}</span>
                      </p>
                    </div>
                  </li>
                ))}
              </ol>
            </section>
          )}
        </>
      );
    }
    case "stopped":
      return (
        <div className="watch-body" role="status">
          <h1 className="page-title watch-title">{t("stopped")}</h1>
          <div className="state" data-kind="empty">
            <p>{t("stoppedBody")}</p>
          </div>
          {home}
        </div>
      );
    case "error": {
      const [title, body] = phase.kind === "gone" ? (["gone", "goneBody"] as const) : phase.kind === "busy" ? (["busy", "busyBody"] as const) : (["error", "errorBody"] as const);
      return (
        <div className="watch-body" role="alert">
          <h1 className="page-title watch-title">{t(title)}</h1>
          <div className="state" data-kind="error">
            <p>{t(body)}</p>
          </div>
          {home}
        </div>
      );
    }
  }
}
