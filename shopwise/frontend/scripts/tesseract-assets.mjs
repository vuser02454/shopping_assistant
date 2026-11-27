// Copies the Tesseract.js worker, WASM core and English language data into public/tesseract/
// so on-device text recognition never loads code from a CDN at runtime.
// The language file is downloaded once from jsDelivr (the package's default source) and cached.
import { copyFileSync, existsSync, mkdirSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = join(root, "public", "tesseract");
mkdirSync(out, { recursive: true });

copyFileSync(join(root, "node_modules/tesseract.js/dist/worker.min.js"), join(out, "worker.min.js"));
const core = join(root, "node_modules/tesseract.js-core");
for (const f of readdirSync(core)) if (/^tesseract-core.*\.(js|wasm)$/.test(f)) copyFileSync(join(core, f), join(out, f));

const lang = join(out, "eng.traineddata.gz");
if (!existsSync(lang)) {
  const url = "https://cdn.jsdelivr.net/npm/@tesseract.js-data/eng@1.0.0/4.0.0_best_int/eng.traineddata.gz";
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Download failed: ${res.status} ${url}`);
  writeFileSync(lang, Buffer.from(await res.arrayBuffer()));
}
console.log("Tesseract assets ready in public/tesseract/");
