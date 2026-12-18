import { useId, useMemo, useState } from "react";
import type { AirportFog, ExampleTrip, Leg, Origin } from "../api/types";
import { api } from "../api/client";
import { dateLabel, place, useI18n } from "../i18n/i18n";
import { Lamps } from "../components/Lamps";
import { SourcesSheet } from "../components/TripSheets";
import { bandWord, fogAt, vis, when } from "../lib/answer";
import { redactTicket } from "../lib/privacy";
import { HOUR_MS, addDays, formatIST, istDate, istHour, istIso, toMs } from "../lib/time";
import type { SavedTrip } from "../lib/trip";
import { airportFor, placeName } from "../mocks/places";

/** "6E 842", "AI2803", "ix-1261": two letters or digits for the airline, then up to four digits. */
const FLIGHT = /^\s*([A-Za-z][A-Za-z0-9]|[0-9][A-Za-z])\s*-?\s*(\d{1,4})\s*$/;

type Busy = null | { key: "reading" } | { key: "lookingUp"; number: string };
type Problem = null | { key: "notFound"; number: string; date: string } | { key: "cantRead" | "serviceDown" | "busy" };

export function Landing({
  delhi,
  examples,
  onTrip,
  now,
}: {
  delhi: { fog: AirportFog[]; origin: Origin } | null | "error";
  examples: { list: ExampleTrip[]; origin: Origin } | null;
  onTrip: (trip: SavedTrip) => void;
  now: number;
}) {
  const { t, lang } = useI18n();
  const id = useId();
  const [text, setText] = useState("");
  const [day, setDay] = useState<"today" | "tomorrow">(istHour(now) >= 12 ? "tomorrow" : "today");
  const [busy, setBusy] = useState<Busy>(null);
  const [problem, setProblem] = useState<Problem>(null);
  const [missing, setMissing] = useState<{ legs: Leg[]; ids: string[] } | null>(null);
  const [sources, setSources] = useState(false);
  const flight = text.match(FLIGHT);

  // Tonight's real forecast for Delhi airport, at 7 in the morning: the proof that this is live.
  const live = useMemo(() => {
    if (!delhi || delhi === "error") return null;
    const del = delhi.fog.find((f) => f.airport.iata === "DEL");
    if (!del) return null;
    const today = istDate(now);
    let target = Date.parse(istIso(today, "07:00"));
    if (target <= now) target = Date.parse(istIso(addDays(today, 1), "07:00"));
    let at = fogAt([del], "DEL", target);
    let morning = true;
    if (!at || at.point.visibilityM === null) {
      // The forecast does not reach 7 am yet: show its thickest hour still ahead instead, named by its own time.
      const ahead = del.timeline
        .filter((p) => p.visibilityM !== null && Date.parse(p.time) + HOUR_MS > now)
        .sort((a, b) => (a.visibilityM as number) - (b.visibilityM as number))[0];
      if (ahead) {
        target = Math.max(now, Date.parse(ahead.time));
        at = { airport: del, point: ahead };
        morning = false;
      }
    }
    return {
      del,
      at,
      target,
      morning,
      day: (istDate(target) === today ? "liveDayToday" : "liveDayTomorrow") as "liveDayToday" | "liveDayTomorrow",
    };
  }, [delhi, Math.floor(now / HOUR_MS)]); // eslint-disable-line react-hooks/exhaustive-deps

  // The picture shows the hour the words name; with no forecast for it, the picture shows no reading either.
  const sceneVis = live?.at?.point.visibilityM ?? null;

  const finish = (legs: Leg[]) => {
    onTrip({ legs: [...legs].sort((a, b) => toMs(a.scheduledDep) - toMs(b.scheduledDep)) });
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setProblem(null);
    const raw = text.trim();
    if (!raw) {
      document.getElementById(`${id}-q`)?.focus();
      return;
    }
    try {
      if (flight) {
        const number = `${flight[1].toUpperCase()} ${flight[2]}`;
        const date = day === "today" ? istDate(now) : addDays(istDate(now), 1);
        setBusy({ key: "lookingUp", number });
        const r = await api.lookup({ mode: "flight", number, date }, lang);
        if (r.origin !== "api") {
          setProblem({ key: "serviceDown" });
          return;
        }
        const legs = r.data.legs.filter((l) => l.scheduledDep && l.scheduledArr);
        if (!r.data.found || legs.length === 0) {
          setProblem({ key: "notFound", number, date: dateLabel(date, lang) });
          return;
        }
        // A number that flies several sectors: keep the sector that touches Delhi, else the first.
        const pick = legs.find((l) => l.from === "DEL" || l.to === "DEL") ?? legs[0];
        finish([pick]);
        return;
      }
      setBusy({ key: "reading" });
      const r = await api.parseTicket(redactTicket(raw), lang);
      let legs = r.data.legs;
      if (legs.length === 0 || legs.some((l) => !l.from || !l.to || !l.number)) {
        setProblem({ key: "cantRead" });
        return;
      }
      // A flight found without times: fill it from the published schedule for the day after the leg before it.
      const gaps = new Set((r.data.missing ?? []).filter((m) => m.fields.some((f) => f === "scheduledDep" || f === "scheduledArr")).map((m) => m.legId));
      for (const l of legs) if (!l.scheduledDep || !l.scheduledArr) gaps.add(l.id);
      if (gaps.size) {
        legs = await Promise.all(
          legs.map(async (l, i) => {
            if (!gaps.has(l.id) || l.mode !== "flight") return l;
            const prev = legs[i - 1];
            const date = prev?.scheduledArr ? istDate(prev.scheduledArr) : addDays(istDate(now), 1);
            setBusy({ key: "lookingUp", number: l.number });
            try {
              const f = await api.lookup({ mode: "flight", number: l.number, date, from: l.from || undefined, to: l.to || undefined }, lang);
              const hit = f.data.legs.find((x) => x.scheduledDep && (!prev?.scheduledArr || toMs(x.scheduledDep) > toMs(prev.scheduledArr)));
              return hit ? { ...l, from: hit.from, to: hit.to, scheduledDep: hit.scheduledDep, scheduledArr: hit.scheduledArr, name: l.name ?? hit.name } : l;
            } catch {
              return l;
            }
          }),
        );
      }
      const still = legs.filter((l) => !l.scheduledDep || !l.scheduledArr).map((l) => l.id);
      if (still.length) {
        setMissing({ legs, ids: still });
        return;
      }
      finish(legs);
    } catch (err) {
      setProblem({ key: (err as { status?: number })?.status === 429 ? "busy" : "serviceDown" });
    } finally {
      setBusy(null);
    }
  };

  const fillTimes = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!missing) return;
    const fd = new FormData(e.currentTarget);
    const legs = missing.legs.map((l) => {
      if (!missing.ids.includes(l.id)) return l;
      const dep = String(fd.get(`${l.id}-dep`) ?? "");
      const arr = String(fd.get(`${l.id}-arr`) ?? "");
      return { ...l, scheduledDep: dep ? `${dep}:00+05:30` : l.scheduledDep, scheduledArr: arr ? `${arr}:00+05:30` : l.scheduledArr };
    });
    if (legs.some((l) => !l.scheduledDep || !l.scheduledArr || toMs(l.scheduledArr) < toMs(l.scheduledDep))) return;
    setMissing(null);
    finish(legs);
  };

  return (
    <div className="landing">
      <div className="stage-wrap">
        <Lamps visibilityM={sceneVis} variant="station" board={{ hi: "नई दिल्ली", en: "New Delhi" }} className="stage" />
        <section className="caption caption-live" aria-live="polite" aria-busy={delhi === null} aria-label={t("liveLabel")}>
          {delhi === null && <span className="cap-meta">{t("liveLoading")}</span>}
          {(delhi === "error" || (delhi && !live)) && <span className="cap-meta">{t("liveMissing")}</span>}
          {live && (
            <>
              <span className="cap-place">
                {live.morning ? t("liveWhere", { day: t(live.day), time: formatIST(live.target) }) : t("liveWhereLowest", { when: when(live.target, now, lang) })}
              </span>
              {live.at?.point.visibilityM != null && (
                <span className="cap-big">{t("liveVis", { vis: vis(live.at.point.visibilityM, lang), band: bandWord(live.at.point.band, lang) })}</span>
              )}
              {!live.morning && <span className="cap-meta">{t("liveWorstNote")}</span>}
              <span className="cap-meta">
                {live.del.visibilityM != null && live.del.observedAt ? `${t("liveNow", { vis: vis(live.del.visibilityM, lang), time: formatIST(live.del.observedAt) })} ` : ""}
                <button type="button" className="textbtn" onClick={() => setSources(true)}>
                  {t("liveForecastFrom")}
                </button>
              </span>
              {delhi && delhi !== "error" && delhi.origin !== "api" && <span className="cap-meta cap-flag">{delhi.origin === "sample" ? t("sampleData") : t("fixtureData")}</span>}
            </>
          )}
        </section>
      </div>
      <main id="main" className="landing-body" tabIndex={-1}>
        <section style={{ display: "grid", gap: "var(--s-5)" }}>
          <h1 className="hero-title">{t("heroTitle")}</h1>
          <p className="hero-sub">{t("heroSub")}</p>
          {missing ? (
            <form className="ask" onSubmit={fillTimes}>
              {missing.legs
                .filter((l) => missing.ids.includes(l.id))
                .map((l) => (
                  <fieldset key={l.id} className="times" style={{ border: 0, margin: 0 }}>
                    <legend style={{ padding: 0, fontWeight: 650 }}>{t("needTimes", { number: l.number || "?" })}</legend>
                    <div className="times-row">
                      <label>
                        {t("leaves")}
                        <input type="datetime-local" name={`${l.id}-dep`} required />
                      </label>
                      <label>
                        {t("arrives")}
                        <input type="datetime-local" name={`${l.id}-arr`} required />
                      </label>
                    </div>
                  </fieldset>
                ))}
              <button type="submit" className="board">
                {t("continue")}
              </button>
            </form>
          ) : (
            <form className="ask" onSubmit={submit} aria-busy={!!busy}>
              <label htmlFor={`${id}-q`} className="sr-only">
                {t("inputLabel")}
              </label>
              <div className="ask-row">
              <textarea
                  id={`${id}-q`}
                  className="ask-field"
                  rows={1}
                  value={text}
                  placeholder={t("inputPlaceholder")}
                  autoComplete="off"
                  spellCheck={false}
                  aria-describedby={`${id}-p ${id}-s`}
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !text.includes("\n")) {
                      e.preventDefault();
                      e.currentTarget.form?.requestSubmit();
                    }
                  }}
                />
                <button type="submit" className="board" disabled={!!busy}>
                {busy ? t(busy.key, busy.key === "lookingUp" ? { number: busy.number } : undefined) : t("submit")}
              </button>
              </div>
              {flight && (
                <div className="days" role="group" aria-label={t("whichDay")}>
                  <span aria-hidden="true">{t("whichDay")}</span>
                  {(["today", "tomorrow"] as const).map((d) => (
                    <button key={d} type="button" className="day" aria-pressed={day === d} onClick={() => setDay(d)}>
                      {t(d)}
                    </button>
                  ))}
                </div>
              )}
              <p id={`${id}-s`} role="status" className={problem ? "err" : "sr-only"}>
                {problem ? t(problem.key, problem.key === "notFound" ? { number: problem.number, date: problem.date } : undefined) : ""}
              </p>
              <p id={`${id}-p`} className="note">
                {t("privacyNote")}
              </p>
            </form>
          )}
        </section>

        <section className="examples" aria-labelledby={`${id}-ex`}>
          <h2 id={`${id}-ex`}>{t("tryLabel")}</h2>
          {examples === null && <p className="meta">…</p>}
          {examples?.list.map((ex) => (
            <button key={ex.id} type="button" className="example" onClick={() => onTrip({ legs: ex.legs, example: ex.id, illustrative: ex.illustrativeLegIds })}>
              <span className="route">{t(exampleKind(ex.legs))}</span>
              <span className="how">{route(ex.legs, lang)}</span>
              <span className="go" aria-hidden="true">{t("exampleGo")}</span>
            </button>
          ))}
        </section>

        <ul className="how-list">
          <li>{t("how1")}</li>
          <li>{t("how2")}</li>
          <li>{t("how3")}</li>
        </ul>

        <footer className="foot">
          <p>{t("disclaimer")}</p>
          <button type="button" className="textbtn" onClick={() => setSources(true)}>
            {t("sources")}
          </button>
        </footer>
      </main>
      <SourcesSheet
        open={sources}
        onClose={() => setSources(false)}
        sources={live ? [live.del.source] : []}
        origin={delhi && delhi !== "error" ? delhi.origin : "api"}
      />
    </div>
  );
}

/** "Lucknow → Delhi → Bengaluru": the cities a trip passes through, stations shown by their city. */
function route(legs: Leg[], lang: "en" | "hi"): string {
  const cities: string[] = [];
  const city = (code: string) => place(placeName(airportFor(code) ?? code) ?? code, lang);
  for (const c of [legs[0]?.from, ...legs.map((l) => l.to)]) {
    if (!c) continue;
    const n = city(c);
    if (cities[cities.length - 1] !== n) cities.push(n);
  }
  return cities.join(" → ");
}

function exampleKind(legs: Leg[]) {
  const modes = legs.map((l) => l.mode).join(",");
  if (modes === "train,flight") return "exTrainFlight" as const;
  if (modes === "flight,flight") return "exFlightFlight" as const;
  if (modes === "train,train") return "exTwoTrains" as const;
  return "exOther" as const;
}
