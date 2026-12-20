// What could go wrong: the risks the API ranks for a trip, the recorded runs of each train, and how late a change can
// let the arriving leg be. The API decides every level and count (plain code over recorded runs and fog records, with
// named thresholds); this file only reads them and chooses how a count is drawn.
import type { JourneyAssessment, LegEstimate, LegHistory, Risk, TrainAlternative, TripSummary } from "./types";

export type { Risk, LegHistory };
export type RiskLevel = Risk["level"];
const LEVELS: RiskLevel[] = ["high", "medium", "low"];

/** What a count counts: fog odds are mornings in 10, everything else is recorded runs. */
export function countUnit(r: Risk): "mornings" | "runs" {
  return r.kind === "fog" || r.kind === "flight-fog" ? "mornings" : "runs";
}

/** Ranked as the API sent them (most serious first); a risk with an unknown level is dropped. */
export function risksOf(holder: JourneyAssessment | TripSummary | null | undefined): Risk[] {
  const list = holder?.risks;
  return Array.isArray(list) ? list.filter((r) => LEVELS.includes(r.level) && typeof r.text === "string") : [];
}

/** The ones shown at once (anything not low, at most `max`), and the rest, folded. */
export function splitRisks(risks: Risk[], max = 3): { shown: Risk[]; folded: Risk[] } {
  // The API marks the items a page may collapse (`fold`); before it did, low ones were folded.
  const marked = risks.some((r) => typeof (r as Risk & { fold?: boolean }).fold === "boolean");
  const serious = risks.filter((r) => (marked ? !(r as Risk & { fold?: boolean }).fold : r.level !== "low"));
  const shown = (serious.length > 0 ? serious : risks).slice(0, max);
  return { shown, folded: risks.filter((r) => !shown.includes(r)) };
}

/** The most serious level in a list, for a one-glance row; null when there are none. */
export function topLevel(risks: Risk[]): RiskLevel | null {
  for (const l of LEVELS) if (risks.some((r) => r.level === l)) return l;
  return null;
}

export function legHistory(est: LegEstimate | undefined): LegHistory | null {
  const h = est?.history;
  return h && (h.departure || h.arrival || h.reliability || h.notes?.length) ? h : null;
}

/** Ten dots for "N in 10"; other counts are already said in the API's sentence. Never a percent. */
export function dotsFor(r: Risk): number | null {
  const c = r.count;
  if (!c || c.of !== 10 || c.n < 0 || c.n > 10) return null;
  return Math.round(c.n);
}

/** Later trains for a leg likely to fail (a missed change or a high cancellation risk), up to three. */
export function laterTrainsFor(a: JourneyAssessment, legId: string): TrainAlternative[] {
  const alt = a.alternatives;
  return alt && alt.forLegId === legId ? alt.trains.slice(0, 3) : [];
}

/** One line for a later trip whose items are all low, when the API sends it. */
export function riskSummaryOf(trip: TripSummary): string | null {
  const s = (trip as TripSummary & { riskSummary?: unknown }).riskSummary;
  return typeof s === "string" && s ? s : null;
}

/** Where the API's flight caveat starts inside a flight-fog sentence, in either language. */
const CAVEAT_START = ["This is not flight status.", "यह उड़ान की स्थिति नहीं है।"];

/** A flight risk's own sentence and the caveat the API appends to every flight risk, so the caveat is shown once. */
export function splitCaveat(r: Risk): { main: string; caveat: string | null } {
  if (r.kind !== "flight-fog") return { main: r.text, caveat: null };
  for (const m of CAVEAT_START) {
    const i = r.text.indexOf(m);
    if (i > 0) return { main: r.text.slice(0, i).trim(), caveat: r.text.slice(i).trim() };
  }
  return { main: r.text, caveat: null };
}
