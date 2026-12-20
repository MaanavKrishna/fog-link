// A better option, as the checker found it: a title, its legs on the journey line, why (with its recorded runs drawn),
// the trade-off, and the plain line that seats and fares were not checked. Used under "What to do" and in replies of
// the conversation. Nothing here books anything.
import { usePageT } from "../i18n/page";
import { v4Strings } from "../i18n/pages/v4";
import { PlaneIcon, TrainIcon } from "../components/Icons";
import type { Journey, Label, Lang } from "../v2/types";
import { clockText, dayText } from "../v2/ui";
import { DataLabel, RunTally } from "./parts";

export type OptionLeg = { mode?: string; number?: string; name?: string; from?: string; to?: string; depart?: string; arrive?: string; date?: string };
export type OptionCard = {
  kind?: string;
  title?: string;
  legs?: OptionLeg[];
  why?: string;
  evidence?: { onTimeRuns?: number; runs?: number; cancelledRuns?: number; runsChecked?: number; meanLateMinutes?: number };
  tradeoff?: string;
  label?: Label;
  variant?: Journey | unknown;
  forLegId?: string;
  better?: string[];
  worse?: string[];
  note?: string;
  forHandover?: { fromLegId: string; toLegId: string };
};

/** The plan with the option swapped in: the leg it is for replaced by the option's own legs. Code only; the
 *  server fills the timetable times when the plan is checked again. Null when the option is not a swap. */
export function swapJourney(j: Journey, o: OptionCard): Journey | null {
  const v = journeyOf(o.variant);
  if (v) return v;
  const ok = (o.legs ?? []).filter((l) => (l.mode === "train" || l.mode === "flight") && l.number && l.from && l.to && l.date);
  if (ok.length === 0 || ok.length !== (o.legs ?? []).length) return null;
  // The leg it replaces: the one it is for, or at a change the side whose route the option runs.
  const first = ok[0];
  const last = ok[ok.length - 1];
  const sides = o.forHandover ? [o.forHandover.fromLegId, o.forHandover.toLegId] : [];
  const target =
    o.forLegId ??
    sides.find((id) => {
      const l = j.legs.find((x) => x.id === id) as { from?: string; to?: string } | undefined;
      return l?.from === first.from && l?.to === last.to;
    });
  const i = target ? j.legs.findIndex((l) => l.id === target) : -1;
  if (i < 0) return null;
  const iso = (x?: string) => (x && /T\d\d:\d\d/.test(x) ? x : undefined);
  const legs = ok.map((l, k) => ({
    kind: l.mode as "train" | "flight",
    id: `${target}-opt${k + 1}`,
    number: l.number!,
    from: l.from!,
    to: l.to!,
    date: l.date!,
    ...(iso(l.depart) ? { scheduledDep: iso(l.depart) } : {}),
    ...(iso(l.arrive) ? { scheduledArr: iso(l.arrive) } : {}),
  }));
  return { ...j, legs: [...j.legs.slice(0, i), ...legs, ...j.legs.slice(i + 1)] };
}

/** The options the assessment carries, read loosely (the field arrives in a later API release). */
export function optionsOf(holder: unknown): { list: OptionCard[] | null; note: string | null } {
  const h = holder as { options?: unknown; optionsNote?: unknown } | null;
  const list = Array.isArray(h?.options) ? (h!.options as OptionCard[]).filter((o) => o && typeof o.title === "string") : null;
  return { list, note: typeof h?.optionsNote === "string" && h.optionsNote ? h.optionsNote : null };
}

/** A journey to check instead, when the option or reply carries one. */
export function journeyOf(x: unknown): Journey | null {
  const j = x as Journey | null;
  return j && Array.isArray(j.legs) && j.legs.length > 0 ? j : null;
}

export function OptionBlock({ o, apiLang, lang, onCheck }: { o: OptionCard; apiLang: Lang; lang: Lang; onCheck?: () => void }) {
  const t = usePageT(v4Strings);
  const ev = o.evidence ?? {};
  const side = (x: string) => {
    const k = `side_${x}` as keyof typeof v4Strings.en;
    return k in v4Strings.en ? t(k) : x;
  };
  return (
    <article className="opt">
      <h3 className="opt-title" lang={apiLang}>
        {o.title}
      </h3>
      {o.legs && o.legs.length > 0 && (
        <ol className="opt-legs">
          {o.legs.map((l, i) => (
            <li key={i} className="opt-leg">
              <span className="opt-icon" aria-hidden="true">
                {l.mode === "flight" ? <PlaneIcon /> : <TrainIcon />}
              </span>
              <span className="opt-num">{l.number}</span>
              <span className="opt-route" lang={apiLang}>
                {[l.from, l.to].filter(Boolean).join(" – ")}
                {l.name ? `, ${l.name}` : ""}
              </span>
              {l.depart && (
                <span className="opt-time time">
                  {clockText(l.depart, lang)}
                  {l.arrive ? ` – ${clockText(l.arrive, lang)}` : ""}
                  {l.date || l.depart ? `, ${dayText(l.depart, lang)}` : ""}
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
      {o.why && (
        <p className="opt-why" lang={apiLang}>
          {o.why}
        </p>
      )}
      {typeof ev.runsChecked === "number" && ev.runsChecked > 0 && typeof ev.cancelledRuns === "number" ? (
        <RunTally n={ev.cancelledRuns} of={ev.runsChecked} level={ev.cancelledRuns === 0 ? "low" : "medium"} words={t("optRuns", { n: ev.cancelledRuns, of: ev.runsChecked })} />
      ) : typeof ev.runs === "number" && ev.runs > 0 && typeof ev.onTimeRuns === "number" ? (
        <RunTally n={ev.runs - ev.onTimeRuns} of={ev.runs} level={ev.runs - ev.onTimeRuns > ev.runs / 3 ? "medium" : "low"} words={t("optRuns", { n: ev.runs - ev.onTimeRuns, of: ev.runs })} />
      ) : null}
      {typeof ev.meanLateMinutes === "number" && ev.meanLateMinutes > 0 && <p className="opt-late">{t("optLate", { min: Math.round(ev.meanLateMinutes) })}</p>}
      {o.tradeoff && (
        <p className="opt-trade" lang={apiLang}>
          {o.tradeoff}
        </p>
      )}
      {(o.better?.length || o.worse?.length) ? (
        <dl className="opt-sides">
          {o.better && o.better.length > 0 && (
            <div>
              <dt>{t("optBetter")}</dt>
              <dd>{o.better.map((x) => side(x)).join(", ")}</dd>
            </div>
          )}
          {o.worse && o.worse.length > 0 && (
            <div>
              <dt>{t("optWorse")}</dt>
              <dd>{o.worse.map((x) => side(x)).join(", ")}</dd>
            </div>
          )}
        </dl>
      ) : null}
      <p className="opt-seats">
        {t("optSeats")} {o.label && <DataLabel label={o.label} />}
      </p>
      {onCheck && (
        <button type="button" className="board opt-check" onClick={onCheck}>
          <span className="label">{t("optCheck")}</span>
        </button>
      )}
    </article>
  );
}
