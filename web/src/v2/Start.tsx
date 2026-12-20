// Start: one place to give the trip in any form. What was understood comes back as editable steps, with what is
// missing and what personal details were thrown away, then the two numbers the answer needs from the traveller.
import { useId, useRef, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { PlaneIcon, TrainIcon } from "../components/Icons";
import type { JourneyLeg, ParseResult } from "./types";
import type { AirportFog } from "../api/types";
import { Lamps } from "../components/Lamps";
import { vis } from "../lib/fogwords";
import { TonightStrip, labelOf, worstFirst } from "./Tonight";
import { Tag } from "./ui";
import { StationField, TrainField } from "./Search";
import { splitTrips, tripStartIso } from "./journey";
import { boardName, clockText, dayText, placeLabel, placeName } from "./ui";

export interface StartInput {
  legs: JourneyLeg[];
  homeMinutes: number;
  mustBe: { place: string; by: string } | null;
  sample: boolean;
}

export type Reader = {
  text: (text: string) => Promise<ParseResult>;
  file: (f: File) => Promise<ParseResult>;
  voice: (audio: Blob) => Promise<ParseResult>;
};

type Status = { s: "idle" } | { s: "reading"; via: "text" | "file" | "voice" } | { s: "done"; r: ParseResult; sample: boolean } | { s: "failed"; via: "text" | "file" | "voice" };

export function Start({
  reader,
  initial,
  onGo,
  onSample,
  cities,
}: {
  cities: AirportFog[] | null;
  reader: Reader;
  initial?: { r: ParseResult; sample: boolean; homeMinutes?: number; mustBe?: StartInput["mustBe"] };
  onGo: (input: StartInput) => void;
  onSample: () => ParseResult;
}) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const [text, setText] = useState("");
  const [status, setStatus] = useState<Status>(initial ? { s: "done", r: initial.r, sample: initial.sample } : { s: "idle" });
  const [steps, setSteps] = useState<JourneyLeg[]>(initial?.r.legs ?? []);
  const [homeMin, setHomeMin] = useState(initial?.homeMinutes ?? 30);
  const [mustPlace, setMustPlace] = useState(initial?.mustBe?.place ?? "");
  const [mustBy, setMustBy] = useState(initial?.mustBe?.by ?? "");
  const [editing, setEditing] = useState<string | null>(initial?.r.missing[0]?.legId ?? null);
  const fileRef = useRef<HTMLInputElement>(null);
  const ids = useId();

  const take = (r: ParseResult, sample = false) => {
    setStatus({ s: "done", r, sample });
    setSteps(r.legs);
    setEditing(r.missing[0]?.legId ?? null);
    setTimeout(() => document.getElementById("understood")?.focus({ preventScroll: false }), 50);
  };
  const run = async (via: "text" | "file" | "voice", p: Promise<ParseResult>) => {
    setStatus({ s: "reading", via });
    try {
      take(await p);
    } catch {
      setStatus({ s: "failed", via });
    }
  };

  // ---- voice: hold to speak
  const rec = useRef<MediaRecorder | null>(null);
  /** True between press and release: a release during the permission prompt must still stop the recording. */
  const holding = useRef(false);
  const [listening, setListening] = useState(false);
  const [noMic, setNoMic] = useState(false);
  const startRec = async () => {
    if (holding.current || rec.current) return;
    holding.current = true;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      holding.current = false;
      setNoMic(true);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!holding.current) {
        // let go while the browser was asking for the microphone: record nothing
        stream.getTracks().forEach((x) => x.stop());
        return;
      }
      const chunks: Blob[] = [];
      const r = new MediaRecorder(stream);
      r.ondataavailable = (e) => chunks.push(e.data);
      r.onstop = () => {
        stream.getTracks().forEach((x) => x.stop());
        const blob = new Blob(chunks, { type: r.mimeType });
        if (blob.size > 0) run("voice", reader.voice(blob));
      };
      r.start();
      rec.current = r;
      setListening(true);
    } catch {
      holding.current = false;
      setNoMic(true);
    }
  };
  const stopRec = () => {
    holding.current = false;
    rec.current?.state === "recording" && rec.current.stop();
    rec.current = null;
    setListening(false);
  };

  const r = status.s === "done" ? status.r : null;
  const sample = status.s === "done" && status.sample;
  const missing = (r?.missing ?? []).filter((m) => m.fields.some((f) => !filled(steps.find((s) => s.id === m.legId), f)));
  const lowConfidence = (r?.fields ?? []).some((f) => f.confidence === "low");
  const discardedCount = (r?.discarded ?? []).reduce((n, d) => n + d.count, 0);
  const hasAppointment = steps.some((s) => s.kind === "appointment");
  // A parser note that names a leg's train or flight number sits next to that leg; the rest go under the list.
  const legNumber = (s: JourneyLeg) => (s.kind === "train" || s.kind === "flight" ? s.number : null);
  const notesFor = (s: JourneyLeg) => (r?.notes ?? []).filter((n) => !!legNumber(s) && n.includes(legNumber(s)!));
  const looseNotes = (r?.notes ?? []).filter((n) => !steps.some((s) => !!legNumber(s) && n.includes(legNumber(s)!)));
  const travel = steps.filter((s) => s.kind === "train" || s.kind === "flight");
  const ready = travel.length > 0 && missing.length === 0;

  const worst = cities ? worstFirst(cities)[0] : undefined;
  const update = (id: string, patch: Partial<JourneyLeg>) => setSteps((all) => all.map((s) => (s.id === id ? ({ ...s, ...patch } as JourneyLeg) : s)));

  const trips = splitTrips(steps);
  const chip = (s: JourneyLeg, compact: boolean) => {
    const miss = missing.find((m) => m.legId === s.id);
    const open = editing === s.id;
    const timed = (s.kind === "train" || s.kind === "flight") && !!s.scheduledDep;
    const sub = (s.kind === "train" || s.kind === "flight") && (
      <span className="chip-sub">
        {t("fromTo", { from: placeName(s, "from", lang) || t("unknownPlace"), to: placeName(s, "to", lang) || t("unknownPlace") })}
        {!s.scheduledDep && s.date && (
          <>
            <br />
            {dayText(`${s.date}T12:00:00+05:30`, lang)}
          </>
        )}
        {s.scheduledDep && (
          <>
            <br />
            {dayText(s.scheduledDep, lang)}
            {", "}
            {s.scheduledArr
              ? t("depArr", { dep: clockText(s.scheduledDep, lang), arr: clockText(s.scheduledArr, lang) })
              : t("depOnly", { dep: clockText(s.scheduledDep, lang) })}
          </>
        )}
      </span>
    );
    return (
      <li key={s.id} className={`chip chip-${s.kind}${miss ? " chip-missing" : ""}${compact ? " chip-line" : ""}${open ? " chip-open" : ""}`}>
        <div className="chip-main">
          <span className="chip-icon" aria-hidden="true">
            {s.kind === "train" ? <TrainIcon /> : s.kind === "flight" ? <PlaneIcon /> : <RoadIcon />}
          </span>
          {compact ? (
            // One line per leg: number, route, departure. Everything else opens with Change.
            <button
              type="button"
              className="chip-row"
              aria-expanded={open}
              aria-label={`${stepTitle(s, t, lang, steps)}${s.kind === "train" || s.kind === "flight" ? `, ${t("fromTo", { from: placeName(s, "from", lang), to: placeName(s, "to", lang) })}` : ""}${timed ? `, ${clockText((s as { scheduledDep: string }).scheduledDep, lang)}` : ""}`}
              onClick={() => setEditing(open ? null : s.id)}>
              <span className="chip-title">{s.kind === "train" || s.kind === "flight" ? s.number || "?" : stepTitle(s, t, lang, steps)}</span>
              {(s.kind === "train" || s.kind === "flight") && (
                <span className="chip-route">
                  {t("fromTo", { from: boardName(placeName(s, "from", lang)) || t("unknownPlace"), to: boardName(placeName(s, "to", lang)) || t("unknownPlace") })}
                </span>
              )}
              {timed && <span className="chip-time time">{clockText((s as { scheduledDep: string }).scheduledDep, lang)}</span>}
              <ChevronIcon open={open} />
            </button>
          ) : (
            <div className="chip-text">
              <span className="chip-title">{stepTitle(s, t, lang, steps)}</span>
              {sub}
            </div>
          )}
          {!compact && (
            <button
              type="button"
              className="chip-edit"
              aria-label={`${open ? t("editDone") : t("edit")}: ${stepTitle(s, t, lang, steps)}`}
              aria-expanded={open}
              onClick={() => setEditing(open ? null : s.id)}>
              {open ? t("editDone") : t("edit")}
            </button>
          )}
        </div>
        {compact && open && sub && <p className="chip-detail">{sub}</p>}
        {notesFor(s).map((n, i) => (
          <p key={i} className="chip-note">
            {n}
          </p>
        ))}
        {miss && (
          <p className="chip-miss">
            {t("missing")}:{" "}
            {miss.fields
              .filter((f) => !filled(s, f))
              .map((f) => t(FIELD_KEY[f] ?? "fieldNumber"))
              .join(", ")}
          </p>
        )}
        {open && <StepEditor step={s} onChange={(p) => update(s.id, p)} onRemove={() => setSteps((all) => all.filter((x) => x.id !== s.id))} />}
      </li>
    );
  };

  return (
    <main id="main" className="v2-start" tabIndex={-1}>
      <div className="stage-wrap start-stage">
        <Lamps
          visibilityM={worst?.visibilityM ?? null}
          variant="station"
          board={worst ? { en: worst.airport.city, hi: place(worst.airport.city, "hi") } : undefined}
          className="stage"
        />
        {worst && (
          <p className="caption">
            <span className="cap-place">{t("capNow", { place: place(worst.airport.city, lang) })}</span>
            <span className="cap-vis time">{vis(worst.visibilityM!, lang)}</span>
            <span className="cap-meta">
              <Tag label={labelOf(worst)} />
            </span>
          </p>
        )}
      </div>
      <header className="start-head">
        <h1 className="start-title">{t("startTitle")}</h1>
        <p className="start-sub">{t("startSub")}</p>
      </header>

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) run("text", reader.text(text.trim()));
        }}
      >
        <label htmlFor={`${ids}-in`} className="sr-only">
          {t("inputLabel")}
        </label>
        <textarea
          id={`${ids}-in`}
          className="composer-text"
          rows={3}
          value={text}
          placeholder={t("inputPlaceholder")}
          aria-describedby={`${ids}-hint`}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) (e.currentTarget.form as HTMLFormElement).requestSubmit();
          }}
        />
        <p id={`${ids}-hint`} className="sr-only">
          {t("inputHint")}
        </p>
        <div className="composer-tools">
          <button type="button" className="tool-pill" onClick={() => fileRef.current?.click()}>
            <CameraIcon />
            <span>{t("upload")}</span>
          </button>
          <input
            ref={fileRef}
            type="file"
            accept="image/*,application/pdf"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) run("file", reader.file(f));
              e.target.value = "";
            }}
          />
          <button
            type="button"
            className={`tool-pill mic${listening ? " on" : ""}`}
            aria-pressed={listening}
            onPointerDown={(e) => {
              e.preventDefault();
              startRec();
            }}
            onPointerUp={stopRec}
            onPointerLeave={() => holding.current && stopRec()}
            onPointerCancel={stopRec}
            onBlur={() => holding.current && stopRec()}
            onKeyDown={(e) => {
              if ((e.key === " " || e.key === "Enter") && !e.repeat && !listening) {
                e.preventDefault();
                startRec();
              }
            }}
            onKeyUp={(e) => (e.key === " " || e.key === "Enter") && stopRec()}
          >
            <MicIcon />
            <span>{listening ? t("speaking") : t("speak")}</span>
          </button>
          <button type="submit" className="read-btn" disabled={!text.trim() || status.s === "reading"}>
            {status.s === "reading" && status.via === "text" ? t("reading") : t("read")}
          </button>
        </div>
        {noMic && <p className="composer-note">{t("speakNoMic")}</p>}
        {status.s === "reading" && status.via !== "text" && (
          <p className="composer-note" role="status">
            {t("reading")}
          </p>
        )}
        {status.s === "idle" && (
          <button
            type="button"
            className="textbtn sample-link"
            onClick={() => {
              take(onSample(), true);
            }}
          >
            {t("sampleBtn")}
          </button>
        )}
      </form>

      {status.s === "failed" && (
        <section className="read-fail" role="alert">
          <h2>{status.via === "file" ? t("fileFailed") : status.via === "voice" ? t("voiceFailed") : t("textFailed")}</h2>
          <p>{t("failedSub")}</p>
        </section>
      )}

      {r && (
        <section className="understood" aria-labelledby="understood" >
          {r.legs.length === 0 || missing.length > 0 ? (
            <div className="read-partial">
              <h2 id="understood" tabIndex={-1}>
                {r.legs.length === 0 ? t("noneTitle") : t("partialTitle")}
              </h2>
              <p>{r.legs.length === 0 ? t("noneSub") : t("partialSub")}</p>
              {r.recognisedText && (
                <figure className="heard">
                  <figcaption>{t("heard")}</figcaption>
                  <blockquote lang={/[\u0900-\u097F]/.test(r.recognisedText) ? "hi" : undefined}>{r.recognisedText}</blockquote>
                </figure>
              )}
            </div>
          ) : (
            <h2 id="understood" tabIndex={-1} className="understood-title">
              {sample ? t("understoodSample") : lowConfidence ? t("understoodCheck") : t("understood")}
            </h2>
          )}

          {trips.length > 1 && (
            <p className="plan-sub">{t("planSub", { trips: trips.length, legs: travel.length })}</p>
          )}
          {trips.length > 1 ? (
            trips.map((trip, i) => {
              const at = tripStartIso(trip);
              return (
                <section key={trip[0].id} className="plan-trip" aria-labelledby={`${ids}-trip${i}`}>
                  <h3 id={`${ids}-trip${i}`} className="plan-trip-h">
                    {at ? t("tripHead", { n: i + 1, day: dayText(at, lang) }) : t("tripHead", { n: i + 1, day: "" }).replace(/,\s*$/, "")}
                  </h3>
                  <ol className="chips chips-compact">{trip.map((s) => chip(s, true))}</ol>
                </section>
              );
            })
          ) : (
            <ol className="chips">{steps.map((s) => chip(s, false))}</ol>
          )}

          {looseNotes.length > 0 && (
            <ul className="read-notes">
              {looseNotes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          )}
          <p className="discarded">
            <ShieldIcon />
            {discardedCount > 0 ? t("discarded") : t("discardedNone")}
          </p>
        </section>
      )}

      {r && travel.length > 0 && (
        <section className="start-extra">
          {!hasAppointment && (
          <div className="must-be">
            <label htmlFor={`${ids}-place`}>{t("mustBe")}</label>
            <div className="must-row">
              <input id={`${ids}-place`} className="field-in" value={mustPlace} placeholder={t("mustBePlace")} onChange={(e) => setMustPlace(e.target.value)} />
              <label htmlFor={`${ids}-by`} className="must-by">
                {t("by")}
              </label>
              <input id={`${ids}-by`} className="field-in time" type="time" value={mustBy} onChange={(e) => setMustBy(e.target.value)} />
            </div>
          </div>
          )}
          <div className="home-min">
            <span id={`${ids}-hm`}>{t("homeMinutes")}</span>
            <div className="stepper" role="group" aria-labelledby={`${ids}-hm`}>
              <button type="button" aria-label={t("less")} onClick={() => setHomeMin((m) => Math.max(5, m - 5))}>
                −
              </button>
              <output aria-live="polite" className="time">
                {t("minutes", { n: homeMin })}
              </output>
              <button type="button" aria-label={t("more")} onClick={() => setHomeMin((m) => Math.min(240, m + 5))}>
                +
              </button>
            </div>
          </div>
        </section>
      )}

      {r && (
        <div className="start-go">
          <button
            type="button"
            className="board"
            disabled={!ready}
            onClick={() => onGo({ legs: steps, homeMinutes: homeMin, mustBe: !hasAppointment && mustPlace && mustBy ? { place: mustPlace, by: mustBy } : null, sample })}
          >
            <span className="label">{ready ? t("go") : t("goMissing")}</span>
          </button>
        </div>
      )}
      {!r && cities && <TonightStrip list={cities} />}
      <p className="privacy-line">{t("privacyLine")}</p>
    </main>
  );
}

