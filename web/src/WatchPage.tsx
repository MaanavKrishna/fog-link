"use client";
// Pages the watch emails link to. The id and token arrive in the query string; they are read once in the
// browser, removed from the address bar straight away, and kept only in memory. Nothing happens until the
// person presses the button, so mail scanners that open links cannot confirm or stop a watch on their own.
import { useEffect, useMemo, useRef, useState } from "react";
import type { Lang, WatchView } from "./api/types";
import { ApiError, api } from "./api/client";
import { I18nContext, makeT, useI18n } from "./i18n/i18n";
import type { StringKey } from "./i18n/strings";
import { formatIST, istDate } from "./lib/time";
import { Mark } from "./components/Icons";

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
      <main className="shell page-narrow stack" aria-busy={phase.p === "loading" || phase.p === "working"}>
        <a className="wordmark" href="/">
          <Mark />
          <span>{i18n.t("appName")}</span>
        </a>
        <Body mode={mode} phase={phase} onConfirm={confirm} onStop={stop} />
      </main>
    </I18nContext.Provider>
  );
}

function Body({ mode, phase, onConfirm, onStop }: { mode: "confirm" | "stop"; phase: Phase; onConfirm: () => void; onStop: () => void }) {
  const { t } = useI18n();
  const when = (iso: string | null) => (iso ? `${istDate(iso)} ${formatIST(iso)}` : "");
  switch (phase.p) {
    case "loading":
      return <div className="skel" style={{ height: 120 }} />;
    case "bad-link":
      return (
        <section className="panel stack-s" role="alert">
          <h1 className="lead">{t("watchBadLink")}</h1>
          <p className="muted">{t("watchBadLinkBody")}</p>
        </section>
      );
    case "ready":
    case "working":
      return (
        <section className="panel stack-s">
          <h1 className="lead">{mode === "confirm" ? t("watchConfirmTitle") : t("watchStopTitle")}</h1>
          <p className="muted">{mode === "confirm" ? t("watchConfirmBody") : t("watchStopBody")}</p>
          <div className="row">
            <button type="button" className="btn btn-primary" onClick={mode === "confirm" ? onConfirm : onStop} disabled={phase.p === "working"}>
              {phase.p === "working" ? t("watchSending") : mode === "confirm" ? t("watchConfirmButton") : t("watchStop")}
            </button>
          </div>
        </section>
      );
    case "confirmed":
      return (
        <section className="panel stack-s" role="status">
          <h1 className="lead">{t("watchActive")}</h1>
          <ul className="bullets small">
            {phase.view.legs.map((l) => (
              <li key={l.id} className="num">
                {l.number} {l.from} {formatIST(l.scheduledDep)} → {l.to} {formatIST(l.scheduledArr)}
              </li>
            ))}
          </ul>
          {phase.view.lastVerdict && <p>{t("watchLastVerdict", { verdict: t(`verdict_${phase.view.lastVerdict}` as StringKey) })}</p>}
          {phase.view.nextCheckAt && <p className="small muted">{t("watchNextCheck", { time: when(phase.view.nextCheckAt) })}</p>}
          <p className="small muted">{t("watchEnds", { time: when(phase.view.endsAt) })}</p>
          <div className="row">
            <button type="button" className="btn btn-ghost" onClick={onStop}>
              {t("watchStop")}
            </button>
          </div>
        </section>
      );
    case "stopped":
      return (
        <section className="panel stack-s" role="status">
          <h1 className="lead">{t("watchStopped")}</h1>
          <p className="muted">{t("watchStoppedBody")}</p>
          <p>
            <a href="/">{t("watchBackHome")}</a>
          </p>
        </section>
      );
    case "error":
      return (
        <section className="panel stack-s" role="alert">
          <h1 className="lead">{phase.kind === "gone" ? t("watchGone") : phase.kind === "busy" ? t("errorBusy") : t("watchError")}</h1>
          {phase.kind === "gone" && <p className="muted">{t("watchGoneBody")}</p>}
        </section>
      );
  }
}
