// Search fields for the leg editor. Choosing a hit sets the real code (and the Hindi name for display), so an edited
// trip is assessed for the station chosen. Typing alone changes nothing. Requests wait for a pause in typing, need a
// few characters, and repeat questions come from the short-lived cache.
import { useEffect, useId, useRef, useState } from "react";
import { rememberHi, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v2api } from "./api";
import type { StationHit, TrainHit } from "./types";

type Hit = { key: string; title: string; sub: string; note?: string };

function Combo<T>({
  label,
  value,
  minChars,
  delayMs,
  find,
  toHit,
  onPick,
  inputMode,
  noneText,
}: {
  /** What to say when nothing matches. */
  noneText: string;
  label: string;
  /** What the field shows when not being edited: the chosen station or train. */
  value: string;
  minChars: number;
  delayMs: number;
  find: (q: string) => Promise<T[]>;
  toHit: (x: T) => Hit;
  onPick: (x: T) => void;
  inputMode?: "numeric" | "text";
}) {
  const t = usePageT(v2Strings);
  const id = useId();
  const [q, setQ] = useState<string | null>(null); // null: not editing, show the chosen value
  const [hits, setHits] = useState<T[]>([]);
  const [active, setActive] = useState(0);
  const [state, setState] = useState<"idle" | "busy" | "none" | "down">("idle");
  const box = useRef<HTMLDivElement>(null);
  // The latest search function, without making each render ask again.
  const findRef = useRef(find);
  findRef.current = find;

  useEffect(() => {
    if (q === null || q.trim().length < minChars) {
      setHits([]);
      setState("idle");
      return;
    }
    let live = true;
    const timer = setTimeout(() => {
      setState("busy");
      findRef.current(q.trim())
        .then((h) => {
          if (!live) return;
          setHits(h.slice(0, 6));
          setActive(0);
          setState(h.length ? "idle" : "none");
        })
        .catch(() => live && (setHits([]), setState("down")));
    }, delayMs);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [q, minChars, delayMs]);

  const pick = (x: T) => {
    onPick(x);
    setQ(null);
    setHits([]);
  };
  const open = q !== null && hits.length > 0;
  return (
    <div className="combo" ref={box}>
      <label htmlFor={`${id}-in`}>{label}</label>
      <input
        id={`${id}-in`}
        className="field-in"
        role="combobox"
        aria-expanded={open}
        aria-controls={`${id}-list`}
        aria-autocomplete="list"
        aria-activedescendant={open ? `${id}-o${active}` : undefined}
        inputMode={inputMode}
        autoComplete="off"
        value={q ?? value}
        onFocus={(e) => e.currentTarget.select()}
        onChange={(e) => setQ(e.target.value)}
        onBlur={() => setTimeout(() => !box.current?.contains(document.activeElement) && setQ(null), 150)}
        onKeyDown={(e) => {
          if (e.key === "Escape") setQ(null);
          if (!open) return;
          if (e.key === "ArrowDown") (e.preventDefault(), setActive((a) => Math.min(hits.length - 1, a + 1)));
          if (e.key === "ArrowUp") (e.preventDefault(), setActive((a) => Math.max(0, a - 1)));
          if (e.key === "Enter") (e.preventDefault(), pick(hits[active]));
        }}
      />
      {open && (
        <ul id={`${id}-list`} role="listbox" className="combo-list" aria-label={label}>
          {hits.map((x, i) => {
            const h = toHit(x);
            return (
              <li
                key={h.key}
                id={`${id}-o${i}`}
                role="option"
                aria-selected={i === active}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => pick(x)}
              >
                <span>
                  {h.title}
                  {h.note && (
                    <span className="combo-hint" lang="en">
                      {h.note}
                    </span>
                  )}
                </span>{" "}
                <span className="combo-sub">{h.sub}</span>
              </li>
            );
          })}
        </ul>
      )}
      {q !== null && state !== "idle" && (
        <p className="combo-note" role="status">
          {state === "busy" ? t("searching") : state === "none" ? noneText : t("searchDown")}
        </p>
      )}
    </div>
  );
}

/** An old station code answered with today's station carries a note ("ALD is now PRYJ"). Not yet in the shared
 *  contract, so read as optional. */
export function stationNote(s: StationHit): string | undefined {
  const n = (s as StationHit & { note?: unknown }).note;
  return typeof n === "string" && n ? n : undefined;
}

export function StationField({ label, name, code, onPick }: { label: string; name?: string; code: string; onPick: (s: StationHit) => void }) {
  const { lang } = useI18n();
  const t = usePageT(v2Strings);
  return (
    <Combo<StationHit>
      noneText={t("searchNone")}
      label={label}
      value={name || code}
      minChars={2}
      delayMs={350}
      // Asked in English: `name` stays the English name and `nameHi` carries the Hindi one, so the trip keeps both.
      find={(q) => v2api.stations(q, "en")}
      toHit={(s) => ({ key: s.code, title: lang === "hi" && s.nameHi ? s.nameHi : s.name, sub: s.code, note: stationNote(s) })}
      onPick={(s) => {
        if (s.nameHi) rememberHi(s.name, s.nameHi);
        onPick(s);
      }}
    />
  );
}

export function TrainField({ label, number, onPick }: { label: string; number: string; onPick: (t: TrainHit) => void }) {
  const t = usePageT(v2Strings);
  return (
    <Combo<TrainHit>
      noneText={t("searchNoTrain")}
      label={label}
      value={number}
      minChars={3}
      delayMs={500}
      inputMode="text"
      find={(q) => v2api.trains(q)}
      toHit={(x) => ({ key: x.number, title: `${x.number} ${x.name}`, sub: x.from && x.to ? `${x.from}–${x.to}` : "" })}
      onPick={onPick}
    />
  );
}
