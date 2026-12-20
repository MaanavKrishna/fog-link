// Small line icons drawn for Fog Link. All decorative: every one sits next to visible words.
import type { Verdict } from "../api/types";

const base = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;

/** The mark: three lamps receding into fog, nearest brightest. */
/** The Fog Link mark: a signal lamp seen through fog. A lamp disc cut by two bands of fog, with two streaks of mist
 *  leaving it. Lamp in deeper apricot, edge and streaks in ink. The same drawing as public/brand/mark.svg. */
export function LampMark() {
  return (
    <svg viewBox="0 0 64 64" aria-hidden="true" className="lampmark">
      <defs>
        <mask id="fl-mark-fog">
          <rect width="64" height="64" fill="#fff" />
          <rect y="35" width="64" height="4.5" rx="2.25" fill="#000" />
          <rect y="44" width="64" height="4" rx="2" fill="#000" />
        </mask>
      </defs>
      <g mask="url(#fl-mark-fog)">
        <circle cx="30" cy="32" r="19" fill="var(--signal-wait-mark)" />
        <circle cx="30" cy="32" r="19" fill="none" stroke="var(--color-ink)" strokeWidth="2.6" />
      </g>
      <path className="fl-streak" d="M50 37.25h8M53 46h5" stroke="var(--color-ink)" strokeWidth="2.6" strokeLinecap="round" opacity=".5" />
    </svg>
  );
}

export const TrainIcon = () => (
  <svg {...base}>
    <rect x="5" y="3" width="14" height="14" rx="3" />
    <path d="M5 11h14M9 21l1.5-3M15 21l-1.5-3" />
    <circle cx="9" cy="14" r="0.6" fill="currentColor" />
    <circle cx="15" cy="14" r="0.6" fill="currentColor" />
  </svg>
);

export const PlaneIcon = () => (
  <svg {...base}>
    <path d="M10.2 20.5 12 15l5.6 1.8c1 .3 1.9-.5 1.6-1.5L12.8 3.6c-.3-.8-1.3-.8-1.6 0L4.8 15.3c-.3 1 .6 1.8 1.6 1.5L12 15" />
  </svg>
);

export const ArrowUpIcon = () => (
  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 19V5M5.5 11.5 12 5l6.5 6.5" />
  </svg>
);

export const ShareIcon = () => (
  <svg {...base}>
    <path d="M12 3v12M7.5 7.5 12 3l4.5 4.5" />
    <path d="M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7" />
  </svg>
);

export const WatchIcon = () => (
  <svg {...base}>
    <path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z" />
    <path d="M10 21h4" />
  </svg>
);

export const SunIcon = () => (
  <svg {...base}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </svg>
);

export const MoonIcon = () => (
  <svg {...base}>
    <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
  </svg>
);

export const CloseIcon = () => (
  <svg {...base}>
    <path d="M6 6l12 12M18 6 6 18" />
  </svg>
);

/** A shape for each verdict, so colour is never the only cue. */
export function VerdictMark({ v }: { v: Verdict }) {
  if (v === "safe")
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="10" fill="currentColor" />
        <path d="M7.5 12.5l3 3 6-6.5" fill="none" stroke="var(--bg)" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  if (v === "tight")
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M12 2.5 22 20.5H2z" fill="currentColor" strokeLinejoin="round" />
        <path d="M12 9v5" stroke="var(--bg)" strokeWidth="2.4" strokeLinecap="round" />
        <circle cx="12" cy="17.3" r="1.3" fill="var(--bg)" />
      </svg>
    );
  if (v === "risky")
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <rect x="2.5" y="2.5" width="19" height="19" rx="3" fill="currentColor" />
        <path d="M8 8l8 8M16 8l-8 8" stroke="var(--bg)" strokeWidth="2.4" strokeLinecap="round" />
      </svg>
    );
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" strokeWidth="2" strokeDasharray="3 3" />
    </svg>
  );
}
export const Mark = LampMark;
