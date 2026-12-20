// The fog forecast's own record, as two bands of the track record: the fog model in plain words (where it runs, its
// held-out test, the failed ship test), and December so far per city on mornings the model never saw. Good, weak and
// too-few-to-say results sit in the same table in a fixed order, so no win leads; misses are listed by date.
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v3RecordStrings } from "../i18n/pages/v3-record";
import { v2api } from "./api";
import type { FogModelCard, FogTrackRecord, FogTrackSummary, SourceRef } from "./types";
import { Credits, dayText } from "./ui";
import { DataLabel } from "../v3/parts";

/** City names for the reporting airports the forecast covers. */
const ICAO_CITY: Record<string, string> = {
  VIDP: "Delhi",
  VILK: "Lucknow",
  VIAR: "Amritsar",
  VEPT: "Patna",
  VEGY: "Gaya",
  VIJP: "Jaipur",
  VEBN: "Varanasi",
  VECC: "Kolkata",
  VEBS: "Bhubaneswar",
  VERC: "Ranchi",
  VICG: "Chandigarh",
  VIAG: "Agra",
  VIKA: "Kanpur",
  VOBL: "Bengaluru",
  VOHS: "Hyderabad",
};

/** The product's area: North and East India, where winter fog stops trains and flights. Others are listed apart. */
const AREA = new Set(["VIDP", "VILK", "VIAR", "VEPT", "VEGY", "VIJP", "VEBN", "VECC", "VERC", "VICG", "VIAG", "VIKA"]);

/** The plain verdict, from the API's skill: a sentence means too few mornings; a number is judged by its range. */
export function verdictOf(s: FogTrackSummary): "better" | "notShown" | "tooFew" {
  if (typeof s.skill === "string") return "tooFew";
  return s.skill.vsClimatologyCi95[0] > 0 ? "better" : "notShown";
}

const OUT = {
  hit: "fog forecast, fog seen",
  miss: "fog not forecast, fog seen (miss)",
  falseAlarm: "fog forecast, not seen (false alarm)",
} as const;

type Row = [string, FogTrackRecord["byAirport"][string]];

/** "5 Dec" for a date "2026-12-05". */
function shortDay(date: string, lang: "en" | "hi"): string {
  return new Intl.DateTimeFormat(lang === "hi" ? "hi-IN" : "en-IN", {
    day: "numeric",
    month: "short",
    timeZone: "Asia/Kolkata",
  }).format(new Date(`${date.slice(0, 10)}T12:00:00+05:30`));
}

const fmt = (n: number) => Math.round(n).toLocaleString("en-IN");

const motionOk = () => typeof window !== "undefined" && !window.matchMedia("(prefers-reduced-motion: reduce)").matches && typeof IntersectionObserver !== "undefined";

/**
 * Plays an entrance once, when the element first scrolls into view. Nothing is armed before the page runs or under
 * reduced motion, so the final state is what shows there. `cls` is "" (still), "rv" (armed, waiting) or "rv is-in".
 */
export function useReveal<T extends Element>(): {
  ref: (el: T | null) => void;
  cls: string;
} {
  const [el, setEl] = useState<T | null>(null);
  const [armed, setArmed] = useState(false);
  const [inView, setIn] = useState(false);
  useEffect(() => {
    if (!el || inView || !motionOk()) return;
    setArmed(true);
    // In view, or already scrolled past (a jump to a later section), counts as seen: nothing waits hidden above.
    const check = () => {
      if (el.getBoundingClientRect().top < window.innerHeight * 0.92) setIn(true);
    };
    const io = new IntersectionObserver(check, { rootMargin: "0px 0px -8% 0px" });
    io.observe(el);
    window.addEventListener("scroll", check, { passive: true });
    window.addEventListener("resize", check, { passive: true });
    return () => {
      io.disconnect();
      window.removeEventListener("scroll", check);
      window.removeEventListener("resize", check);
    };
  }, [el, inView]);
  return { ref: setEl, cls: armed ? (inView ? "rv is-in" : "rv") : "" };
}

/** The order of an item in a reveal, for its delay. */
export const nth = (i: number): CSSProperties => ({
  ["--i" as string]: Math.min(i, 14),
});

/**
 * A big number that counts up once when it scrolls into view. The real number is always in the text (for screen
 * readers and copying); the count is a separate drawing hidden from them. Under reduced motion it shows at once.
 */
