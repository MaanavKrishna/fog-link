// Copies the backend's saved responses into public/fixtures so the browser can fall back to them
// when the API does not answer. Request bodies and error samples are skipped. Safe to run when the
// folder does not exist.
import { copyFileSync, existsSync, mkdirSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const src = fileURLToPath(new URL("../../backend/fixtures", import.meta.url));
const dst = fileURLToPath(new URL("../public/fixtures", import.meta.url));
rmSync(dst, { recursive: true, force: true });
mkdirSync(dst, { recursive: true });
const names = existsSync(src)
  ? readdirSync(src).filter((f) => f.endsWith(".json") && !f.includes(".request.") && !f.startsWith("error"))
  : [];
for (const f of names) copyFileSync(join(src, f), join(dst, f));
writeFileSync(join(dst, "manifest.json"), JSON.stringify(names.map((f) => f.replace(/\.json$/, ""))));
console.log(`fixtures: ${names.length} copied`);
