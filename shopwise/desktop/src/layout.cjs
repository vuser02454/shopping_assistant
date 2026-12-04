// OCR line repair before anything is read from the screen. Pure functions, unit-tested.
//
// Tesseract reads a full-screen capture as one page and often joins text from different columns into one "line":
// the gallery's image noise + the product title + the buy box ("Vedaka Popular fresh Raisins, 100gm prime"), or the
// price next to image speckle ("= isa 5 [¢] 2 -21% ¥79 ..."). The line's confidence is then dragged down by the noise
// and detect() drops the whole line, price and all. Here each line is split at wide horizontal gaps between words
// (a column boundary, not a word space) and image-noise words are removed; each segment gets the confidence of the
// words it keeps. Lines without word boxes (older recordings, hand-written tests) are returned unchanged.

const median = (xs) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.floor(s.length / 2)] : 0; };
const MONEYISH = /\d|₹|\$|€|£|¥/;

/** Image speckle read as text: very low confidence, or low confidence with no run of 2+ letters / digits. */
function isNoise(w) {
  const t = w.text.trim();
  if (!t) return true;
  if (w.confidence < 25) return true;
  return w.confidence < 60 && !/[a-z0-9]{2,}/i.test(t) && !MONEYISH.test(t);
}

const isEdgeJunk = (w) => w.confidence < 60 && w.text.trim().length <= 3 && !MONEYISH.test(w.text);

function segmentLine(line) {
  const words = (line.words ?? []).filter((w) => Array.isArray(w.bbox));
  if (words.length < 2 || words.length !== (line.words ?? []).length) return [line];
  const sorted = [...words].sort((a, b) => a.bbox[0] - b.bbox[0]);
  // Word height of the confident words is the text size (a merged line's own height includes the image noise).
  const confident = sorted.filter((w) => w.confidence >= 60);
  const h = median((confident.length ? confident : sorted).map((w) => w.bbox[3] - w.bbox[1])) || line.height;
  const groups = [[sorted[0]]];
  for (const w of sorted.slice(1)) {
    const prev = groups[groups.length - 1].at(-1);
    if (w.bbox[0] - prev.bbox[2] > Math.max(1.6 * h, 12)) groups.push([w]);
    else groups[groups.length - 1].push(w);
  }
  const out = [];
  for (const g of groups) {
    const kept = g.filter((w) => !isNoise(w));
    // A short, unsure word at the edge of a confidently read line is usually the neighbouring photo ("MZ PILOT V7 ...").
    const sure = kept.filter((w) => w.confidence >= 80).length;
    while (sure >= 3 && kept.length > 1 && isEdgeJunk(kept[0])) kept.shift();
    while (sure >= 3 && kept.length > 1 && isEdgeJunk(kept.at(-1))) kept.pop();
    if (!kept.length) continue;
    const x0 = Math.min(...kept.map((w) => w.bbox[0])), x1 = Math.max(...kept.map((w) => w.bbox[2]));
    const y0 = Math.min(...kept.map((w) => w.bbox[1])), y1 = Math.max(...kept.map((w) => w.bbox[3]));
    out.push({
      ...line,
      text: kept.map((w) => w.text).join(" "),
      top: y0, left: x0, width: x1 - x0, height: y1 - y0,
      confidence: kept.reduce((a, w) => a + w.confidence, 0) / kept.length,
      words: kept,
      segmented: true,
    });
  }
  return out.length ? out : [line];
}

/** Text size from the glyph boxes (median height of capitals and digits), or the line height when OCR gave none.
 *  The line's own box is unreliable: image noise read into the line makes it taller. */
function glyphHeight(line) {
  const syms = (line.words ?? []).flatMap((w) => w.symbols ?? []).filter((s) => Array.isArray(s.bbox));
  const caps = syms.filter((s) => /[A-Z0-9]/.test(s.text));
  const hs = (caps.length >= 2 ? caps : syms.filter((s) => /[a-z]/i.test(s.text))).map((s) => s.bbox[3] - s.bbox[1]);
  return hs.length >= 2 ? median(hs) : null;
}
function textHeight(line) {
  return glyphHeight(line) ?? line.height;
}

const wordSet = (t) => new Set(t.toLowerCase().match(/[a-z0-9]{2,}/g) ?? []);
const span = (a0, a1, b0, b1) => Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));

/** The same text read twice (OCR's normal and inverted passes) at the same place: keep the more confident reading. */
function isDuplicate(a, b) {
  if ([a.left, b.left, a.width, b.width].some((v) => v == null)) return false;
  const v = span(a.top, a.top + a.height, b.top, b.top + b.height) / Math.min(a.height, b.height);
  const h = span(a.left, a.left + a.width, b.left, b.left + b.width) / Math.min(a.width, b.width);
  if (v < 0.5 || h < 0.6) return false;
  const wa = wordSet(a.text), wb = wordSet(b.text);
  if (!wa.size || !wb.size) return a.text.trim() === b.text.trim();
  let shared = 0;
  for (const w of wa) if (wb.has(w)) shared++;
  return shared / Math.min(wa.size, wb.size) >= 0.6;
}

/** A much less confident reading of pixels already read with confidence (the inverted pass over a menu bar gives
 *  "dD eal JE JM Nev Rel eases]" where the normal pass read "Today's Deals  Coupons  New Releases"). */
function reReadOfConfidentText(s, kept) {
  if (s.left == null || s.width == null || !s.width) return false;
  const over = kept.filter((k) => k.left != null && k.confidence >= s.confidence + 20 &&
    span(s.top, s.top + s.height, k.top, k.top + k.height) >= 0.5 * Math.min(s.height, k.height));
  const covered = over.reduce((a, k) => a + span(s.left, s.left + s.width, k.left, k.left + k.width), 0);
  return covered >= 0.5 * s.width;
}

/** lines from ocr.readLines(). Returns the lines split into column segments, without repeated readings, top to bottom. */
function segmentLines(lines) {
  const segs = lines.flatMap(segmentLine).sort((a, b) => b.confidence - a.confidence);
  const kept = [];
  for (const s of segs) if (!kept.some((k) => isDuplicate(k, s)) && !reReadOfConfidentText(s, kept)) kept.push(s);
  return kept.sort((a, b) => a.top - b.top || (a.left ?? 0) - (b.left ?? 0));
}

module.exports = { segmentLines, segmentLine, isNoise, isDuplicate, textHeight, glyphHeight };
