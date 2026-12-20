import { useEffect, useRef, useState } from "react";
import { useSlider } from "../fx/motion";
import type { View } from "../ClientApp";
import { useI18n } from "../i18n/i18n";
import type { StringKey } from "../i18n/strings";
import { Sheet } from "./Sheet";
import { dayText } from "../v2/ui";

/** The saved trip's leave time, written by the answer page; shown beside "Your trip" on every other page. */
function useLeaveChip(lang: "en" | "hi"): { day: string; level: string } | null {
  const [v, setV] = useState<{ day: string; level: string } | null>(null);
  useEffect(() => {
    const read = () => {
      try {
        const x = JSON.parse(localStorage.getItem("foglink.v3.leave") ?? "null") as { at?: string; day?: string; level?: string } | null;
        setV(x?.at && Date.parse(x.at) > Date.now() - 6 * 3600_000 ? { day: dayText(x.day ?? x.at, lang), level: x.level ?? "low" } : null);
      } catch {
        setV(null);
      }
    };
    read();
    window.addEventListener("foglink-leave", read);
    return () => window.removeEventListener("foglink-leave", read);
  }, [lang]);
  return v;
}

const LINKS: { view: View; href: string; key: StringKey }[] = [
  { view: "home", href: "/", key: "navTrip" },
  { view: "station", href: "/station/", key: "navStation" },
  { view: "fog", href: "/fog/", key: "navFog" },
  { view: "record", href: "/record/", key: "navRecord" },
  { view: "rights", href: "/rights/", key: "navRights" },
  { view: "how", href: "/how/", key: "navHow" },
];

/** Wide screens: the pages as quiet links in the top bar. Phones: one Menu button that opens them in a sheet. */
export function Nav({ view, hasTrip }: { view: View; hasTrip: boolean }) {
  const { t, lang } = useI18n();
  const [open, setOpen] = useState(false);
  const leave = useLeaveChip(lang);
  const chip = (k: StringKey) =>
    k === "navTrip" && leave ? (
      <span className={`nav-chip lm-${leave.level}`}>
        {leave.day}
        <span className="lm-shape" aria-hidden="true" />
        <span className="sr-only">{lang === "hi" ? { low: "कम", medium: "मध्यम", high: "ज़्यादा" }[leave.level] : { low: "Low", medium: "Medium", high: "High" }[leave.level]}</span>
      </span>
    ) : null;
  const box = useRef<HTMLElement>(null);
  const bar = useSlider(box, 'a[aria-current="page"]', [view, lang]);
  const label = (k: StringKey) => (k === "navTrip" && !hasTrip ? t("navCheck") : t(k));
  return (
    <>
      <nav className="nav-links slider-box" aria-label={t("navLabel")} ref={box}>
        <span aria-hidden="true" className="slider" style={bar} />
        {LINKS.filter((l) => l.view !== "home" || view !== "home").map((l) => (
          <a key={l.view} href={l.href} className="quiet" aria-current={l.view === view ? "page" : undefined}>
            {label(l.key)}
            {view !== "home" && chip(l.key)}
          </a>
        ))}
      </nav>
      <button type="button" className="quiet menu-btn" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        {t("menu")}
      </button>
      <Sheet open={open} title={t("appName")} onClose={() => setOpen(false)}>
        <nav aria-label={t("navLabel")}>
          <ul className="menu-list">
            {LINKS.map((l) => (
              <li key={l.view}>
                <a href={l.href} className="menu-item" aria-current={l.view === view ? "page" : undefined}>
                  {label(l.key)}
                  {view !== "home" && chip(l.key)}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </Sheet>
    </>
  );
}
