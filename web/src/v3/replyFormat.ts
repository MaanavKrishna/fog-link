// Gives a conversation reply its shape without changing a word: sentences become paragraphs, a parenthetical rule
// source becomes a small label under its paragraph, a list of trains ("18237 at 4:20 pm, 11077 at 5:25 pm") becomes
// rows, and a closing question stands on its own line. Anything that does not match stays a plain paragraph.

export type TrainRow = { number: string; join: string; time: string };
export type ReplyBlock =
  | { kind: "p"; text: string; source?: string }
  | { kind: "list"; lead: string; rows: TrainRow[]; tail: string; source?: string }
  | { kind: "q"; text: string };

// A source in brackets: it names rules, a regulator or a dated file.
const SOURCE = /\s*\(((?:[^()]|\([^()]*\))*(?:IRCTC|DGCA|rules|Rules|file dated|Civil Aviation)(?:[^()]|\([^()]*\))*)\)/;
// Train numbers with their times, in English ("18237 at 4:20 pm") and Hindi ("18237 (शाम 4:20)").
const ROW_EN = /\b(\d{5})\s+(at)\s+(\d{1,2}:\d{2}\s*[ap]m)/g;
const ROW_HI = /\b(\d{5})\s*\(()([^()]*\d{1,2}:\d{2}[^()]*)\)/g;

/** Splits text into sentences after ".", "?", "!" or "।", keeping each sentence's own punctuation. */
export function sentences(text: string): string[] {
  const out: string[] = [];
  let start = 0;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c !== "." && c !== "?" && c !== "!" && c !== "।") continue;
    // A full stop inside a number ("2.5") or before a lower-case word is not a sentence end.
    if (c === "." && /\d/.test(text[i - 1] ?? "") && /\d/.test(text[i + 1] ?? "")) continue;
    const next = text.slice(i + 1);
    if (next.length && !/^\s/.test(next)) continue;
    out.push(text.slice(start, i + 1).trim());
    start = i + 1;
  }
  const rest = text.slice(start).trim();
  if (rest) out.push(rest);
  return out.filter(Boolean);
}

function rowsIn(s: string): { lead: string; rows: TrainRow[]; tail: string } | null {
  for (const re of [ROW_EN, ROW_HI]) {
    const found = [...s.matchAll(re)];
    if (found.length < 3) continue;
    const first = found[0];
    const last = found[found.length - 1];
    const lead = s.slice(0, first.index).replace(/[\s,:]+$/, "");
    const tail = s.slice((last.index ?? 0) + last[0].length).replace(/^[\s,;]+/, "");
    // Only a clean list: between the rows there is nothing but commas and spaces.
    const between = found.slice(1).map((m, k) => s.slice((found[k].index ?? 0) + found[k][0].length, m.index));
    if (!between.every((b) => /^[\s,]*$/.test(b))) continue;
    return { lead, rows: found.map((m) => ({ number: m[1], join: m[2], time: m[3].trim() })), tail };
  }
  return null;
}

export function formatReply(text: string): ReplyBlock[] {
  const parts = sentences(text.trim());
  const blocks: ReplyBlock[] = [];
  parts.forEach((raw, i) => {
    let s = raw;
    let source: string | undefined;
    const m = s.match(SOURCE);
    if (m) {
      source = m[1].trim();
      s = (s.slice(0, m.index) + s.slice((m.index ?? 0) + m[0].length)).replace(/\s+([.।,;])/g, "$1").trim();
    }
    if (i === parts.length - 1 && /[?]$/.test(s) && parts.length > 1) return void blocks.push({ kind: "q", text: s });
    const list = rowsIn(s);
    if (list) return void blocks.push({ kind: "list", ...list, source });
    blocks.push({ kind: "p", text: s, source });
  });
  return blocks;
}

/** Every word of the reply, in order, from the blocks: used by the tests to prove nothing is dropped. */
export function wordsOf(blocks: ReplyBlock[]): string[] {
  const out: string[] = [];
  const add = (t: string) => out.push(...t.split(/[\s,;:()।.?]+/).filter(Boolean));
  for (const b of blocks) {
    if (b.kind === "list") {
      add(b.lead);
      for (const r of b.rows) add(`${r.number} ${r.join} ${r.time}`);
      add(b.tail);
    } else add(b.text);
    if (b.kind !== "q" && b.source) add(b.source);
  }
  return out;
}
