import { useId, useState } from "react";
import type { Leg, Origin, SourceRef } from "../api/types";
import { ApiError, api } from "../api/client";
import { useI18n } from "../i18n/i18n";
import { placeName } from "../mocks/places";
import { redactTicket } from "../lib/privacy";
import { addDays, formatIST, istDate, istIso } from "../lib/time";
import { ModeIcon } from "./Icons";
import { FreshnessBadge } from "./ui";

interface Props {
  initial: Leg[];
  transferMinutes?: number;
  onSubmit: (legs: Leg[], transferMinutes?: number) => void;
  busy?: boolean;
}

/** Add legs by pasting a ticket message or with a short form. */
export function TripEditor({ initial, transferMinutes, onSubmit, busy }: Props) {
  const { t } = useI18n();
  const [legs, setLegs] = useState<Leg[]>(initial);
  const [tab, setTab] = useState<"number" | "paste" | "form">("number");
  const [transfer, setTransfer] = useState<string>(transferMinutes ? String(transferMinutes) : "");
  const [prefill, setPrefill] = useState<Leg | null>(null);
  const id = useId();

  // Legs whose times the message did not contain go to the form, pre-filled, for the traveller to complete.
  const fromTicket = (parsed: Leg[]) => {
    const ok = parsed.filter(validTimes);
    const gaps = parsed.filter((l) => !validTimes(l));
    if (ok.length) add(ok);
    if (gaps.length) {
      setPrefill(gaps[0]);
      setTab("form");
    }
    return gaps.length > 0;
  };

  const add = (more: Leg[]) =>
    setLegs((cur) => [...cur, ...more.map((l, i) => ({ ...l, id: `${l.id}-${cur.length + i}-${Date.now() % 100000}` }))]);

  return (
    <section className="panel" aria-labelledby={`${id}-h`}>
      <div className="panel-head">
        <h2 id={`${id}-h`}>{t("addTitle")}</h2>
        <div className="seg" role="group" aria-label={t("addTitle")}>
          <button type="button" aria-pressed={tab === "number"} onClick={() => setTab("number")}>
            {t("numberTab")}
          </button>
          <button type="button" aria-pressed={tab === "paste"} onClick={() => setTab("paste")}>
            {t("pasteTab")}
          </button>
          <button type="button" aria-pressed={tab === "form"} onClick={() => setTab("form")}>
            {t("formTab")}
          </button>
        </div>
      </div>

      {tab === "number" ? (
        <FindByNumber
          onLeg={(l) => add([l])}
          onManual={(l) => {
            setPrefill(l);
            setTab("form");
          }}
        />
      ) : tab === "paste" ? (
        <PasteTicket onLegs={fromTicket} />
      ) : (
        <>
          {prefill && (
            <p className="small" role="status">
              {t("fillMissing")}
            </p>
          )}
          <LegForm
            key={prefill?.id ?? "blank"}
            prefill={prefill}
            onLeg={(l) => {
              add([l]);
              setPrefill(null);
            }}
          />
        </>
      )}

      {legs.length > 0 && (
        <>
          <ul className="legs mt-4">
            {legs.map((l, i) => (
              <li key={l.id} className="leg">
                <div className="leg-top">
                  <ModeIcon mode={l.mode} />
                  <strong className="num">{l.number}</strong>
                  <span className="num">
                    {l.from} {formatIST(l.scheduledDep)} → {l.to} {formatIST(l.scheduledArr)}
                  </span>
                  <span className="muted small num">{istDate(l.scheduledDep)}</span>
                  <button type="button" className="linkish small muted ml-auto" onClick={() => setLegs(legs.filter((x) => x.id !== l.id))}>
                    {t("removeLeg", { n: i + 1 })}
                  </button>
                </div>
              </li>
            ))}
          </ul>
          {legs.length > 1 && (
            <div className="field mt-3 narrow">
              <label htmlFor={`${id}-tr`}>{t("transferLabel")}</label>
              <input id={`${id}-tr`} inputMode="numeric" pattern="[0-9]*" value={transfer} onChange={(e) => setTransfer(e.target.value.replace(/\D/g, ""))} />
              <span className="small muted">{t("transferHint")}</span>
            </div>
          )}
          <div className="row mt-4">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onSubmit(legs, transfer ? Number(transfer) : undefined)}>
              {busy ? t("checking") : t("checkTrip")}
            </button>
          </div>
        </>
      )}
    </section>
  );
}

