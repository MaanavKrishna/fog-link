import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { Freshness, Origin, SourceRef, Verdict } from "../api/types";
import { useI18n } from "../i18n/i18n";
import { countdown, crossedThreshold, formatCountdown, formatIST } from "../lib/time";
import type { StringKey } from "../i18n/strings";

/** Only plain web links from data are rendered as links. */
export function safeUrl(u: string | undefined | null): string | null {
  return u && /^https?:\/\//i.test(u) ? u : null;
}

/**
 * Source link primitive: opens an outside document in a new tab without passing this page's address or
 * a handle to it. Renders plain text when the URL is not an http(s) link. Says it opens a new tab.
 */
export function SourceLink({ url, children, className }: { url: string | undefined | null; children: React.ReactNode; className?: string }) {
  const { t } = useI18n();
  const href = safeUrl(url);
  if (!href) return <span className={className}>{children}</span>;
  return (
    <a className={`source-link${className ? ` ${className}` : ""}`} href={href} target="_blank" rel="noopener noreferrer">
      {children}
      <span className="sr-only"> ({t("opensNewTab")})</span>
    </a>
  );
}

// ---------- shared UI context ----------

interface Ui {
  openSources: (focus?: SourceRef) => void;
  announce: (msg: string) => void;
}
export const UiContext = createContext<Ui>({ openSources: () => {}, announce: () => {} });
export const useUi = () => useContext(UiContext);

/** Data that came from a fixture or sample is never shown as live or forecast. */
export function shownFreshness(f: Freshness, origin: Origin): Freshness {
  return origin === "api" ? f : "sample";
}

export function FreshnessBadge({ freshness, source, origin = "api" }: { freshness: Freshness; source?: SourceRef | null; origin?: Origin }) {
  const { t } = useI18n();
  const { openSources } = useUi();
  const f = shownFreshness(freshness, origin);
  const kind = t(`fresh_${f}` as StringKey);
  const label = source ? t("freshnessFrom", { kind, source: source.label }) : kind;
  return (
    <button type="button" className="fresh" data-f={f} onClick={() => openSources(source ?? undefined)} aria-label={label} title={label}>
      <span className="dot" aria-hidden="true" />
      {kind}
    </button>
  );
}

export function Signal({ verdict, small }: { verdict: Verdict; small?: boolean }) {
  return (
    <span className={`signal${small ? " small" : ""}`} aria-hidden="true">
      <i data-l="risky" className={verdict === "risky" ? "on" : ""} />
      <i data-l="tight" className={verdict === "tight" ? "on" : ""} />
      <i data-l="safe" className={verdict === "safe" ? "on" : ""} />
    </span>
  );
}

/**
 * Live countdown to a deadline. Screen readers hear it only when it crosses 2 h, 1 h, 30, 15, 5, 1 and
 * 0 minutes, through the page's single polite announcer. Reaching zero pulses once (unless reduced motion).
 */
export function Countdown({ deadline, now, title }: { deadline: string; now: number; title: string }) {
  const { t } = useI18n();
  const { announce } = useUi();
  const c = countdown(deadline, now);
  const prev = useRef<number | null>(null);
  const [hit, setHit] = useState(false);
  const units = { d: t("unitD"), h: t("unitH"), m: t("unitM"), s: t("unitS") };
  const text = formatCountdown(c, units);
  // Screen readers get whole words ("8 hours 35 minutes"), not the compact "8h 35m".
  const spoken = formatCountdown(c, { d: ` ${t("unitDLong")}`, h: ` ${t("unitHLong")}`, m: ` ${t("unitMLong")}`, s: ` ${t("unitSLong")}` });

  useEffect(() => {
    const p = prev.current;
    prev.current = c.totalMs;
    if (p === null) return;
    const m = crossedThreshold(p, c.totalMs);
    if (m === null) return;
    if (m === 0) {
      setHit(true);
      announce(t("announceOver", { title }));
    } else {
      // Say the mark that was crossed ("30m"), not the live remainder ("29m 59s").
      const left = m >= 60 ? `${m / 60}${units.h}` : `${m}${units.m}`;
      announce(t("announceLeft", { title, left }));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c.totalMs]);

  return (
    <span className="cd">
      <span className={`countdown${hit ? " hit" : ""}`} data-u={c.urgency} role="timer" aria-label={c.past ? t("deadlinePassed") : `${t("deadlineIn")} ${spoken}`}>
        {c.past ? t("deadlinePassed") : text}
      </span>
      <span className="muted small num">{t("deadlineAt", { time: formatIST(deadline) })}</span>
    </span>
  );
}

export function Skeleton({ h = 16, w = "100%", style }: { h?: number; w?: number | string; style?: React.CSSProperties }) {
  return <div className="skel" style={{ height: h, width: w, ...style }} aria-hidden="true" />;
}

export function Missing({ part, onRetry }: { part: string; onRetry?: () => void }) {
  const { t } = useI18n();
  return (
    <div className="banner" role="status">
      <span>{t("partMissing", { part })}</span>
      {onRetry && (
        <button type="button" className="chip-btn" onClick={onRetry}>
          {t("retry")}
        </button>
      )}
    </div>
  );
}
