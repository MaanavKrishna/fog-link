import type { ExplainResult } from "../api/types";

export interface ShortExplain {
  lead: string;
  lines: string[];
  rest: string[];
}

/**
 * A plain-words explanation as a lead sentence, at most three short lines, and the rest for "show more".
 * Uses the API's own `lead` and `lines` when it sends them; otherwise splits its text by line.
 */
export function shorten(r: ExplainResult & { lead?: string; lines?: string[] }, maxLines = 3): ShortExplain {
  if (r.lead) {
    const lines = r.lines ?? [];
    return { lead: r.lead, lines: lines.slice(0, maxLines), rest: lines.slice(maxLines) };
  }
  const all = r.text
    .split(/\n+/)
    .map((l) => l.replace(/^\s*[-•]\s*/, "").trim())
    .filter(Boolean);
  // Section headings the template writes ("Connections:") carry no information on their own.
  const content = all.filter((l) => !/[:：]$/.test(l));
  const [lead = "", ...others] = content;
  return { lead, lines: others.slice(0, maxLines), rest: others.slice(maxLines) };
}