/** Type a flight or train number and a date; the leg fills itself from the schedule. */
function FindByNumber({ onLeg, onManual }: { onLeg: (l: Leg) => void; onManual: (l: Leg) => void }) {
  const { t, lang } = useI18n();
  const id = useId();
  const [mode, setMode] = useState<Leg["mode"]>("flight");
  const [number, setNumber] = useState("");
  const [date, setDate] = useState(() => istDate(Date.now() + 86_400_000));
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<{ legs: Leg[]; note?: string; source: SourceRef | null; origin: Origin } | "error" | "busy" | null>(null);
  const [added, setAdded] = useState<Set<string>>(new Set());

  const find = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!number.trim() || !date) return;
    setBusy(true);
    setRes(null);
    try {
      const r = await api.lookup({ mode, number: number.trim().toUpperCase(), date, from: from.trim().toUpperCase() || undefined, to: to.trim().toUpperCase() || undefined }, lang);
      setRes({ legs: r.data.legs, note: r.data.note, source: r.data.source, origin: r.origin });
    } catch (err) {
      setRes(err instanceof ApiError && err.status === 429 ? "busy" : "error");
    } finally {
      setBusy(false);
    }
  };
  const manualSeed = (): Leg => ({
    id: `m-${number.replace(/\W/g, "")}`,
    mode,
    number: number.trim().toUpperCase(),
    from: from.trim().toUpperCase(),
    to: to.trim().toUpperCase(),
    scheduledDep: "",
    scheduledArr: "",
  });

  return (
    <form onSubmit={find} noValidate className="stack-s">
      <div className="seg" role="group" aria-label={t("mode")}>
        <button type="button" aria-pressed={mode === "flight"} onClick={() => setMode("flight")}>
          {t("flight")}
        </button>
        <button type="button" aria-pressed={mode === "train"} onClick={() => setMode("train")}>
          {t("train")}
        </button>
      </div>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-n`}>{t("number")}</label>
          <input id={`${id}-n`} value={number} onChange={(e) => setNumber(e.target.value)} autoComplete="off" placeholder={mode === "train" ? "12230" : "AI 2803"} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-d`}>{t("date")}</label>
          <input id={`${id}-d`} type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </div>
        {mode === "train" && (
          <>
            <div className="field">
              <label htmlFor={`${id}-f`}>{t("fromCode")}</label>
              <input id={`${id}-f`} value={from} onChange={(e) => setFrom(e.target.value)} autoCapitalize="characters" autoComplete="off" placeholder="LKO" />
            </div>
            <div className="field">
              <label htmlFor={`${id}-t`}>{t("toCode")}</label>
              <input id={`${id}-t`} value={to} onChange={(e) => setTo(e.target.value)} autoCapitalize="characters" autoComplete="off" placeholder="NDLS" />
            </div>
          </>
        )}
      </div>
      <div className="row">
        <button type="submit" className="btn btn-ghost" disabled={busy || !number.trim()}>
          {busy ? t("finding") : t("findLeg")}
        </button>
      </div>
      <div role="status" className="stack-xs">
        {res === "busy" && <p className="err">{t("errorBusy")}</p>}
        {res === "error" && <p className="err">{t("lookupError")}</p>}
        {res && typeof res === "object" && res.legs.length === 0 && (
          <>
            <p>{res.note ?? t("lookupNone")}</p>
            <div className="row">
              <button type="button" className="btn btn-ghost btn-compact" onClick={() => onManual(manualSeed())}>
                {t("enterTimesMyself")}
              </button>
            </div>
          </>
        )}
        {res && typeof res === "object" && res.legs.length > 0 && (
          <>
            <ul className="legs">
              {res.legs.map((l) => (
                <li key={`${l.number}-${l.scheduledDep}`} className="leg">
                  <div className="leg-top">
                    <ModeIcon mode={l.mode} />
                    <strong className="num">{l.number}</strong>
                    {l.name && <span className="muted small">{l.name}</span>}
                    <span className="num">
                      {l.from} {formatIST(l.scheduledDep)} → {l.to} {formatIST(l.scheduledArr)}
                    </span>
                    <FreshnessBadge freshness={res.source?.freshness ?? "schedule"} source={res.source} origin={res.origin} />
                  </div>
                  <div className="row">
                    <button
                      type="button"
                      className="btn btn-ghost btn-compact"
                      disabled={added.has(l.scheduledDep + l.number)}
                      onClick={() => {
                        onLeg({ ...l, fromName: placeName(l.from), toName: placeName(l.to) });
                        setAdded((s) => new Set(s).add(l.scheduledDep + l.number));
                      }}
                    >
                      {added.has(l.scheduledDep + l.number) ? t("added") : t("addLeg")}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
            {res.note && <p className="small muted">{res.note}</p>}
          </>
        )}
      </div>
    </form>
  );
}

function validTimes(l: Leg): boolean {
  return !Number.isNaN(Date.parse(l.scheduledDep)) && !Number.isNaN(Date.parse(l.scheduledArr));
}

function PasteTicket({ onLegs }: { onLegs: (l: Leg[]) => boolean }) {
  const { t, lang } = useI18n();
  const id = useId();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "low" | "none" | "error"; notes: string[] } | null>(null);
  const [origin, setOrigin] = useState<Origin | null>(null);
  const read = async () => {
    if (!text.trim()) return;
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.parseTicket(redactTicket(text), lang);
      setOrigin(r.origin);
      if (r.data.legs.length === 0) setMsg({ kind: "none", notes: r.data.notes });
      else {
        const sentToForm = onLegs(r.data.legs);
        if (!sentToForm && (r.data.confidence === "low" || r.origin !== "api")) setMsg({ kind: "low", notes: r.data.notes });
        setText("");
      }
    } catch {
      setMsg({ kind: "error", notes: [] });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="stack-s">
      <div className="field">
        <label htmlFor={id}>{t("pasteLabel")}</label>
        <textarea id={id} value={text} placeholder={t("pastePlaceholder")} aria-describedby={`${id}-p`} onChange={(e) => setText(e.target.value)} />
        <p id={`${id}-p`} className="small muted">
          {t("pastePrivacy")}
        </p>
      </div>
      <div className="row">
        <button type="button" className="btn btn-ghost" onClick={read} disabled={busy || !text.trim()}>
          {busy ? t("reading") : t("readTicket")}
        </button>
      </div>
      {origin && origin !== "api" && (
        <p className="small muted" role="note">
          {t("parsedSample")}
        </p>
      )}
      {msg && (
        <div role="status" className={msg.kind === "low" ? "small" : "err"}>
          {msg.kind === "low" ? t("parsedLowConfidence") : msg.kind === "none" ? t("parsedNone") : t("errorGeneric")}
          {msg.notes.length > 0 && (
            <ul className="small muted bullets mt-1">
              {msg.notes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

function LegForm({ onLeg, prefill }: { onLeg: (l: Leg) => void; prefill?: Leg | null }) {
  const { t } = useI18n();
  const id = useId();
  const okT = (x?: string) => !!x && !Number.isNaN(Date.parse(x));
  const [mode, setMode] = useState<Leg["mode"]>(prefill?.mode ?? "train");
  const [number, setNumber] = useState(prefill?.number ?? "");
  const [from, setFrom] = useState(prefill?.from ?? "");
  const [to, setTo] = useState(prefill?.to ?? "");
  const [date, setDate] = useState(() =>
    okT(prefill?.scheduledDep) ? istDate(prefill!.scheduledDep) : okT(prefill?.scheduledArr) ? istDate(prefill!.scheduledArr) : istDate(Date.now() + 86_400_000),
  );
  const [dep, setDep] = useState(okT(prefill?.scheduledDep) ? formatIST(prefill!.scheduledDep) : "");
  const [arr, setArr] = useState(okT(prefill?.scheduledArr) ? formatIST(prefill!.scheduledArr) : "");
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  // Which required fields are empty; each one is marked invalid and linked to the error message.
  const empty = { n: !number.trim(), f: !from.trim(), t: !to.trim(), d: !date, dep: !dep, arr: !arr };
  const invalid = (k: keyof typeof empty) =>
    tried && empty[k] ? { "aria-invalid": true as const, "aria-describedby": `${id}-err` } : {};

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setTried(true);
    const firstEmpty = (Object.keys(empty) as (keyof typeof empty)[]).find((k) => empty[k]);
    if (firstEmpty) {
      setErr(t("formError"));
      document.getElementById(`${id}-${firstEmpty}`)?.focus();
      return;
    }
    setTried(false);
    const nextDay = arr < dep;
    const f = from.trim().toUpperCase();
    const tt = to.trim().toUpperCase();
    onLeg({
      id: `m-${number.replace(/\W/g, "")}`,
      mode,
      number: number.trim().toUpperCase(),
      from: f,
      to: tt,
      fromName: placeName(f),
      toName: placeName(tt),
      scheduledDep: istIso(date, dep),
      scheduledArr: istIso(nextDay ? addDays(date, 1) : date, arr),
    });
    setErr(null);
    setNote(nextDay ? t("arrBeforeDep") : null);
    setNumber("");
    setFrom(tt);
    setTo("");
    setDep("");
    setArr("");
  };

  return (
    <form onSubmit={submit} noValidate className="stack-s">
      <div className="seg" role="group" aria-label={t("mode")}>
        <button type="button" aria-pressed={mode === "train"} onClick={() => setMode("train")}>
          {t("train")}
        </button>
        <button type="button" aria-pressed={mode === "flight"} onClick={() => setMode("flight")}>
          {t("flight")}
        </button>
      </div>
      <div className="form-grid">
        <div className="field wide">
          <label htmlFor={`${id}-n`}>{t("number")}</label>
          <input id={`${id}-n`} {...invalid("n")} value={number} onChange={(e) => setNumber(e.target.value)} autoComplete="off" placeholder={mode === "train" ? "12230" : "6E 2135"} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-f`}>{t("fromCode")}</label>
          <input id={`${id}-f`} {...invalid("f")} value={from} onChange={(e) => setFrom(e.target.value)} autoCapitalize="characters" autoComplete="off" placeholder={mode === "train" ? "LKO" : "DEL"} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-t`}>{t("toCode")}</label>
          <input id={`${id}-t`} {...invalid("t")} value={to} onChange={(e) => setTo(e.target.value)} autoCapitalize="characters" autoComplete="off" placeholder={mode === "train" ? "NDLS" : "BLR"} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-d`}>{t("date")}</label>
          <input id={`${id}-d`} {...invalid("d")} type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-dep`}>{t("depTime")}</label>
          <input id={`${id}-dep`} {...invalid("dep")} type="time" value={dep} onChange={(e) => setDep(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-arr`}>{t("arrTime")}</label>
          <input id={`${id}-arr`} {...invalid("arr")} type="time" value={arr} onChange={(e) => setArr(e.target.value)} />
        </div>
      </div>
      {err && (
        <p id={`${id}-err`} className="err" role="alert">
          {err}
        </p>
      )}
      <p className="small muted" role="status">
        {note ?? ""}
      </p>
      <div className="row">
        <button type="submit" className="btn btn-ghost">
          {t("addLeg")}
        </button>
      </div>
    </form>
  );
}
