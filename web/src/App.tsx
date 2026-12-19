import { useCallback, useEffect, useMemo, useState } from "react";
import type { Health, Lang } from "./api/types";
import { api } from "./api/client";
import { I18nContext, makeT } from "./i18n/i18n";
import { LampMark, MoonIcon, SunIcon } from "./components/Icons";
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
        <header className="topbar">
          <a className="wordmark" href="/">
            <LampMark />
            <span>{t("appName")}</span>
          </a>
          <Nav view={view} hasTrip={hasSavedTrip()} />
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
