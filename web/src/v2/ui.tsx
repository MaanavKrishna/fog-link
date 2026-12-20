// Small pieces shared by the whole-trip screens: the source label every number carries, and time wording.
import type { JourneyLeg, Label, Lang, SourceRef, TimeRange } from "./types";
import { place } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";

const LABEL_KEY = { live: "lLive", forecast: "lForecast", history: "lHistory", estimate: "lEstimate", sample: "lSample", schedule: "lSchedule" } as const;

/** The small word after a number saying where it comes from. The shape differs per kind, so it reads without colour. */
export function Tag({ label, className }: { label: Label; className?: string }) {
  const t = usePageT(v2Strings);
  return (
    <span className={`tag tag-${label}${className ? ` ${className}` : ""}`}>
      <span className="tag-mark" aria-hidden="true" />
      {t(LABEL_KEY[label])}
    </span>
  );
}

const IST = 5.5 * 3600_000;

/** "3:40" in IST, no leading zero, 12-hour, with the part of day kept separately. */
export function clock(iso: string, lang: Lang): { time: string; part: string } {
  const d = new Date(Date.parse(iso) + IST);
  const h24 = d.getUTCHours();
  const m = d.getUTCMinutes();
  const h = h24 % 12 === 0 ? 12 : h24 % 12;
  const time = `${h}:${String(m).padStart(2, "0")}`;
  let part: string;
  if (lang === "hi") part = h24 < 4 ? "रात" : h24 < 12 ? "सुबह" : h24 < 16 ? "दोपहर" : h24 < 20 ? "शाम" : "रात";
  else part = h24 < 12 ? "am" : "pm";
  return { time, part };
}

/** "3:40 am" / "सुबह 3:40". */
export function clockText(iso: string, lang: Lang): string {
  const c = clock(iso, lang);
  return lang === "hi" ? `${c.part} ${c.time}` : `${c.time} ${c.part}`;
}

/** Short 24-hour time for dense rows: "04:25". */
export function hm(iso: string): string {
  const d = new Date(Date.parse(iso) + IST);
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}

/** A range the way people say it: "11:20 to 1:40 pm". */
export function rangeText(r: TimeRange, lang: Lang): { e: string; l: string } {
  return { e: clockText(r.earliest, lang), l: clockText(r.latest, lang) };
}

export function minutesText(min: number, lang: Lang): string {
  const h = Math.floor(Math.abs(min) / 60);
  const m = Math.abs(min) % 60;
  if (lang === "hi") return h ? (m ? `${h} घंटे ${m} मिनट` : `${h} घंटे`) : `${m} मिनट`;
  return h ? (m ? `${h} h ${m} min` : `${h} h`) : `${m} min`;
}

export function placeName(l: JourneyLeg, which: "from" | "to", lang: Lang): string {
  if (l.kind !== "train" && l.kind !== "flight") return "";
  const code = which === "from" ? l.from : l.to;
  const hi = which === "from" ? l.fromNameHi : l.toNameHi;
  if (lang === "hi" && hi) return hi;
  const name = (which === "from" ? l.fromName : l.toName) ?? AIRPORT_CITY[code];
  return place(name || code, lang);
}

/** City names for the airports the screens name; anything else shows its code. */
export const AIRPORT_CITY: Record<string, string> = {
  DEL: "Delhi",
  LKO: "Lucknow",
  BLR: "Bengaluru",
  BOM: "Mumbai",
  ATQ: "Amritsar",
  JAI: "Jaipur",
  VNS: "Varanasi",
  PAT: "Patna",
  CCU: "Kolkata",
  IXC: "Chandigarh",
  SXR: "Srinagar",
  GAU: "Guwahati",
  KNU: "Kanpur",
  AGR: "Agra",
  HYD: "Hyderabad",
  MAA: "Chennai",
  PGH: "Pantnagar",
};

/** Date label "Sat 20 Dec" in IST. */
export function dayText(iso: string, lang: Lang): string {
  return new Intl.DateTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" }).format(new Date(iso));
}

/** A station's name short enough for the name board in the scene: "Lucknow Charbagh" becomes "Lucknow". */
export function boardName(name: string): string {
  return name.length > 12 ? name.split(/\s+/)[0] : name;
}

/**
 * A place as people say it: a station or airport code becomes the name the trip already gives it ("LKO" becomes
 * "Lucknow"), or the airport's city; free text ("Exam centre, Lucknow") stays as written.
 */
export function placeLabel(p: string, legs: JourneyLeg[], lang: Lang): string {
  for (const l of legs) {
    if (l.kind !== "train" && l.kind !== "flight") continue;
    if (l.to === p) return placeName(l, "to", lang);
    if (l.from === p) return placeName(l, "from", lang);
  }
  return place(AIRPORT_CITY[p] ?? p, lang);
}

/** True when the time falls on a different calendar day (IST) from `now`. */
export function otherDay(iso: string, now: number): boolean {
  const d = (t: number) => new Date(t + 5.5 * 3600_000).toISOString().slice(0, 10);
  return d(Date.parse(iso)) !== d(now);
}

/** Every source credit the API sends, each once, linked when it has an address. Sample data is labelled elsewhere. */
export function Credits({ sources }: { sources: SourceRef[] | undefined }) {
  const t = usePageT(v2Strings);
  const seen = new Set<string>();
  const list = (sources ?? []).filter((s) => s.freshness !== "sample" && !seen.has(s.label) && seen.add(s.label));
  if (list.length === 0) return null;
  return (
    <div className="credits">
      <p className="credits-k">{t("sources")}</p>
      <ul lang="en">
        {list.map((s) => (
          <li key={s.label}>
            {s.url ? (
              <a href={s.url} target="_blank" rel="noreferrer">
                {s.label}
              </a>
            ) : (
              s.label
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** A board time as the API sends it: a full ISO time, or a timetable "HH:MM". */
export function boardTime(v: string | null | undefined, lang: Lang): string {
  if (!v) return "";
  const m = /^(\d{1,2}):(\d{2})$/.exec(v);
  if (m) return clockText(`2000-01-01T${m[1].padStart(2, "0")}:${m[2]}:00+05:30`, lang);
  return Number.isNaN(Date.parse(v)) ? "" : clockText(v, lang);
}

/** Loading: what is being read, in words, over a still outline of the list that will appear. */
export function Loading({ text, rows = 4 }: { text: string; rows?: number }) {
  return (
    <div className="skel" role="status" aria-live="polite">
      <p className="skel-text">{text}</p>
      <div aria-hidden="true">
        {Array.from({ length: rows }, (_, i) => (
          <span key={i} className="skel-row" />
        ))}
      </div>
    </div>
  );
}
