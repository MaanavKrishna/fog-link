import { Ground } from "./fx/Ground";
import { usePointerFx } from "./fx/motion";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { Health, Lang } from "./api/types";
import { api } from "./api/client";
import { I18nContext, makeT } from "./i18n/i18n";
import { LampMark } from "./components/Icons";
import { useNow } from "./lib/hooks";
import type { View } from "./ClientApp";
import { Nav } from "./components/Nav";
import { V2Home } from "./v2/V2Home";
import { FogTonight } from "./v2/FogTonight";
import { WhatYouCanDo } from "./v2/WhatYouCanDo";
import { HowV2 } from "./v2/HowV2";
import { Receiver } from "./v2/Receiver";
import { StationTonight } from "./v2/Station";
import { RecordPage } from "./v2/Record";
import { BadLink } from "./v2/Receiver";
import { receiverCodeFrom } from "./v2/journey";

function initialLang(): Lang {
  try {
    return localStorage.getItem("foglink.lang") === "hi" ? "hi" : "en";
  } catch {
    return "en";
  }
}

function hasSavedTrip(): boolean {
  try {
    return !!localStorage.getItem("foglink.v2.trip");
  } catch {
    return false;
  }
}

/** The shell: language, theme, the top bar, a notice when the service does not answer, and the page for the route. */
export function App({ sharedCode, view = "home" }: { sharedCode?: string; view?: View }) {
  usePointerFx();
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

  // Health every 20 s, only to say plainly when the service is not answering.
  const [health, setHealth] = useState<Health | null>(null);
  const [healthChecked, setHealthChecked] = useState(false);
  useEffect(() => {
    const tick = async () => {
      setHealth(await api.health());
      setHealthChecked(true);
    };
    tick();
    const id = setInterval(tick, 20_000);
    return () => clearInterval(id);
  }, []);

  const now = useNow(1000);
  // The receiver page is one static file for every code: the code comes from the address.
  const receiverCode = useMemo(() => (view === "receiver" ? (sharedCode ?? receiverCodeFrom(window.location)) : null), [view, sharedCode]);

  return (
    <I18nContext.Provider value={i18n}>
      <a className="skip" href="#main">
        {t("skip")}
      </a>
      <div className="app">
        <Ground />
        <header className="topbar">
          <a className="wordmark" href="/">
            <LampMark />
            <span>{t("appName")}</span>
          </a>
          <Nav view={view} hasTrip={hasSavedTrip()} />
          <button type="button" className={`quiet lang-toggle lang-${lang}`} aria-label={t("langToggleLabel")} onClick={() => setLang(lang === "en" ? "hi" : "en")}>
            <span className="lt-pill" aria-hidden="true" />
            <span lang="en" className="lt-opt">EN</span>
            <span lang="hi" className="lt-opt">हिं</span>
          </button>
        </header>
        {healthChecked && !health && (
          <p className="service-note" role="status">
            {t("serviceNote")}
          </p>
        )}

        {view === "receiver" ? (
          receiverCode ? <Receiver code={receiverCode} now={now} /> : <BadLink />
        ) : view === "station" ? (
          <StationTonight now={now} />
        ) : view === "record" ? (
          <RecordPage />
        ) : view === "fog" ? (
          <FogTonight now={now} />
        ) : view === "rights" ? (
          <WhatYouCanDo />
        ) : view === "how" ? (
          <HowV2 />
        ) : (
          <V2Home now={now} />
        )}
      </div>
    </I18nContext.Provider>
  );
}
