import { useId, useState } from "react";
import type { Leg } from "../api/types";
import { api } from "../api/client";
import { useI18n } from "../i18n/i18n";
import { PLACE_NAMES } from "../mocks/places";
import { addDays, formatIST, istDate, istIso } from "../lib/time";
import { ModeIcon } from "./Icons";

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
  const [tab, setTab] = useState<"paste" | "form">("paste");
  const [transfer, setTransfer] = useState<string>(transferMinutes ? String(transferMinutes) : "");
  const id = useId();

  const add = (more: Leg[]) =>
    setLegs((cur) => [...cur, ...more.map((l, i) => ({ ...l, id: `${l.id}-${cur.length + i}-${Date.now() % 100000}` }))]);

  return (
    <section className="panel" aria-labelledby={`${id}-h`}>
      <div className="panel-head">
        <h2 id={`${id}-h`}>{t("addTitle")}</h2>
        <div className="seg" role="tablist" aria-label={t("addTitle")}>
          <button type="button" role="tab" aria-selected={tab === "paste"} onClick={() => setTab("paste")}>
            {t("pasteTab")}
          </button>
          <button type="button" role="tab" aria-selected={tab === "form"} onClick={() => setTab("form")}>
            {t("formTab")}
          </button>
        </div>
      </div>

      {tab === "paste" ? <PasteTicket onLegs={add} /> : <LegForm onLeg={(l) => add([l])} />}

      {legs.length > 0 && (
        <>
          <ul className="legs" style={{ marginTop: 16 }}>
            {legs.map((l, i) => (
              <li key={l.id} className="leg">
                <div className="leg-top">
                  <ModeIcon mode={l.mode} />
                  <strong className="num">{l.number}</strong>
                  <span className="num">
                    {l.from} {formatIST(l.scheduledDep)} → {l.to} {formatIST(l.scheduledArr)}
                  </span>
                  <span className="muted small num">{istDate(l.scheduledDep)}</span>
                  <button type="button" className="linkish small muted" style={{ marginLeft: "auto" }} onClick={() => setLegs(legs.filter((x) => x.id !== l.id))}>
                    {t("removeLeg", { n: i + 1 })}
                  </button>
                </div>
              </li>
            ))}
          </ul>
          {legs.length > 1 && (
            <div className="field" style={{ marginTop: 12, maxWidth: 360 }}>
              <label htmlFor={`${id}-tr`}>{t("transferLabel")}</label>
              <input id={`${id}-tr`} inputMode="numeric" pattern="[0-9]*" value={transfer} onChange={(e) => setTransfer(e.target.value.replace(/\D/g, ""))} />
              <span className="small muted">{t("transferHint")}</span>
            </div>
          )}
          <div className="row" style={{ marginTop: 14 }}>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onSubmit(legs, transfer ? Number(transfer) : undefined)}>
              {busy ? t("checking") : t("checkTrip")}
            </button>
          </div>
        </>
      )}
    </section>
  );
}

function PasteTicket({ onLegs }: { onLegs: (l: Leg[]) => void }) {
  const { t } = useI18n();
  const id = useId();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "low" | "none" | "error"; notes: string[] } | null>(null);
  const read = async () => {
    if (!text.trim()) return;
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.parseTicket(text);
      if (r.data.legs.length === 0) setMsg({ kind: "none", notes: r.data.notes });
      else {
        onLegs(r.data.legs);
        if (r.data.confidence === "low") setMsg({ kind: "low", notes: r.data.notes });
        setText("");
      }
    } catch {
      setMsg({ kind: "error", notes: [] });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div style={{ display: "grid", gap: 10 }}>
      <div className="field">
        <label htmlFor={id}>{t("pasteLabel")}</label>
        <textarea id={id} value={text} placeholder={t("pastePlaceholder")} onChange={(e) => setText(e.target.value)} />
      </div>
      <div className="row">
        <button type="button" className="btn btn-ghost" onClick={read} disabled={busy || !text.trim()}>
          {busy ? t("reading") : t("readTicket")}
        </button>
      </div>
      {msg && (
        <div role="status" className={msg.kind === "low" ? "small" : "err"}>
          {msg.kind === "low" ? t("parsedLowConfidence") : msg.kind === "none" ? t("parsedNone") : t("errorGeneric")}
          {msg.notes.length > 0 && (
            <ul className="small muted" style={{ margin: "4px 0 0", paddingLeft: 18 }}>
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

function LegForm({ onLeg }: { onLeg: (l: Leg) => void }) {
  const { t } = useI18n();
  const id = useId();
  const [mode, setMode] = useState<Leg["mode"]>("train");
  const [number, setNumber] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [date, setDate] = useState(() => istDate(Date.now() + 86_400_000));
  const [dep, setDep] = useState("");
  const [arr, setArr] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!number.trim() || !from.trim() || !to.trim() || !dep || !arr || !date) {
      setErr(t("formError"));
      return;
    }
    const nextDay = arr < dep;
    const f = from.trim().toUpperCase();
    const tt = to.trim().toUpperCase();
    onLeg({
      id: `m-${number.replace(/\W/g, "")}`,
      mode,
      number: number.trim().toUpperCase(),
      from: f,
      to: tt,
      fromName: PLACE_NAMES[f],
      toName: PLACE_NAMES[tt],
      scheduledDep: istIso(date, dep),
      scheduledArr: istIso(nextDay ? addDays(date, 1) : date, arr),
    });
    setErr(nextDay ? t("arrBeforeDep") : null);
    setNumber("");
    setFrom(tt);
    setTo("");
    setDep("");
    setArr("");
  };

  return (
    <form onSubmit={submit} noValidate style={{ display: "grid", gap: 10 }}>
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
          <input id={`${id}-n`} value={number} onChange={(e) => setNumber(e.target.value)} autoComplete="off" placeholder={mode === "train" ? "12230" : "6E 2135"} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-f`}>{t("fromCode")}</label>
          <input id={`${id}-f`} value={from} onChange={(e) => setFrom(e.target.value)} autoCapitalize="characters" autoComplete="off" placeholder={mode === "train" ? "LKO" : "DEL"} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-t`}>{t("toCode")}</label>
          <input id={`${id}-t`} value={to} onChange={(e) => setTo(e.target.value)} autoCapitalize="characters" autoComplete="off" placeholder={mode === "train" ? "NDLS" : "BLR"} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-d`}>{t("date")}</label>
          <input id={`${id}-d`} type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-dep`}>{t("depTime")}</label>
          <input id={`${id}-dep`} type="time" value={dep} onChange={(e) => setDep(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-arr`}>{t("arrTime")}</label>
          <input id={`${id}-arr`} type="time" value={arr} onChange={(e) => setArr(e.target.value)} />
        </div>
      </div>
      {err && (
        <p className="err" role="alert">
          {err}
        </p>
      )}
      <div className="row">
        <button type="submit" className="btn btn-ghost">
          {t("addLeg")}
        </button>
      </div>
    </form>
  );
}
