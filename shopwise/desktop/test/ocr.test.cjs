// Full on-device pipeline: real Tesseract OCR on screenshots, then detect(). ~5 s.
const { test, after } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ocr = require("../src/ocr.cjs");
const { detect } = require("../src/detect.cjs");

const fixture = (f) => fs.readFileSync(path.join(__dirname, "fixtures", f));
after(() => ocr.close());

test("product page screenshot: activates with name, price and site", async () => {
  await ocr.init(path.join(__dirname, "..", "assets", "tesseract"));
  const r = detect(await ocr.readLines(fixture("product-page.png")));
  assert.equal(r.action, "needs_choice");
  assert.equal(r.product.name, "Phantom Lightweight Wireless Gaming Mouse");
  assert.equal(r.product.price, "2299");
  assert.ok(r.evidence.includes("add to cart"));
});

test("cart confirmation screenshot: auto-classified as added_to_cart", async () => {
  await ocr.init(path.join(__dirname, "..", "assets", "tesseract"));
  const r = detect(await ocr.readLines(fixture("added-to-cart.png")));
  assert.equal(r.action, "added_to_cart");
  assert.equal(r.status, "auto_classified");
  assert.equal(r.product.name, "Strike TKL Mechanical Keyboard");
  assert.equal(r.product.price, "5499");
});
