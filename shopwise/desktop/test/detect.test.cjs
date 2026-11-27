const { test } = require("node:test");
const assert = require("node:assert/strict");
const { detect, toApiBody } = require("../src/detect.cjs");

const line = (text, top, height = 16, confidence = 90, words) => ({ text, top, height, confidence, words });
const word = (text, confidence, first) => ({ text, confidence, symbols: [...text].map((c, i) => ({ text: c, confidence: i ? 99 : first })) });

test("product page with buttons: activates and asks the customer", () => {
  const r = detect([
    line("www.demo-store.example Home Deals", 10, 12),
    line("Phantom Lightweight Wireless Gaming Mouse", 120, 34),
    line("Rs. 2,299 MRP Rs. 2,999", 200, 26),
    line("Add to Cart", 300, 18),
    line("Buy Now", 330, 18),
  ]);
  assert.equal(r.schema, "shopwise.screen-detection/v1");
  assert.equal(r.action, "needs_choice");
  assert.equal(r.status, "needs_confirmation");
  assert.deepEqual(r.product, { name: "Phantom Lightweight Wireless Gaming Mouse", price: "2299", currency: "INR", price_is_estimate: false });
  assert.equal(r.site, "www.demo-store.example");
  assert.ok(r.evidence.includes("add to cart") && r.evidence.includes("buy now"));
});

test("cart confirmation is classified as added_to_cart", () => {
  const r = detect([line("Added to Cart", 40, 30), line("Strike TKL Mechanical Keyboard", 90, 22), line("Subtotal ₹5,499", 130)]);
  assert.equal(r.action, "added_to_cart");
  assert.equal(r.status, "auto_classified");
  assert.equal(r.product.name, "Strike TKL Mechanical Keyboard");
});

test("order confirmation is classified as bought, even with add-to-cart text elsewhere", () => {
  const r = detect([line("Thank you for your order!", 40, 30), line("Toned Milk 1 L x 2", 90, 20), line("Add to cart", 400)]);
  assert.equal(r.action, "bought");
});

test("a short 'Buy' button counts; 'buy' inside prose does not", () => {
  assert.equal(detect([line("Buy", 10)]).action, "needs_choice");
  assert.equal(detect([line("I want to buy a house someday near the lake", 10)]), null);
});

test("no shopping text: no record", () => {
  assert.equal(detect([line("Quarterly planning meeting notes", 10)]), null);
});

test("rupee misread recovered and flagged as estimate", () => {
  const r = detect([
    line("Phantom Lightweight Wireless Gaming Mouse", 100, 34),
    line("32,299 MRP. 22,999", 200, 26, 38, [word("32,299", 28, 89), word("MRP.", 90, 95), word("22,999", 41, 91)]),
    line("Add to Cart", 300),
  ]);
  assert.equal(r.product.price, "2299");
  assert.equal(r.product.price_is_estimate, true);
});

test("toApiBody requires a chosen action and a name", () => {
  const r = detect([line("Phantom Lightweight Wireless Gaming Mouse", 100, 30), line("Buy Now", 200)]);
  assert.throws(() => toApiBody(r), /Choose/);
  const body = toApiBody({ ...r, action: "bought" });
  assert.equal(body.action, "bought");
  assert.equal(body.name, "Phantom Lightweight Wireless Gaming Mouse");
  assert.throws(() => toApiBody({ ...r, action: "bought", product: { ...r.product, name: "" } }), /name/);
});

test("wrapped product title is merged back into one name", () => {
  const r = detect([
    line("demo-store.example Home Deals", 10, 14),
    line("Phantom Lightweight Wireless", 100, 36),
    line("Gaming Mouse", 142, 36),
    line("4.7 ratings | 1,530 customer reviews", 200, 16),
    line("Rs. 2,299", 240, 26),
    line("Add to Cart", 300, 18),
  ]);
  assert.equal(r.product.name, "Phantom Lightweight Wireless Gaming Mouse");
});

// Recorded OCR output (real Tesseract lines) from full-screen captures of live shopping pages in Chrome.
const recorded = (f) => require(`./fixtures/${f}`);

test("real order page: item name and item price, not the tab bar, tracking, $0.00 charged or savings", () => {
  const r = detect(recorded("fakehaul-order.lines.json"));
  assert.equal(r.action, "bought");
  assert.equal(r.site, "fakehaul.com");
  assert.deepEqual(r.product, { name: "PeakPulse GripSure Drawer Liner Rolls", price: "18.25", currency: "USD", price_is_estimate: false });
});

test("real Amazon added-to-cart page: name from 'Products related to', misread ₹ subtotal repaired", () => {
  const r = detect(recorded("amazon-added.lines.json"));
  assert.equal(r.action, "added_to_cart");
  assert.equal(r.site, "amazon.in");
  assert.deepEqual(r.product, { name: "Hydraulic Bottle Jack 3 Ton Heavy Duty", price: "1311", currency: "INR", price_is_estimate: true });
});

test("price picks the item, not M.R.P., savings or zero amounts", () => {
  const r = detect([
    line("Order placed", 40, 30),
    line("Amount charged $0.00", 80),
    line("Product savings -$9.25", 110),
    line("Acme Steel Water Bottle 1 L", 200, 18),
    line("Qty 1 $12.50 M.R.P. $20.00", 225),
  ]);
  assert.deepEqual(r.product, { name: "Acme Steel Water Bottle 1 L", price: "12.50", currency: "USD", price_is_estimate: false });
});
