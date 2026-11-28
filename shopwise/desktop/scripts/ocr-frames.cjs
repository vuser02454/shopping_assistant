// Offline dataset helper (not shipped in the app): OCR a list of frame images with the same Tesseract.js engine and
// model the desktop assistant uses, in parallel workers. Used to draft AI annotations for the public Quick Commerce
// recordings (backend/ml/annotation/ai_draft.py); those drafts always need human review.
// Usage: node scripts/ocr-frames.cjs <list.tsv: frame_id<TAB>image_path> <out.jsonl> [workers=4]
//   out rows: { frame_id, lines: [{ text, confidence, bbox: [x0, y0, x1, y1] }] }  (pixels of the given image)
const fs = require("node:fs");
const path = require("node:path");
const { createScheduler, createWorker } = require("tesseract.js");

async function main() {
  const [list, out, n = "4"] = process.argv.slice(2);
  const rows = fs.readFileSync(list, "utf8").trim().split("\n").filter(Boolean).map((l) => l.split("\t"));
  const scheduler = createScheduler();
  const langPath = path.join(__dirname, "..", "assets", "tesseract");
  for (let i = 0; i < Number(n); i++) {
    scheduler.addWorker(await createWorker("eng", 1, { langPath, gzip: true, cacheMethod: "none" }));
  }
  const sink = fs.createWriteStream(out);
  let done = 0;
  await Promise.all(rows.map(async ([frameId, image]) => {
    const { data } = await scheduler.addJob("recognize", image, {}, { blocks: true });
    const lines = (data.blocks ?? []).flatMap((b) => b.paragraphs.flatMap((p) => p.lines.map((l) => ({
      text: l.text.trim(), confidence: Math.round(l.confidence), bbox: [l.bbox.x0, l.bbox.y0, l.bbox.x1, l.bbox.y1],
    })))).filter((l) => l.text);
    sink.write(JSON.stringify({ frame_id: Number(frameId), lines }) + "\n");
    if (++done % 100 === 0) console.log(`${done}/${rows.length}`);
  }));
  sink.end();
  await scheduler.terminate();
  console.log(`done ${rows.length}`);
}

main().catch((e) => { console.error(e); process.exit(1); });
