import { useState } from "react";
import type { View } from "../ClientApp";
import { useI18n } from "../i18n/i18n";
import type { StringKey } from "../i18n/strings";
import { Sheet } from "./Sheet";

const LINKS: { view: View; href: string; key: StringKey }[] = [
  { view: "home", href: "/", key: "navTrip" },
  { view: "station", href: "/station", key: "navStation" },
  { view: "fog", href: "/fog", key: "navFog" },
  { view: "record", href: "/record", key: "navRecord" },
  { view: "rights", href: "/rights", key: "navRights" },
  { view: "how", href: "/how", key: "navHow" },
];

/** Wide screens: the pages as quiet links in the top bar. Phones: one Menu button that opens them in a sheet. */
export function Nav({ view, hasTrip, onNewTrip }: { view: View; hasTrip: boolean; onNewTrip?: () => void }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const label = (k: StringKey) => (k === "navTrip" && !hasTrip ? t("navCheck") : t(k));
  return (
    <>
      <nav className="nav-links" aria-label={t("navLabel")}>
        {LINKS.filter((l) => l.view !== "home" || view !== "home").map((l) => (
          <a key={l.view} href={l.href} className="quiet" aria-current={l.view === view ? "page" : undefined}>
            {label(l.key)}
          </a>
        ))}
      </nav>
      <button type="button" className="quiet menu-btn" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        {t("menu")}
      </button>
      <Sheet open={open} title={t("appName")} onClose={() => setOpen(false)}>
        <nav aria-label={t("navLabel")}>
          <ul className="menu-list">
            {hasTrip && view === "home" && onNewTrip && (
              <li>
                <button
                  type="button"
                  className="menu-item"
                  onClick={() => {
                    setOpen(false);
                    onNewTrip();
                  }}
                >
                  {t("newTrip")}
                </button>
              </li>
            )}
            {LINKS.map((l) => (
              <li key={l.view}>
                <a href={l.href} className="menu-item" aria-current={l.view === view ? "page" : undefined}>
                  {label(l.key)}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </Sheet>
    </>
  );
}
