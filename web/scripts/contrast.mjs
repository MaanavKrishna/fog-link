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
const named = block(":root {");
const themes = {
  day: { ...named, ...block('[data-theme="light"] {') },
  night: { ...named, ...block('[data-theme="dark"] {') },
};

const lum = (hex) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const ratio = (a, b) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};

// [foreground, background, target, what]. 3.0 = large text (24px+, or 19px+ bold) or graphics only.
const pairs = [
  ["ink", "bg", 4.5, "text on the page"],
  ["ink-2", "bg", 4.5, "secondary text on the page"],
  ["ink", "bg-raised", 4.5, "text on a sheet or field"],
  ["ink-2", "bg-raised", 4.5, "secondary text on a sheet or field"],
  ["clear", "bg", 4.5, "Safe words and spare time"],
  ["tight-text", "bg", 4.5, "Tight words (small text)"],
  ["tight", "bg", 3.0, "Tight shape and large type"],
  ["miss", "bg", 4.5, "Likely-miss words"],
  ["on-board", "board", 4.5, "text on the Board-yellow action"],
  // Text over the scene sits where the scene has faded to the page colour; these are the worst cases
  // where the top of the answer overlaps the lightest (day) or darkest (night) part of the ground.
  ["ink", "ground-near", 4.5, "text over the near ground of the scene"],
  ["ink", "sky-low", 4.5, "text over the horizon (top bar)"],
  ["ink", "sky-top", 4.5, "text over the sky (top bar)"],
];

let fail = false;
const rows = ["| Theme | Pair | Use | Ratio | Target |", "|---|---|---|---|---|"];
for (const [theme, v] of Object.entries(themes)) {
  for (const [fg, bg, target, what] of pairs) {
    if (!v[fg] || !v[bg]) throw new Error(`missing token ${fg} or ${bg} in ${theme}`);
    const r = ratio(v[fg], v[bg]);
    if (r < target) fail = true;
    rows.push(`| ${theme} | ${fg} ${v[fg]} on ${bg} ${v[bg]} | ${what} | ${r.toFixed(2)} | ${target}${r < target ? " FAIL" : ""} |`);
  }
}
console.log(rows.join("\n"));
process.exit(fail ? 1 : 0);
