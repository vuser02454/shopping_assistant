// On-device OCR with Tesseract.js (Node build). The English model ships with the app (assets/tesseract),
// so nothing is downloaded at runtime and screen images never leave the machine.
const { createWorker } = require("tesseract.js");
const { PNG } = require("pngjs");

let worker = null;

async function init(langPath) {
  if (!worker) worker = await createWorker("eng", 1, { langPath, gzip: true, cacheMethod: "none" });
  return worker;
}

// Tesseract binarises the whole page with one threshold, so light text on a dark button
// ("Add to cart", "Buy now") turns into a solid blob and is skipped. The second pass inverts only
// dark tiles, turning those buttons into ordinary dark-on-light text.
const TILE = 16;
function invertDarkTiles(png) {
  const img = PNG.sync.read(png);
  const { width, height, data } = img;
  for (let ty = 0; ty < height; ty += TILE) {
    for (let tx = 0; tx < width; tx += TILE) {
      let sum = 0, n = 0;
      for (let y = ty; y < Math.min(ty + TILE, height); y++) {
        for (let x = tx; x < Math.min(tx + TILE, width); x++) {
          const i = (y * width + x) * 4;
          sum += 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
          n++;
        }
      }
      if (sum / n >= 110) continue;
      for (let y = ty; y < Math.min(ty + TILE, height); y++) {
        for (let x = tx; x < Math.min(tx + TILE, width); x++) {
          const i = (y * width + x) * 4;
          data[i] = 255 - data[i];
          data[i + 1] = 255 - data[i + 1];
          data[i + 2] = 255 - data[i + 2];
        }
      }
    }
  }
  return PNG.sync.write(img);
}

/** png: Buffer. Returns [{ text, top, left, width, height, confidence, words: [{ text, confidence, symbols }] }]. */
async function readLines(png) {
  const normal = await recognise(png);
  const seen = new Set(normal.map((l) => l.text.trim().toLowerCase()));
  const extra = (await recognise(invertDarkTiles(png))).filter((l) => l.text.trim() && !seen.has(l.text.trim().toLowerCase()));
  return [...normal, ...extra].sort((a, b) => a.top - b.top);
}

async function recognise(png) {
  if (!worker) throw new Error("OCR not initialised");
  const { data } = await worker.recognize(png, {}, { blocks: true });
  return (data.blocks ?? []).flatMap((b) =>
    b.paragraphs.flatMap((p) =>
      p.lines.map((l) => ({
        text: l.text,
        top: l.bbox.y0,
        left: l.bbox.x0,
        width: l.bbox.x1 - l.bbox.x0,
        height: l.bbox.y1 - l.bbox.y0,
        confidence: l.confidence,
        words: l.words.map((w) => ({
          text: w.text,
          confidence: w.confidence,
          bbox: w.bbox ? [w.bbox.x0, w.bbox.y0, w.bbox.x1, w.bbox.y1] : null, // to split lines merged across columns

          symbols: w.symbols.map((s) => ({ text: s.text, confidence: s.confidence,
            bbox: s.bbox ? [s.bbox.x0, s.bbox.y0, s.bbox.x1, s.bbox.y1] : null })), // glyph size: superscript paise / cents
        })),
      })),
    ),
  );
}

async function close() {
  if (worker) await worker.terminate();
  worker = null;
}

module.exports = { init, readLines, close, invertDarkTiles };
