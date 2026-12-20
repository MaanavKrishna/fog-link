// Measures WCAG 2 contrast ratios for the colour pairs the interface uses, from src/styles/tokens.css.
// Run: node scripts/contrast.mjs   (prints a Markdown table; exits 1 if a pair misses its target)
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../src/styles/tokens.css", import.meta.url), "utf8");
function block(start) {
  const body = css.slice(css.indexOf(start)).split("}")[0];
  const vars = {};
  for (const m of body.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})/g)) vars[m[1]] = m[2].toLowerCase();
  return vars;
}
const v = block(":root {");

const lum = (hex) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const ratio = (a, b) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};

// [foreground, background, target, what]. 3.0 = large text or graphics; 0 = a shape that always has its word beside it.
const pairs = [
  ["ink-c", "fog", 4.5, "text on the page"],
  ["slate", "fog", 4.5, "secondary text on the page"],
  ["ink-c", "mist", 4.5, "text on a frosted plane"],
  ["slate", "mist", 4.5, "secondary text on a frosted plane"],
  ["mist", "ink-c", 4.5, "text on the primary button"],
  ["steel", "fog", 0, "decorative lines only (meaningful marks use slate)"],
  ["red", "fog", 3.0, "High shape and red lamp"],
  ["green", "fog", 3.0, "Low shape"],
  ["sodium", "fog", 0, "Medium shape, always beside its word in Ink"],
];

let fail = false;
const rows = ["| Pair | Use | Ratio | Target |", "|---|---|---|---|"];
for (const [fg, bg, target, what] of pairs) {
  if (!v[fg] || !v[bg]) throw new Error(`missing token ${fg} or ${bg}`);
  const r = ratio(v[fg], v[bg]);
  if (r < target) fail = true;
  rows.push(`| ${fg} ${v[fg]} on ${bg} ${v[bg]} | ${what} | ${r.toFixed(2)} | ${target || "no target"}${r < target ? " FAIL" : ""} |`);
}
console.log(rows.join("\n"));
process.exit(fail ? 1 : 0);
