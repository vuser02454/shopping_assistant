const test = require("node:test");
const assert = require("node:assert/strict");
const { shouldSample, sampleBody, MAX_CAPTURE_AGE_MS } = require("../src/mlsample.cjs");

const capture = { at: 1_000_000, lines: [{ text: "Added to cart", top: 1, left: 2, width: 3, height: 4, confidence: 90, words: [{ text: "x" }] }] };
const ok = { action: "added_to_cart", consent: "text", result: { id: 7, duplicate: false }, capture, now: 1_000_500 };

test("samples only saved shopping actions, with consent, fresh capture", () => {
  assert.equal(shouldSample(ok), true);
  assert.equal(shouldSample({ ...ok, action: "viewed" }), false);
  assert.equal(shouldSample({ ...ok, action: "sensitive" }), false);
  assert.equal(shouldSample({ ...ok, consent: "off" }), false);
  assert.equal(shouldSample({ ...ok, consent: undefined }), false);
  assert.equal(shouldSample({ ...ok, result: { id: 7, duplicate: true } }), false);
  assert.equal(shouldSample({ ...ok, result: null }), false);
  assert.equal(shouldSample({ ...ok, capture: null }), false);
  assert.equal(shouldSample({ ...ok, now: capture.at + MAX_CAPTURE_AGE_MS + 1 }), false);
});

test("body keeps layout + text only; screenshot only at the screenshot level", () => {
  const b = sampleBody({ detectionId: 7, lines: capture.lines, jpegB64: "AAAA", consent: "text" });
  assert.deepEqual(b.lines[0], { text: "Added to cart", top: 1, left: 2, width: 3, height: 4, confidence: 90 });
  assert.equal(b.screenshot_jpeg_b64, null);
  assert.equal(sampleBody({ detectionId: 7, lines: [], jpegB64: "AAAA", consent: "text_and_screenshot" }).screenshot_jpeg_b64, "AAAA");
});
