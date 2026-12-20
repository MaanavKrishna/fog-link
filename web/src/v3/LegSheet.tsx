// The leg sheet, opened from a board row: now (only while the run is under way), times on a three-tick scale, its
// recorded runs as tallies, fog along it, a flight's fog and landing facts, what to do if it goes wrong, the source.
import { useState } from "react";
import { place, useI18n } from "../i18n/i18n";
import { Sheet } from "../components/Sheet";
import type { JourneyAssessment, Lang, RouteFogStop, TimeRange } from "../v2/types";
import { hasNews } from "../v2/RouteFog";
import { laterTrainsFor, legHistory, splitCaveat } from "../v2/risk";
import { clockText, dayText, placeName } from "../v2/ui";
import { vis } from "../lib/fogwords";
import { DataLabel, RunTally, TenDots, useT } from "./parts";
import type { Level } from "./model";

type T = ReturnType<typeof useT>;

export function LegSheet({ a, legId, onClose }: { a: JourneyAssessment; legId: string | null; onClose: () => void }) {
  const t = useT();
  const { lang } = useI18n();
  const leg = a.journey.legs.find((l) => l.id === legId);
  const est = a.legs.find((l) => l.legId === legId);
  const ok = !!leg && (leg.kind === "train" || leg.kind === "flight");
  const title = ok ? `${leg.number}${est?.name ? ` ${est.name}` : ""}` : "";
  return (
    <Sheet open={!!legId && ok} title={title} onClose={onClose}>
      {ok && leg && (leg.kind === "train" || leg.kind === "flight") && (
        <LegBody a={a} legId={leg.id} t={t} lang={lang} sub={`${t("fromTo", { from: placeName(leg, "from", lang), to: placeName(leg, "to", lang) })}, ${dayText(est?.depart?.likely ?? leg.scheduledDep ?? `${leg.date}T12:00:00+05:30`, lang)}`} />
      )}
    </Sheet>
  );
}

