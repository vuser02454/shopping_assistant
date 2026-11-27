// Run: node --test src/lib/screenText.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { analyse, findKeywords, findPrice, inferRupeePrice, type OcrLine, type OcrWord } from "./screenText.ts";

const line = (text: string, top: number, height = 16, confidence = 90): OcrLine => ({ text, top, height, confidence });

test("product page: detects shopping, name above price, price and site", () => {
  const d = analyse([
    line("www.examplestore.in", 10, 12),
    line("Home  Categories  Deals", 40, 14),
    line("Phantom Lightweight Wireless Gaming Mouse", 120, 34),
    line("4.7 ratings  1,530 customer reviews", 170, 14),
    line("₹2,299  M.R.P. ₹2,999", 210, 26),
    line("Inclusive of all taxes", 245, 12),
    line("Add to Cart", 300, 18),
    line("Buy Now", 330, 18),
  ]);
  assert.equal(d.isShopping, true);
  assert.equal(d.name, "Phantom Lightweight Wireless Gaming Mouse");
  assert.equal(d.price, "2299");
  assert.equal(d.currency, "INR");
  assert.equal(d.site, "www.examplestore.in");
  assert.ok(d.keywords.includes("add to cart") && d.keywords.includes("buy now"));
});

test("the word shopping alone triggers detection", () => {
  assert.equal(analyse([line("Weekend shopping list for groceries", 10)]).isShopping, true);
});

test("ordinary text with a price but no shopping words is ignored", () => {
  const d = analyse([line("Meeting notes: budget is $400 for the offsite", 10)]);
  assert.equal(d.isShopping, false);
  assert.equal(d.name, null);
});

test("low-confidence OCR lines are ignored", () => {
  assert.equal(analyse([line("Add to Cart Buy Now", 10, 16, 20)]).isShopping, false);
});

test("helpers", () => {
  assert.deepEqual(findPrice("Rs. 1,049.50 only"), { price: "1049.50", currency: "INR" });
  assert.deepEqual(findPrice("$19.99"), { price: "19.99", currency: "USD" });
  assert.deepEqual(findKeywords("Cartography class"), []);
});

const word = (text: string, confidence: number, firstSymbol: number): OcrWord => ({
  text, confidence, symbols: [...text].map((ch, i) => ({ text: ch, confidence: i === 0 ? firstSymbol : 99 })),
});

test("rupee sign misread as a digit: inferred from symbol confidence (real Tesseract output)", () => {
  const priceLine: OcrLine = { ...line("32,299 MRP. 22,999", 210, 26, 38), words: [word("32,299", 28, 89), word("MRP.", 90, 95), word("22,999", 41, 91)] };
  assert.equal(inferRupeePrice([priceLine]), "2299");
  const d = analyse([line("Phantom Lightweight Wireless Gaming Mouse", 120, 34), line("Free delivery tomorrow - In stock", 250), priceLine]);
  assert.equal(d.price, "2299");
  assert.equal(d.priceIsGuess, true);
});

test("a confidently read grouped number is not treated as a price", () => {
  assert.equal(inferRupeePrice([{ ...line("1,530 customer reviews", 10), words: [word("1,530", 96, 99)] }]), null);
});

test("payment-credential screens are never read", () => {
  for (const t of ["Card number", "Enter your OTP", "CVV", "Password", "4111 1111 1111 1111", "Net Banking"]) {
    const d = analyse([line("Add to Cart", 100, 20), line(t, 140, 20), line("₹4,999", 180, 20)]);
    assert.equal(d.isShopping, false, t);
    assert.equal(d.sensitive, true, t);
    assert.equal(d.name, null);
    assert.equal(d.price, null);
  }
});