export function CountUp({ value }: { value: number }) {
  const [el, setEl] = useState<HTMLSpanElement | null>(null);
  const [shown, setShown] = useState(value);
  const done = useRef(false);
  useEffect(() => {
    setShown(value);
    if (!el || done.current || !motionOk() || value <= 0) return;
    let raf = 0;
    const io = new IntersectionObserver((es) => {
      if (!es.some((e) => e.isIntersecting)) return;
      io.disconnect();
      done.current = true;
      const t0 = performance.now();
      const dur = Math.min(1200, 600 + value * 25);
      const tick = (now: number) => {
        const p = Math.min(1, (now - t0) / dur);
        setShown(Math.round(value * (1 - Math.pow(1 - p, 3))));
        if (p < 1) raf = requestAnimationFrame(tick);
      };
      setShown(0);
      raf = requestAnimationFrame(tick);
    });
    io.observe(el);
    return () => {
      io.disconnect();
      cancelAnimationFrame(raf);
    };
  }, [el, value]);
  return (
    <span ref={setEl} className="v3r-count">
      <span aria-hidden="true" className="v3r-count-vis" style={{ minWidth: `${String(value).length}ch` }}>
        {shown}
      </span>
      <span className="sr-only">{value}</span>
    </span>
  );
}

export function FogRecordSection() {
  const t = usePageT(v3RecordStrings);
  const { lang } = useI18n();
  const [card, setCard] = useState<FogModelCard | null | "none">(null);
  const [rec, setRec] = useState<FogTrackRecord | null | "none">(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    v2api.model(lang).then(setCard, () => setCard("none"));
    v2api.fogRecord(lang).then(setRec, () => setRec("none"));
  }, [lang, attempt]);
  const retry = () => {
    setCard(null);
    setRec(null);
    setAttempt((n) => n + 1);
  };
  const city = (icao: string) => place(ICAO_CITY[icao] ?? icao, lang);
  const sources: SourceRef[] = [...(card && card !== "none" ? card.sources : []), ...(rec && rec !== "none" ? [rec.source] : [])];

  return (
    <>
      <Band
        id="v3r-b2"
        title={t("b2H")}
        left={card === null ? <BandSkeleton text={t("loading")} /> : card === "none" ? <BandError text={t("b2None")} retry={retry} /> : <ModelLead card={card} city={city} />}
        right={card && card !== "none" ? <ModelDetail card={card} /> : null}
      />
      <Band
        id="v3r-b3"
        title={t("b3H")}
        left={rec === null ? <BandSkeleton text={t("loading")} /> : rec === "none" ? <BandError text={t("b3None")} retry={retry} /> : <DecemberLead rec={rec} lang={lang} />}
        right={rec && rec !== "none" ? <DecemberDetail rec={rec} city={city} lang={lang} /> : null}
      />
      <Credits sources={sources} />
    </>
  );
}

/** A band: its title, one number and a sentence on the left; the detail on the right on wide screens. */
export function Band({ id, title, left, right }: { id: string; title: string; left: ReactNode; right: ReactNode }) {
  return (
    <section className="v3r-band" aria-labelledby={id}>
      <div className="v3r-left">
        <h2 id={id} className="v3r-h">
          {title}
        </h2>
        {left}
      </div>
      {right && <div className="v3r-right">{right}</div>}
    </section>
  );
}

function ModelLead({ card, city }: { card: FogModelCard; city: (icao: string) => string }) {
  const t = usePageT(v3RecordStrings);
  return (
    <div className="v3r-lead">
      <p className="v3r-num">
        <span className="time">
          <CountUp value={card.modelAirports.length} />
        </span>{" "}
        <span className="v3r-unit">{t("b2Count")}</span>
      </p>
      <p className="v3r-sent">{t("b2Where", { cities: card.modelAirports.map(city).join(", ") })}</p>
    </div>
  );
}

function ModelDetail({ card }: { card: FogModelCard }) {
  const t = usePageT(v3RecordStrings);
  const h = card.heldOut ?? {};
  const hasTest = typeof h.n === "number" && typeof h.positives === "number";
  const rv = useReveal<HTMLUListElement>();
  const closer = typeof h.brier === "number" && typeof h.brier_climatology === "number" ? h.brier < h.brier_climatology : null;
  return (
    <>
      <ul ref={rv.ref} className={`v3r-facts ${rv.cls}`}>
        {hasTest && (
          <li style={nth(1)}>
            {t("b2HeldOut", {
              winter: card.testWinter,
              hours: fmt(h.n),
              fog: fmt(h.positives),
            })}
            {closer !== null && <> {closer ? t("b2Closer") : t("b2NotCloser")}</>} <DataLabel label="history" source={card.sources[0]?.label} />
          </li>
        )}
        <li className={card.gatePassed ? undefined : "v3r-fail"} style={nth(2)}>
          {card.gatePassed ? t("b2Passed") : t("b2Failed")}
        </li>
      </ul>
      {card.selectionNote && (
        <details className="v3r-more">
          <summary>{t("b2Full")}</summary>
          <p lang="en">{card.selectionNote}</p>
        </details>
      )}
    </>
  );
}

/** Airports shown: the model's, then any other with fog mornings in the period, in a fixed alphabetical order. */
function decemberRows(rec: FogTrackRecord): Row[] {
  return Object.entries(rec.byAirport)
    .filter(([icao, v]) => rec.modelAirports.includes(icao) || v.summary.fogMornings > 0)
    .sort(([a], [b]) => (ICAO_CITY[a] ?? a).localeCompare(ICAO_CITY[b] ?? b));
}