function LegBody({ a, legId, t, lang, sub }: { a: JourneyAssessment; legId: string; t: T; lang: Lang; sub: string }) {
  const apiLang = a.journey.lang;
  const leg = a.journey.legs.find((l) => l.id === legId)!;
  const est = a.legs.find((l) => l.legId === legId);
  const h = legHistory(est);
  const running = est && (est.state === "on-time" || est.state === "delayed" || est.state === "departed");
  const live = est?.inputs.find((i) => i.kind === "live-delay" && i.label === "live" && typeof i.minutes === "number");
  const stops = a.routeFog.filter((s) => s.legId === legId);
  const facts = est?.facts ?? [];
  const ifs = facts.filter((f) => f.kind === "if-it-happens");
  const flightFacts = facts.filter((f) => f.kind !== "if-it-happens");
  const later = laterTrainsFor(a, legId);
  const note = a.alternatives?.forLegId === legId ? a.alternatives.note : undefined;
  const check = a.recommendedMove.check?.legId === legId ? a.recommendedMove.check.text : undefined;
  const flightRisk = (a.risks ?? []).find((r) => r.legId === legId && r.kind === "flight-fog");
  const caveat = flightRisk ? splitCaveat(flightRisk).caveat : null;
  return (
    <div className="v3-sheet ls">
      <p className="ls-sub">{sub}</p>

      {running && (live || est?.currentStop || est?.platform) && (
        <section>
          <h3>{t("legNow")}</h3>
          <ul className="ls-list">
            {live && typeof live.minutes === "number" && (
              <li>
                {live.minutes > 0 ? t("rLateNow", { min: live.minutes }) : t("rOnTimeNow")} <DataLabel label="live" source={live.source?.label} />
              </li>
            )}
            {est?.currentStop && (
              <li>
                {t("rNowAt", { place: place(est.currentStop.name ?? est.currentStop.code, lang) })}
                {est.currentStop.at ? `, ${clockText(est.currentStop.at, lang)}` : ""} <DataLabel label={est.currentStop.label} />
              </li>
            )}
            {est?.platform && (
              <li>
                {t("rPlatform", { p: est.platform })} <DataLabel label="live" />
              </li>
            )}
          </ul>
        </section>
      )}

      {(est?.depart || est?.arrive) && (
        <section>
          <h3>{t("legTimes")}</h3>
          {est?.depart && <Scale label={t("tLeaves")} r={est.depart} lang={lang} />}
          {est?.arrive && <Scale label={t("tArrives")} r={est.arrive} lang={lang} />}
          {est?.inputs
            .filter((i) => i.reasonCode === "history-spread")
            .map((i, k) => (
              <p key={k} className="ls-spread">
                <span lang={apiLang}>{i.text}</span> <DataLabel label="estimate" source={i.source?.label} />
              </p>
            ))}
        </section>
      )}

      {h && (
        <section>
          <h3>{t("legRecordH")}</h3>
          <ul className="ls-list">
            {[h.departure, h.arrival].map((s) =>
              s ? (
                <li key={s.event}>
                  <RunTally
                    n={s.runs - s.onTimeRuns}
                    of={s.runs}
                    level={levelForLate(s.meanLateMinutes)}
                    words={s.runs <= 20 ? t("tally_runs", { n: s.runs - s.onTimeRuns, of: s.runs }) : t("tally_of", { of: s.runs })}
                    ends={[t("tally_late", { n: s.runs - s.onTimeRuns }), t("tally_ontime", { n: s.onTimeRuns })]}
                  />
                  <p lang={apiLang}>
                    {s.text} <DataLabel label="history" source={h.source?.label} />
                  </p>
                </li>
              ) : null,
            )}
            {h.reliability && (
              <li>
                {h.reliability.runsChecked > 0 && (
                  <RunTally n={h.reliability.cancelledRuns} of={h.reliability.runsChecked} level={h.reliability.cancelledRuns / h.reliability.runsChecked >= 0.15 ? "high" : h.reliability.cancelledRuns > 0 ? "medium" : "low"} words={t("tally_runs", { n: h.reliability.cancelledRuns, of: h.reliability.runsChecked })} />
                )}
                <p lang={apiLang}>
                  {h.reliability.text} <DataLabel label="history" />
                </p>
              </li>
            )}
            {h.notes.map((n, i) => (
              <li key={i} lang={apiLang}>
                {n}
              </li>
            ))}
          </ul>
        </section>
      )}

      {leg.kind === "train" && stops.length > 0 && <FogAlong stops={stops} t={t} lang={lang} />}

      {leg.kind === "flight" && (flightFacts.length > 0 || caveat) && (
        <section>
          <h3>{t("legFlightH")}</h3>
          <ul className="ls-list">
            {flightFacts.map((f, i) => (
              <li key={i}>
                {f.kind === "fog-odds" && <FactDots text={f.text} />}
                <span lang={apiLang}>{f.text}</span> <DataLabel label={f.label} source={f.source?.label} />
              </li>
            ))}
          </ul>
          {caveat && (
            <p className="v3-caveat" lang={apiLang}>
              {caveat}
            </p>
          )}
        </section>
      )}

      {(ifs.length > 0 || check || note || later.length > 0) && (
        <section>
          <h3>{t("lnkRights")}</h3>
          <ul className="ls-list">
            {check && <li lang={apiLang}>{check}</li>}
            {ifs.map((f, i) => (
              <li key={i} lang={apiLang}>
                {f.text.replace(/^(If it happens|अगर ऐसा हो):\s*/, "")}
              </li>
            ))}
            {later.map((x) => (
              <li key={x.number}>
                {t("rLaterRow", { number: x.name ? `${x.number} ${x.name}` : x.number, time: x.depart ? clockText(x.depart.likely, lang) : "?" })} <DataLabel label={x.label} />
                {x.history?.arrival && (
                  <span className="ls-hist" lang={apiLang}>
                    {x.history.arrival.text}
                  </span>
                )}
              </li>
            ))}
            {note && !check?.includes(note) && <li lang={apiLang}>{note}</li>}
          </ul>
          <a className="mv-rule" href="/rights/">
            {t("rule")}
          </a>
        </section>
      )}

      {(h?.source?.label || est?.source?.label) && (
        <p className="ls-src" lang="en">
          {h?.source?.label ?? est?.source?.label}
        </p>
      )}
    </div>
  );
}

