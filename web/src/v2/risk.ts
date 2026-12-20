// What could go wrong: the risks the API ranks for a trip, the history of each train, and how much lateness a change
// can absorb. The API decides every level and count (plain code over recorded runs and fog records); this file only
// reads them and chooses how a count is drawn. Shapes follow the contract; fields not sent are left out of the view.
import type { Handover, JourneyAssessment, Label, LegEstimate, SourceRef, TrainAlternative, TripSummary } from "./types";

export type RiskLevel = "low" | "medium" | "high";
export type RiskKind = "cancellation" | "long-delay" | "tight-change" | "fog" | "flight-fog" | (string & {});

/** A count that says what is counted: "3 of 14 recorded runs", "3 in 10 mornings like this". */
export interface RiskCount {
  n: number;
  of: number;
  /** What is counted; drawn as words beside the number. */
  unit?: "runs" | "mornings" | "days" | (string & {});
}

export interface Risk {
  kind: RiskKind;
  level: RiskLevel;
  text: string;
  count?: RiskCount | null;
  legId?: string;
  handover?: { fromLegId: string; toLegId: string };
  label?: Label;
  source?: SourceRef | null;
}

export interface LegHistory {
  runs: number;
  onTimeRuns?: number | null;
  averageLateMinutes?: number | null;
  worstLateMinutes?: number | null;
  cancelledRuns?: number | null;
  /** Recorded runs the cancellations are counted over, when it differs from `runs`. */
  cancelledOf?: number | null;
  at?: string; // station the history is for
  text?: string;
  label?: Label;
  source?: SourceRef | null;
}

type Loose = Record<string, unknown>;
const obj = (x: unknown): Loose | null => (x && typeof x === "object" ? (x as Loose) : null);
const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
const LEVELS: RiskLevel[] = ["high", "medium", "low"];

function readCount(x: unknown): RiskCount | null {
  const c = obj(x);
  const n = num(c?.n);
  const of = num(c?.of);
  if (n === null || of === null || of <= 0 || n < 0 || n > of) return null;
  const unit = typeof c?.unit === "string" ? c.unit : typeof c?.what === "string" ? (c.what as string) : undefined;
  return { n: Math.round(n), of: Math.round(of), unit };
}

function readRisk(x: unknown): Risk | null {
  const r = obj(x);
  if (!r || typeof r.kind !== "string" || typeof r.text !== "string") return null;
  const level = LEVELS.includes(r.level as RiskLevel) ? (r.level as RiskLevel) : null;
  if (!level) return null;
  return {
    kind: r.kind,
    level,
    text: r.text,
    count: readCount(r.count),
    legId: typeof r.legId === "string" ? r.legId : undefined,
    handover: obj(r.handover) as Risk["handover"],
    label: typeof r.label === "string" ? (r.label as Label) : undefined,
    source: (obj(r.source) as SourceRef | null) ?? null,
  };
}

/** Ranked as the API sent them (most serious first); anything malformed is dropped. */
export function risksOf(holder: JourneyAssessment | TripSummary | null | undefined): Risk[] {
  const list = (holder as unknown as Loose | null)?.risks;
  return Array.isArray(list) ? list.map(readRisk).filter((r): r is Risk => !!r) : [];
}

/** The most serious level in a list, for a one-glance row; null when there are none. */
export function topLevel(risks: Risk[]): RiskLevel | null {
  for (const l of LEVELS) if (risks.some((r) => r.level === l)) return l;
  return null;
}

export function legHistory(est: LegEstimate | undefined): LegHistory | null {
  const h = obj((est as unknown as Loose | undefined)?.history);
  const runs = num(h?.runs);
  if (!h || runs === null || runs <= 0) return null;
  return {
    runs,
    onTimeRuns: num(h.onTimeRuns),
    averageLateMinutes: num(h.averageLateMinutes),
    worstLateMinutes: num(h.worstLateMinutes),
    cancelledRuns: num(h.cancelledRuns),
    cancelledOf: num(h.cancelledOf),
    at: typeof h.at === "string" ? h.at : undefined,
    text: typeof h.text === "string" ? h.text : undefined,
    label: typeof h.label === "string" ? (h.label as Label) : "history",
    source: (obj(h.source) as SourceRef | null) ?? null,
  };
}

/** "You miss this only if the train is more than N min late"; null when the API did not work it out. */
export function absorbMinutes(h: Handover): number | null {
  return num((h as unknown as Loose).absorbMinutes);
}

/** The API's own sentence for what a change can absorb, when it sends one. */
export function absorbText(h: Handover): string | null {
  const t = (h as unknown as Loose).absorbText;
  return typeof t === "string" && t ? t : null;
}

/** Later trains that would make a broken change work, when the API sends them. */
export function laterTrains(h: Handover): TrainAlternative[] {
  const l = (h as unknown as Loose).laterTrains ?? (h as unknown as Loose).alternatives;
  return Array.isArray(l) ? (l as TrainAlternative[]) : [];
}

/** How a count is drawn: ten dots for "N in 10", otherwise words with both numbers. Never a percent. */
export function countView(c: RiskCount): { kind: "dots"; n: number } | { kind: "words"; n: number; of: number } {
  return c.of === 10 ? { kind: "dots", n: c.n } : { kind: "words", n: c.n, of: c.of };
}