function DecemberLead({ rec, lang }: { rec: FogTrackRecord; lang: "en" | "hi" }) {
  const t = usePageT(v3RecordStrings);
  const rows = decemberRows(rec);
  const better = rows.filter(([, v]) => verdictOf(v.summary) === "better").length;
  const few = rows.filter(([, v]) => verdictOf(v.summary) === "tooFew").length;
  return (
    <div className="v3r-lead">
      <p className="v3r-num">
        <span className="time">
          <CountUp value={better} />
        </span>{" "}
        <span className="v3r-unit">{t("b3Count", { all: rows.length })}</span>
      </p>
      <p className="v3r-sent">
        {t("b3Line", {
          from: dayText(rec.period.from, lang),
          to: dayText(rec.period.to, lang),
          few,
        })}{" "}
        <DataLabel label="history" source={rec.source.label} />
      </p>
      {rec.note && (
        <p className="v3r-note" lang={rec.lang ?? lang}>
          {rec.note}
        </p>
      )}
    </div>
  );
}

function DecemberDetail({ rec, city, lang }: { rec: FogTrackRecord; city: (icao: string) => string; lang: "en" | "hi" }) {
  const t = usePageT(v3RecordStrings);
  const rows = decemberRows(rec);
  const inArea = rows.filter(([icao]) => AREA.has(icao));
  const elsewhere = rows.filter(([icao]) => !AREA.has(icao));
  const dated = (outcome: string) => rows.map(([icao, v]) => [icao, v.mornings.filter((m) => m.outcome === outcome).map((m) => shortDay(m.date, lang))] as const).filter(([, d]) => d.length > 0);
  const misses = dated(OUT.miss);
  const alarms = dated(OUT.falseAlarm);
  return (
    <>
      <CityTable title={t("b3Area")} rows={inArea} city={city} />
      {elsewhere.length > 0 && <CityTable title={t("b3Other")} rows={elsewhere} city={city} />}
      <div className="v3r-misses">
        <h3 className="v3r-sub">{t("b3Missed")}</h3>
        {misses.length === 0 ? (
          <p className="v3r-quiet">{t("b3NoMiss")}</p>
        ) : (
          <ul>
            {misses.map(([icao, d]) => (
              <li key={icao}>
                <span className="v3r-mcity">{city(icao)}</span> <span className="v3r-mcount">({d.length})</span> <span className="v3r-mdays">{d.join(", ")}</span>
              </li>
            ))}
          </ul>
        )}
        {alarms.length > 0 && (
          <>
            <h3 className="v3r-sub">{t("b3False")}</h3>
            <ul>
              {alarms.map(([icao, d]) => (
                <li key={icao}>
                  <span className="v3r-mcity">{city(icao)}</span> <span className="v3r-mcount">({d.length})</span> <span className="v3r-mdays">{d.join(", ")}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </>
  );
}

function CityTable({ title, rows, city }: { title: string; rows: Row[]; city: (icao: string) => string }) {
  const t = usePageT(v3RecordStrings);
  const rv = useReveal<HTMLTableSectionElement>();
  return (
    <div className="v3r-tablewrap">
      <h3 className="v3r-sub">{title}</h3>
      <table className="v3r-table">
        <thead>
          <tr>
            <th scope="col">{t("b3City")}</th>
            <th scope="col">{t("b3Mornings")}</th>
            <th scope="col">{t("b3Beat")}</th>
          </tr>
        </thead>
        <tbody ref={rv.ref} className={rv.cls}>
          {rows.map(([icao, v], i) => {
            const verdict = verdictOf(v.summary);
            return (
              <tr key={icao} className={`v3r-v-${verdict}`} style={nth(i)}>
                <th scope="row">
                  {city(icao)}
                  <span className="v3r-method">{v.summary.productMethod === "model" ? t("byModel") : t("byHistory")}</span>
                </th>
                <td className="time">
                  {t("b3Of", {
                    fog: v.summary.fogMornings,
                    all: v.summary.morningsScored,
                  })}
                </td>
                <td className="v3r-verdict">{verdict === "better" ? t("vBetter") : verdict === "notShown" ? t("vNotShown") : t("vTooFew")}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** This page's own outline while a band loads: one big number and a sentence. */
export function BandSkeleton({ text }: { text: string }) {
  return (
    <div className="v3r-skel" role="status" aria-live="polite">
      <span className="sk v3r-sk-num" aria-hidden="true" />
      <span className="sk v3r-sk-line" aria-hidden="true" />
      <p className="v3-skel-words">{text}</p>
    </div>
  );
}

/** One sentence and one action. */
export function BandError({ text, retry }: { text: string; retry: () => void }) {
  const t = usePageT(v3RecordStrings);
  return (
    <div className="v3r-empty" role="alert">
      <p>{text}</p>
      <button type="button" className="v3-retry" onClick={retry}>
        {t("retry")}
      </button>
    </div>
  );
}
