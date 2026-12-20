// Start: one place to give the trip in any form. What was understood comes back as editable steps, with what is
// missing and what personal details were thrown away, then the two numbers the answer needs from the traveller.
import { useId, useRef, useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { usePageT } from "../i18n/page";
import { v2Strings } from "../i18n/pages/v2";
import { v3RightsStrings } from "../i18n/pages/v3-rights";
import { v4Strings } from "../i18n/pages/v4";
import { StreamText } from "../fx/motion";
import type { JourneyLeg, ParseResult } from "./types";
import type { AirportFog } from "../api/types";
import { FogLamps } from "./Tonight";
import { Tag } from "./ui";
import { StationField, TrainField } from "./Search";
import { Sheet } from "../components/Sheet";
import { BoardRow } from "../v3/parts";
import { splitTrips, tripStartIso } from "./journey";
import { boardName, clockText, dayText, placeLabel, placeName } from "./ui";

/** Three plans to try, typed into the box as a person would; read by the live reader like any other text. */
const TRY = [
  { key: "tryTrain", text: "Train 12230 Moradabad to Lucknow tonight" },
  { key: "tryExam", text: "Train 12230 Moradabad to Lucknow tonight, exam in Lucknow by 10 am" },
  {
    key: "tryPlan",
    // The nine-day itinerary exactly as a traveller pasted it.
    text: "NORTH INDIA TRAVEL SCHEDULE (JAN 9 – JAN 17, 2027)\n\nSat, Jan 9 | Chennai → Agra (Flight)\n• 08:55 AM – 10:05 AM: IndiGo 6E 6815 (Chennai MAA → Bengaluru BLR)\n• 11:05 AM – 01:45 PM: IndiGo 6E 941 (Bengaluru BLR → Agra AGR)\n\nSat, Jan 9 – Sun, Jan 10 | Agra → Chandigarh (Train)\n• 07:10 PM (Jan 9) – 03:13 AM (Jan 10): Train 11905 Agra Cantt–Hoshiarpur Express (Agra Cantt AGC → Chandigarh CDG) (departs CDG at 03:30 AM)\n\nFri, Jan 15 | Ambala → Amritsar (Train)\n• 06:53 PM – 11:05 PM: Train 12013 Amritsar Shatabdi Express (Ambala Cantt UMB → Amritsar ASR)\n\nSun, Jan 17 | Amritsar → Chennai (Flight)\n• 08:50 AM – 10:05 AM: IndiGo 6E 584 (Amritsar ATQ → New Delhi DEL)\n• 01:00 PM – 03:50 PM: IndiGo 6E 6115 (New Delhi DEL → Chennai MAA)",
  },
] as const;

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
  cities,
  last,
  onOpenLast,
}: {
  /** The saved trip's answer in a few words ("Leave by 6:55 am, Sat 9 Jan"), opening it again. */
  last?: string | null;
  onOpenLast?: () => void;
  cities: AirportFog[] | null;
  reader: Reader;
  initial?: { r: ParseResult; sample: boolean; homeMinutes?: number; mustBe?: StartInput["mustBe"] };
  onGo: (input: StartInput) => void;
  onSample: () => ParseResult;
}) {
  const t = usePageT(v2Strings);
  const { lang } = useI18n();
  const [text, setText] = useState("");
  const [dragging, setDragging] = useState(false);
  const [looksItin, setLooksItin] = useState(false);
  const [fileName, setFileName] = useState<string | null>(null);
  const t4 = usePageT(v4Strings);
  const [status, setStatus] = useState<Status>(initial ? { s: "done", r: initial.r, sample: initial.sample } : { s: "idle" });
  const [steps, setSteps] = useState<JourneyLeg[]>(initial?.r.legs ?? []);
  const [homeMin, setHomeMin] = useState(initial?.homeMinutes ?? 30);
  const [mustPlace, setMustPlace] = useState(initial?.mustBe?.place ?? "");
  const [mustBy, setMustBy] = useState(initial?.mustBe?.by ?? "");
  const [editing, setEditing] = useState<string | null>(null);
  const [find, setFind] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const ids = useId();

  const take = (r: ParseResult, sample = false) => {
    setStatus({ s: "done", r, sample });
    setSteps(r.legs);
    setEditing(null);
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

  const update = (id: string, patch: Partial<JourneyLeg>) => setSteps((all) => all.map((s) => (s.id === id ? ({ ...s, ...patch } as JourneyLeg) : s)));

  const trips = splitTrips(steps);
  const editLeg = steps.find((x) => x.id === editing) ?? null;
  const readRow = (x: JourneyLeg, withDay: boolean) => {
    const miss = missing.find((m) => m.legId === x.id);
    const missLine = miss && (
      <span className="br-miss">
        {t("missing")}:{" "}
        {miss.fields
          .filter((f) => !filled(x, f))
          .map((f) => t(FIELD_KEY[f] ?? "fieldNumber"))
          .join(", ")}
      </span>
    );
    if (x.kind === "train" || x.kind === "flight") {
      const note = notesFor(x)[0];
      return (
        <BoardRow
          key={x.id}
          dashed={!!miss}
          time={x.scheduledDep ? clockText(x.scheduledDep, lang) : "–"}
          day={!withDay ? undefined : x.scheduledDep ? dayText(x.scheduledDep, lang) : x.date ? dayText(`${x.date}T12:00:00+05:30`, lang) : undefined}
          number={x.number || "?"}
          kind={x.kind}
          route={t("fromTo", { from: boardName(placeName(x, "from", lang)) || t("unknownPlace"), to: boardName(placeName(x, "to", lang)) || t("unknownPlace") })}
          level={null}
          fact={missLine ?? (note ? <span>{note}</span> : x.scheduledDep && x.scheduledArr ? t("depArr", { dep: clockText(x.scheduledDep, lang), arr: clockText(x.scheduledArr, lang) }) : null)}
          onOpen={() => setEditing(x.id)}
          openLabel={`${t("edit")}: ${stepTitle(x, t, lang, steps)}`}
        />
      );
    }
    return (
      <li key={x.id} className="br-li br-point">
        <button type="button" className="br" onClick={() => setEditing(x.id)}>
          <span className="br-time time">{x.kind === "appointment" ? clockText(x.by, lang) : ""}</span>
          <span className="br-title">{stepTitle(x, t, lang, steps)}</span>
          {missLine && <span className="br-fact">{missLine}</span>}
        </button>
      </li>
    );
  };
  return (
    <main id="main" className="v2-start" tabIndex={-1}>
      <div className={r ? "fz-start-one" : "fz-start"}>
      <div className="fz-start-left">
      {!r && (
      <header className="start-head">
        <h1 className="start-title">
          <StreamText text={t("startTitle")} cap={700} step={90} />
        </h1>
        <p className="start-sub">{t("startSub")}</p>
      </header>
      )}

      {last && onOpenLast && !r && (
        <button type="button" className="last-trip" onClick={onOpenLast}>
          <span className="last-k">{t("lastTrip")}</span> <span className="last-v">{last}</span>
        </button>
      )}
      <form
        hidden={!!r}
        className={`composer${dragging ? " is-drop" : ""}`}
        onDragOver={(e) => {
          if (Array.from(e.dataTransfer.types).includes("Files")) {
            e.preventDefault();
            setDragging(true);
          }
        }}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
        }}
        onDrop={(e) => {
          const f = e.dataTransfer.files?.[0];
          setDragging(false);
          if (f) {
            e.preventDefault();
            setFileName(f.name);
            run("file", reader.file(f));
          }
        }}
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
          onChange={(e) => {
            setText(e.target.value);
            setLooksItin(itinLike(e.target.value));
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) (e.currentTarget.form as HTMLFormElement).requestSubmit();
          }}
        />
        {fileName && status.s === "reading" && (
          <p className="mt-2 inline-flex max-w-full items-center gap-2 rounded-control border border-rule bg-paper-2 px-3 py-1.5 text-sm font-semibold text-ink" aria-live="polite">
            <span className="size-2 shrink-0 animate-pulse rounded-full bg-calm motion-reduce:animate-none" aria-hidden="true" />
            <span className="truncate">{fileName}</span>
          </p>
        )}
        {dragging && (
          <p className="composer-drop" aria-live="polite">
            {t4("dropHere")}
          </p>
        )}
        {looksItin && !dragging && (
          <p className="composer-itin" aria-live="polite">
            {t4("pasteItin")}
          </p>
        )}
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
              if (f) {
                setFileName(f.name);
                run("file", reader.file(f));
              }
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
          <button type="button" className="tool-pill" onClick={() => setFind(true)}>
            <SearchIcon />
            <span>{t("findTrain")}</span>
          </button>
          <button type="submit" className={`read-btn board${status.s === "reading" ? " is-loading" : ""}`} disabled={!text.trim() && status.s !== "reading"}>
            {status.s === "reading" && status.via === "text" ? t("reading") : t("read")}
          </button>
        </div>
        {noMic && <p className="composer-note">{t("speakNoMic")}</p>}
        {status.s === "reading" && status.via !== "text" && (
          <p className="composer-note" role="status">
            {t("reading")}
          </p>
        )}
      </form>

      {status.s === "failed" && (
        <section className="read-fail" role="alert">
          <h2>{status.via === "file" ? t("fileFailed") : status.via === "voice" ? t("voiceFailed") : t("textFailed")}</h2>
          <p>{t("failedSub")}</p>
        </section>
      )}
      {!r && status.s !== "reading" && <RouteIntoFog />}
      </div>
      {!r && (
      <div className="fz-start-right">
      {/* Platform lamps receding into thicker fog: drawing only. */}
      <div className="hero-lamps" aria-hidden="true">
        {[0, 1, 2, 3].map((k) => (
          <span key={k} className="hl" style={{ ["--k" as string]: k }}>
            <span className="hl-glow" />
            <span className="hl-disc" />
            <span className="hl-post" />
          </span>
        ))}
        <span className="hl-fog" />
      </div>
      {status.s !== "reading" && (
        <section className="try" aria-labelledby={`${ids}-try`}>
          <h2 id={`${ids}-try`} className="v3-h">
            {t("tryOne")}
          </h2>
          <ul className="try-list">
            {TRY.map((x) => (
              <li key={x.key}>
                <button
                  type="button"
                  className="try-row"
                  onClick={() => {
                    setText(x.text);
                    setLooksItin(itinLike(x.text));
                    document.getElementById(`${ids}-in`)?.focus();
                  }}
                >
                  <span>{t(x.key)}</span> <Tag label="sample" />
                  <span className="try-peek" aria-hidden="true">
                    {x.text.replace(/\s+/g, " ").slice(0, 120)}
                    {x.text.length > 120 ? "…" : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {cities && <FogLamps list={cities} />}
      </div>
      )}
      </div>

      {r && (
        <section className="understood v3-understood" aria-labelledby="understood">
          <h2 id="understood" tabIndex={-1} className="understood-title">
            {r.legs.length === 0
              ? t("noneTitle")
              : trips.length > 1
                ? t("understoodTrips", { trips: trips.length, legs: travel.length })
                : travel.length === 1
                  ? t("understoodOneLeg")
                  : t("understoodLegs", { legs: travel.length })}
            {sample && (
              <>
                {" "}
                <Tag label="sample" />
              </>
            )}
          </h2>
          {(r.legs.length === 0 || missing.length > 0 || lowConfidence) && (
            <p className="understood-sub">{r.legs.length === 0 ? t("noneSub") : missing.length > 0 ? t("partialSub") : t("understoodCheck")}</p>
          )}
          {(r as ParseResult & { readBy?: string }).readBy === "text-model" && <p className="read-by">{t("readByModel")}</p>}
          <button type="button" className="textbtn read-again" onClick={() => setStatus({ s: "idle" })}>
            {t("readAgain")}
          </button>
          {r.recognisedText && (
            <figure className="heard">
              <figcaption>{t("heard")}</figcaption>
              <blockquote lang={/[\u0900-\u097F]/.test(r.recognisedText) ? "hi" : undefined}>{r.recognisedText}</blockquote>
            </figure>
          )}
          {trips.map((trip, i) => {
            const at = tripStartIso(trip);
            const missFirst = [...trip.filter((x) => missing.some((m) => m.legId === x.id)), ...trip.filter((x) => !missing.some((m) => m.legId === x.id))];
            return (
              <section key={trip[0].id} className="plan-trip" aria-labelledby={trips.length > 1 ? `${ids}-trip${i}` : undefined}>
                {trips.length > 1 && (
                  <h3 id={`${ids}-trip${i}`} className="plan-trip-h">
                    {at ? t("tripHead", { n: i + 1, day: dayText(at, lang) }) : t("tripHead", { n: i + 1, day: "" }).replace(/,\s*$/, "")}
                  </h3>
                )}
                <ol className="board-list">{missFirst.map((x, j) => readRow(x, j === 0 || trips.length === 1))}</ol>
              </section>
            );
          })}
          {looseNotes.length > 0 && (
            <ul className="read-notes">
              {looseNotes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          )}
        </section>
      )}

      {r && travel.length > 0 && (
        <section className="start-extra v3-extra">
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
        <p className="discarded">
          <ShieldIcon />
          {discardedCount > 0 ? t("discardedN", { n: discardedCount }) : t("discardedNone")}
        </p>
      )}

      {r && (
        <div className="actionbar start-bar">
          <button
            type="button"
            className="board"
            disabled={!ready}
            onClick={() => onGo({ legs: steps, homeMinutes: homeMin, mustBe: !hasAppointment && mustPlace && mustBy ? { place: mustPlace, by: mustBy } : null, sample })}
          >
            <span className="label">{ready ? t("go") : t("goMissing")}</span>
          </button>
          {steps.length > 0 && (
            <button type="button" className="tool" onClick={() => setEditing(missing[0]?.legId ?? steps[0].id)}>
              <PencilIcon />
              {t("edit")}
            </button>
          )}
        </div>
      )}

      <Sheet open={!!editLeg} title={editLeg ? stepTitle(editLeg, t, lang, steps) : ""} onClose={() => setEditing(null)}>
        {editLeg && (
          <StepEditor
            step={editLeg}
            onChange={(p) => update(editLeg.id, p)}
            onRemove={() => {
              setSteps((all) => all.filter((x) => x.id !== editLeg.id));
              setEditing(null);
            }}
          />
        )}
      </Sheet>
      <Sheet open={find} title={t("findTrain")} onClose={() => setFind(false)}>
        <TrainField
          label={t("fixNumber")}
          number=""
          onPick={(x) => {
            setText((cur) => `${cur.trim() ? `${cur.trim()}\n` : ""}Train ${x.number} `);
            setFind(false);
            setTimeout(() => document.getElementById(`${ids}-in`)?.focus(), 60);
          }}
        />
      </Sheet>
      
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
const ShieldIcon = () => (
  <svg {...ic} className="ico-inline">
    <path d="M12 3 5 6v6c0 4.2 3 7.3 7 9 4-1.7 7-4.8 7-9V6z" />
    <path d="m9 12 2 2 4-4" />
  </svg>
);
const SearchIcon = () => (
  <svg {...ic}>
    <circle cx="11" cy="11" r="6.5" />
    <path d="m16 16 4.5 4.5" />
  </svg>
);
const PencilIcon = () => (
  <svg {...ic}>
    <path d="M4 20h4L19.5 8.5a2.1 2.1 0 0 0-4-4L4 16z" />
  </svg>
);

/** How a trip is checked, drawn as a route running away into the fog: the near step sharp, the far one faint. */
function RouteIntoFog() {
  const tr = usePageT(v3RightsStrings);
  const steps = [tr("s1H"), tr("s2H"), tr("s3H"), tr("sSugH"), tr("sTalkH"), tr("s4H")];
  return (
    <ol className="fz-route" aria-label={tr("hStepsH")}>
      {steps.map((s, i) => (
        <li key={i} style={{ ["--i" as string]: i }}>
          <span className="fz-route-stop" aria-hidden="true" />
          <span className="fz-route-word">{s}</span>
        </li>
      ))}
    </ol>
  );
}

/** A pasted block that reads like a whole plan: several lines, and more than one train or flight number. */
function itinLike(x: string): boolean {
  const lines = x.split(/\n/).filter((l) => l.trim()).length;
  const numbers = x.match(/\b(?:[0-9]{5}|[A-Z0-9]{2}\s?[0-9]{3,4})\b/g) ?? [];
  return lines >= 3 && new Set(numbers).size >= 2;
}