const levelForLate = (mean: number): Level => (mean >= 60 ? "high" : mean >= 20 ? "medium" : "low");

/** Ten dots for a fog-odds fact when its sentence carries "N mornings in 10" (the count is the API's). */
function FactDots({ text }: { text: string }) {
  const m = /(\d+)\s+mornings?\s+in\s+10|10 में से (?:लगभग )?(\d+)/.exec(text);
  const n = m ? Number(m[1] ?? m[2]) : NaN;
  if (Number.isNaN(n) || n <= 0) return null;
  return (
    <span className="ls-dots">
      <TenDots n={n} />
    </span>
  );
}

/** Earliest, likely and latest on one short line with three ticks. */
function Scale({ label, r, lang }: { label: string; r: TimeRange; lang: Lang }) {
  const e = Date.parse(r.earliest);
  const l = Date.parse(r.latest);
  const k = Date.parse(r.likely);
  const pos = l > e ? Math.max(0, Math.min(100, ((k - e) / (l - e)) * 100)) : 50;
  const same = l <= e;
  return (
    <div className="scale">
      <span className="scale-label">{label}</span>
      {same ? (
        <span className="scale-one time">{clockText(r.likely, lang)}</span>
      ) : (
        <span className="scale-line" role="img" aria-label={`${clockText(r.earliest, lang)} – ${clockText(r.latest, lang)}, ${clockText(r.likely, lang)}`}>
          <span className="scale-e time" aria-hidden="true">
            {clockText(r.earliest, lang)}
          </span>
          <span className="scale-track" aria-hidden="true">
            <span className="scale-tick" style={{ left: 0 }} />
            <span className="scale-tick scale-likely" style={{ left: `${pos}%` }} />
            <span className="scale-tick" style={{ left: "100%" }} />
          </span>
          <span className="scale-l time" aria-hidden="true">
            {clockText(r.latest, lang)}
          </span>
        </span>
      )}
      <DataLabel label={r.label} />
    </div>
  );
}

/** The worst stop and hour with ten dots, then every stop on request; quiet stops fold under one line. */
function FogAlong({ stops, t, lang }: { stops: RouteFogStop[]; t: T; lang: Lang }) {
  const [all, setAll] = useState(false);
  const odds = (s: RouteFogStop) => (s.fogProbability && !s.fogProbability.supersededBy ? Math.round(s.fogProbability.probability * 10) : 0);
  const worst = [...stops].sort((x, y) => odds(y) - odds(x))[0];
  const news = stops.filter(hasNews);
  const quiet = stops.length - news.length;
  return (
    <section>
      <h3>{t("legFogH")}</h3>
      {worst && odds(worst) > 0 ? (
        <p>
          {place(worst.name ?? worst.code, lang)}
          {worst.passAt ? `, ${clockText(worst.passAt.likely, lang)}` : ""}
          <br />
          <TenDots n={odds(worst)} /> <DataLabel label={worst.fogProbability!.label} />
        </p>
      ) : (
        <p>{t("fogRare")}</p>
      )}
      {!all ? (
        <button type="button" className="textbtn" onClick={() => setAll(true)}>
          {t("legSeeStops")}
        </button>
      ) : (
        <ul className="ls-list">
          {news.map((s) => (
            <li key={s.code}>
              {place(s.name ?? s.code, lang)}
              {s.passAt ? `, ${clockText(s.passAt.likely, lang)}` : ""}: {stopWords(s, odds(s), t, lang)}
            </li>
          ))}
          {quiet > 0 && <li className="ls-quiet">{t("routeQuiet", { n: quiet })}</li>}
        </ul>
      )}
    </section>
  );
}

/** What a stop with something to report says: a reading below 1 km, else its odds, else that fog is rare. */
function stopWords(s: RouteFogStop, n: number, t: T, lang: Lang): string {
  const v = s.method === "live" ? s.live?.visibilityM : s.method === "forecast" ? s.forecast?.visibilityM : null;
  if (v != null && v < 1000) return vis(v, lang);
  if (n > 0) return n === 1 ? t("dots_word1") : t("dots_words", { n });
  return t("fogRare");
}
