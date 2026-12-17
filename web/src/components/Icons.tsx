// Small line icons drawn for Fog Link. Decorative unless given a title.
type P = { title?: string };
const base = (title?: string) => ({
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.8,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": title ? undefined : true,
  role: title ? "img" : undefined,
});

export const TrainIcon = ({ title }: P) => (
  <svg {...base(title)}>
    {title && <title>{title}</title>}
    <rect x="5" y="3" width="14" height="13" rx="3" />
    <path d="M5 10h14M9 20l-2 2M15 20l2 2M8 16l-1 4h10l-1-4" />
    <circle cx="9" cy="13" r=".8" fill="currentColor" />
    <circle cx="15" cy="13" r=".8" fill="currentColor" />
  </svg>
);

export const PlaneIcon = ({ title }: P) => (
  <svg {...base(title)}>
    {title && <title>{title}</title>}
    <path d="M21 15.5 13.5 11V5.2a1.5 1.5 0 0 0-3 0V11L3 15.5v2l7.5-2.2V19l-2 1.5V22l3.5-1 3.5 1v-1.5l-2-1.5v-3.7l7.5 2.2z" />
  </svg>
);

export const ArrowIcon = () => (
  <svg {...base()}>
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);

export const SunIcon = () => (
  <svg {...base()}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </svg>
);

export const MoonIcon = () => (
  <svg {...base()}>
    <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
  </svg>
);

export const ShareIcon = () => (
  <svg {...base()}>
    <path d="M12 3v12M7 8l5-5 5 5M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6" />
  </svg>
);

export const BookIcon = () => (
  <svg {...base()}>
    <path d="M2 5h7a3 3 0 0 1 3 3v12a2 2 0 0 0-2-2H2zM22 5h-7a3 3 0 0 0-3 3v12a2 2 0 0 1 2-2h8z" />
  </svg>
);

export const CloseIcon = () => (
  <svg {...base()}>
    <path d="M6 6l12 12M18 6 6 18" />
  </svg>
);

export const ModeIcon = ({ mode, title }: { mode: "train" | "flight"; title?: string }) =>
  mode === "train" ? <TrainIcon title={title} /> : <PlaneIcon title={title} />;

/** Wordmark: two drifting fog lines over a lamp-lit ground line. */
export const Mark = () => (
  <svg viewBox="0 0 32 32" aria-hidden="true">
    <rect width="32" height="32" rx="8" fill="var(--housing)" />
    <path d="M6 22h20" stroke="var(--lamp)" strokeWidth="3" strokeLinecap="round" />
    <path d="M6 16c4-3 7 3 10 0s6 3 10 0" stroke="#c9d3da" strokeWidth="2.6" fill="none" strokeLinecap="round" />
    <path d="M6 10c4-3 7 3 10 0s6 3 10 0" stroke="#c9d3da" strokeOpacity=".5" strokeWidth="2.6" fill="none" strokeLinecap="round" />
  </svg>
);