const FIELD_KEY: Record<string, keyof typeof v2Strings.en> = {
  to: "fieldTo",
  from: "fieldFrom",
  scheduledDep: "fieldScheduledDep",
  time: "fieldScheduledDep",
  scheduledArr: "fieldScheduledArr",
  date: "fieldDate",
  number: "fieldNumber",
  by: "fieldScheduledArr",
};

function filled(s: JourneyLeg | undefined, f: string): boolean {
  if (!s) return true;
  const v = (s as unknown as Record<string, unknown>)[f === "time" ? "scheduledDep" : f];
  return v !== undefined && v !== null && v !== "";
}

function stepTitle(s: JourneyLeg, t: ReturnType<typeof usePageT<typeof v2Strings.en>>, lang: "en" | "hi", legs: JourneyLeg[]): string {
  if (s.kind === "train") return t("stepTrain", { number: s.number || "?" });
  if (s.kind === "flight") return t("stepFlight", { number: s.number || "?" });
  if (s.kind === "ground") return t("stepGround", { min: s.minutes, place: place(s.note, lang) });
  return t("stepAppointment", { place: placeLabel(s.place, legs, lang), time: clockText(s.by, lang) });
}

function StepEditor({ step, onChange, onRemove }: { step: JourneyLeg; onChange: (p: Partial<JourneyLeg>) => void; onRemove: () => void }) {
  const t = usePageT(v2Strings);
  const id = useId();
  if (step.kind === "appointment")
    return (
      <div className="step-edit">
        <label htmlFor={`${id}-p`}>{t("mustBe")}</label>
        <input id={`${id}-p`} className="field-in" value={step.place} onChange={(e) => onChange({ place: e.target.value })} />
        <label htmlFor={`${id}-b`}>{t("by")}</label>
        <input
          id={`${id}-b`}
          className="field-in time"
          type="time"
          value={step.by.slice(11, 16)}
          onChange={(e) => e.target.value && onChange({ by: `${step.by.slice(0, 10)}T${e.target.value}:00+05:30` })}
        />
        <button type="button" className="textbtn remove" onClick={onRemove}>
          {t("remove")}
        </button>
      </div>
    );
  if (step.kind !== "train" && step.kind !== "flight") return null;
  const timeOf = (iso?: string) => (iso ? iso.slice(11, 16) : "");
  const date = step.date || new Date(Date.now() + 5.5 * 3600_000 + 86_400_000).toISOString().slice(0, 10);
  const nextDay = (d: string) => new Date(Date.parse(`${d}T12:00:00+05:30`) + 86_400_000).toISOString().slice(0, 10);
  // An arrival earlier in the clock than the departure is the next day (an overnight train).
  const arrIso = (dep: string | undefined, hhmm: string) => {
    const same = `${(dep ?? `${date}T`).slice(0, 10)}T${hhmm}:00+05:30`;
    return dep && Date.parse(same) < Date.parse(dep) ? `${nextDay(dep.slice(0, 10))}T${hhmm}:00+05:30` : same;
  };
  const setTime = (key: "scheduledDep" | "scheduledArr", v: string) => {
    if (!v) return onChange({ [key]: undefined });
    if (key === "scheduledDep") {
      const dep = `${date}T${v}:00+05:30`;
      onChange({ scheduledDep: dep, ...(step.scheduledArr ? { scheduledArr: arrIso(dep, step.scheduledArr.slice(11, 16)) } : {}) });
    } else onChange({ scheduledArr: arrIso(step.scheduledDep, v) });
  };
  const setDate = (d: string) => {
    const dep = step.scheduledDep ? `${d}T${step.scheduledDep.slice(11, 16)}:00+05:30` : undefined;
    onChange({ date: d, scheduledDep: dep, scheduledArr: step.scheduledArr ? arrIso(dep ?? `${d}T00:00:00+05:30`, step.scheduledArr.slice(11, 16)) : undefined });
  };
  const named = step.kind === "train";
  return (
    <div className="step-edit">
      {named ? (
        <>
          <TrainField label={t("fixNumber")} number={step.number} onPick={(x) => onChange({ number: x.number })} />
          <StationField label={t("fixFrom")} name={step.fromName} code={step.from} onPick={(s) => onChange({ from: s.code, fromName: s.name, fromNameHi: s.nameHi })} />
          <StationField label={t("fixTo")} name={step.toName} code={step.to} onPick={(s) => onChange({ to: s.code, toName: s.name, toNameHi: s.nameHi })} />
        </>
      ) : (
        <>
          <label htmlFor={`${id}-f`}>{t("fixFrom")}</label>
          <input id={`${id}-f`} className="field-in" value={step.from} onChange={(e) => onChange({ from: e.target.value.toUpperCase() })} />
          <label htmlFor={`${id}-t`}>{t("fixTo")}</label>
          <input id={`${id}-t`} className="field-in" value={step.to} onChange={(e) => onChange({ to: e.target.value.toUpperCase() })} />
        </>
      )}
      <label htmlFor={`${id}-day`}>{t("fieldDate")}</label>
      <input id={`${id}-day`} className="field-in" type="date" value={date} onChange={(e) => e.target.value && setDate(e.target.value)} />
      <label htmlFor={`${id}-d`}>{t("fixDep")}</label>
      <input id={`${id}-d`} className="field-in time" type="time" value={timeOf(step.scheduledDep)} onChange={(e) => setTime("scheduledDep", e.target.value)} />
      <label htmlFor={`${id}-a`}>{t("fixArr")}</label>
      <input id={`${id}-a`} className="field-in time" type="time" value={timeOf(step.scheduledArr)} onChange={(e) => setTime("scheduledArr", e.target.value)} />
      <button type="button" className="textbtn remove" onClick={onRemove}>
        {t("remove")}
      </button>
    </div>
  );
}

const ic = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;
const CameraIcon = () => (
  <svg {...ic}>
    <path d="M4 8h3l2-3h6l2 3h3v11H4z" />
    <circle cx="12" cy="13" r="3.5" />
  </svg>
);
const MicIcon = () => (
  <svg {...ic}>
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" />
  </svg>
);
const RoadIcon = () => (
  <svg {...ic}>
    <path d="M8 3 5 21M16 3l3 18M12 4v3M12 10.5v3M12 17v3" />
  </svg>
);
const ShieldIcon = () => (
  <svg {...ic} className="ico-inline">
    <path d="M12 3 5 6v6c0 4.2 3 7.3 7 9 4-1.7 7-4.8 7-9V6z" />
    <path d="m9 12 2 2 4-4" />
  </svg>
);
const ChevronIcon = ({ open }: { open: boolean }) => (
  <svg {...ic} className={`chip-chev${open ? " up" : ""}`}>
    <path d="m6 9 6 6 6-6" />
  </svg>
);
