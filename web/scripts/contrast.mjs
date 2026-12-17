// Measures WCAG 2 contrast ratios for the colour pairs the interface uses, from src/styles/tokens.css.
// Run: node scripts/contrast.mjs   (prints a Markdown table; exits 1 if a pair misses its target)
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../src/styles/tokens.css", import.meta.url), "utf8");
function block(sel) {
  const body = css.split(sel)[1].split("}")[0];
  const vars = {};
  for (const m of body.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})/g)) vars[m[1]] = m[2];
  return vars;
}
const root = block(":root {");
const themes = { light: { ...root, ...block('[data-theme="light"] {') }, dark: { ...root, ...block('[data-theme="dark"] {') } };

const lum = (hex) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const ratio = (a, b) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};

// [foreground, background, target, what]
const pairs = [
  ["ink", "bg", 4.5, "body text on page"],
  ["ink", "surface", 4.5, "body text on cards"],
  ["muted", "surface", 4.5, "secondary text on cards"],
  ["muted", "bg", 4.5, "secondary text on page"],
  ["muted", "surface-2", 4.5, "secondary text on inset"],
  ["bg", "ink", 4.5, "primary button label"],
  ["safe", "surface", 4.5, "Safe verdict word"],
  ["tight", "surface", 4.5, "Tight verdict word"],
  ["risky", "surface", 4.5, "Risky verdict word"],
  ["safe", "safe-soft", 4.5, "on-time state chip"],
  ["tight", "tight-soft", 4.5, "delayed state chip"],
  ["risky", "risky-soft", 4.5, "cancelled state chip"],
  ["lamp-ink", "lamp-soft", 4.5, "soon countdown"],
  ["on-lamp", "lamp", 4.5, "now chip and critical countdown"],
  ["focus", "surface", 3, "focus ring (non-text)"],
  ["fog-mist", "surface", 1.0, "mist band (also height-coded)"],
  ["fog-fog", "surface", 3, "fog band (non-text)"],
  ["fog-dense", "surface", 3, "dense fog band (non-text)"],
  ["lamp", "surface", 1.0, "now line (also labelled)"],
];

let fail = 0;
console.log("| Pair | Use | Light | Dark | Target |\n|---|---|---|---|---|");
for (const [fg, bg, target, what] of pairs) {
  const cells = ["light", "dark"].map((t) => {
    const r = ratio(themes[t][fg], themes[t][bg]);
    if (r < target) fail++;
    return `${r.toFixed(2)}${r < target ? " FAIL" : ""}`;
  });
  console.log(`| \`${fg}\` on \`${bg}\` | ${what} | ${cells[0]} | ${cells[1]} | ${target === 1 ? "none (not the only cue)" : `${target}:1`} |`);
}
process.exit(fail ? 1 : 0);
