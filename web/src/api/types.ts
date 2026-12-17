// Re-export the shared contract so the app has one import point. Never redefine these shapes here.
export type * from "@contracts/types";
import type { Leg, Lang, TripAssessment } from "@contracts/types";

export interface Health {
  ok: true;
  store: string;
  liveSources: Record<string, boolean>;
}

export interface TicketParseResult {
  legs: Leg[];
  confidence: "high" | "low";
  notes: string[];
  /** v1.1: fields the message did not contain; a missing time arrives as "". */
  missing?: { legId: string; fields: string[] }[];
}

export interface ExplainResult {
  text: string;
  generatedBy: "model" | "template";
}

export interface AssessRequest {
  legs: Leg[];
  transferMinutes?: number;
  /** v1.3 what-if: that leg arrives this many minutes after its schedule. */
  assumeDelayMinutes?: Record<string, number>;
}

export interface ExplainRequest {
  assessment: TripAssessment;
  lang: Lang;
}

/** Where a response came from. Only "api" can carry live data; the others are labelled in the interface. */
export type Origin = "api" | "fixture" | "sample";

export interface Sourced<T> {
  data: T;
  origin: Origin;
}
