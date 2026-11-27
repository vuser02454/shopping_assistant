// Puts the Tesseract English model in assets/tesseract so OCR works offline.
// Reuses the web app's copy if present, otherwise downloads it once from jsDelivr.
const fs = require("node:fs");
const path = require("node:path");

const out = path.join(__dirname, "..", "assets", "tesseract");
const target = path.join(out, "eng.traineddata.gz");
fs.mkdirSync(out, { recursive: true });

(async () => {
  if (fs.existsSync(target)) return console.log("OCR model ready");
  const web = path.join(__dirname, "..", "..", "frontend", "public", "tesseract", "eng.traineddata.gz");
  if (fs.existsSync(web)) {
    fs.copyFileSync(web, target);
    return console.log("OCR model copied from the web app");
  }
  const url = "https://cdn.jsdelivr.net/npm/@tesseract.js-data/eng@1.0.0/4.0.0_best_int/eng.traineddata.gz";
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Download failed: ${res.status}`);
  fs.writeFileSync(target, Buffer.from(await res.arrayBuffer()));
  console.log("OCR model downloaded");
})();
