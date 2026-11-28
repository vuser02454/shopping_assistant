// Offline evaluation helper (not shipped in the app): runs the production OCR once per screenshot and extracts the
// product name and price two ways from the SAME OCR lines:
//   existing: detect() — the current rules detector, unchanged;
//   ml:       the lines inside the ML element detector's PRODUCT_NAME / PRODUCT_PRICE boxes, with the price chosen by
//             the same moneyCandidates() scorer the rules detector uses.
// Usage: node scripts/eval-extraction.cjs <inputs.jsonl> <outputs.jsonl>
//   input rows: { page_id, image, name_box: [x0,y0,x1,y1] | null, price_box: [...] | null }
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");
const ocr = require("../src/ocr.cjs");
const { detect, moneyCandidates } = require("../src/detect.cjs");

const overlap = (a0, a1, b0, b1) => Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));

// A line belongs to a box when most of its height and some of its width fall inside it.
function linesIn(lines, box) {
  if (!box) return [];
  const [x0, y0, x1, y1] = box;
  return lines.filter((l) => l.confidence >= 55 && l.text.trim() &&
    overlap(l.top, l.top + l.height, y0, y1) >= 0.5 * l.height &&
    overlap(l.left ?? 0, (l.left ?? 0) + (l.width ?? 1e9), x0, x1) > 0);
}

function mlExtract(lines, row) {
  const nameLines = linesIn(lines, row.name_box);
  const name = nameLines.map((l) => l.text.trim()).join(" ").replace(/\s+/g, " ") || null;
  const money = moneyCandidates(linesIn(lines, row.price_box), null).sort((a, b) => b.score - a.score || a.top - b.top);
  return { name, price: money[0]?.value ?? null, currency: money[0]?.currency ?? null };
}

async function main() {
  const [input, output] = process.argv.slice(2);
  await ocr.init(path.join(__dirname, "..", "assets", "tesseract"));
  const out = fs.createWriteStream(output);
  const rl = readline.createInterface({ input: fs.createReadStream(input) });
  let n = 0;
  for await (const line of rl) {
    if (!line.trim()) continue;
    const row = JSON.parse(line);
    const t0 = Date.now();
    const lines = await ocr.readLines(fs.readFileSync(row.image));
    const ocrMs = Date.now() - t0;
    const t1 = Date.now();
    const rec = detect(lines);
    const existingMs = Date.now() - t1;
    const t2 = Date.now();
    const ml = mlExtract(lines, row);
    const mlMs = Date.now() - t2;
    out.write(JSON.stringify({
      page_id: row.page_id, ocr_ms: ocrMs,
      existing: { action: rec?.action ?? null, name: rec?.product?.name ?? null, price: rec?.product?.price ?? null,
                  currency: rec?.product?.currency ?? null, ms: existingMs },
      ml: { ...ml, ms: mlMs },
    }) + "\n");
    if (++n % 25 === 0) console.log(`${n} pages`);
  }
  out.end();
  await ocr.close();
  console.log(`done: ${n} pages`);
}

main().catch((e) => { console.error(e); process.exit(1); });
