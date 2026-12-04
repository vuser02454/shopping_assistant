const { test } = require("node:test");
const assert = require("node:assert/strict");
const { fillFromViewed, sameProduct } = require("../src/flow.cjs");

const MIN = 60 * 1000;
const opts = { now: 100 * MIN, memoryMs: 30 * MIN };
const viewed = {
  site: "www.amazon.in", at: 95 * MIN,
  product: { name: "Hydraulic Bottle Jack 3 Ton Heavy Duty with Handle", price: "1311", currency: "INR", price_is_estimate: false },
};
const rec = (product, site = "amazon.in") => ({ action: "added_to_cart", site, product: { price: null, currency: null, price_is_estimate: false, ...product } });

test("cart page without a name takes the product page viewed just before", () => {
  const r = fillFromViewed(rec({ name: null }), viewed, opts);
  assert.equal(r.product.name, viewed.product.name);
  assert.equal(r.product.price, "1311");
  assert.equal(r.product.price_is_estimate, false);
  assert.equal(r.product_source, "product page viewed before");
});

test("a shortened name on the cart page is completed from the product page", () => {
  const r = fillFromViewed(rec({ name: "Hydraulic Bottle Jack 3 Ton Heavy Duty", price: "1311", currency: "INR", price_is_estimate: true }), viewed, opts);
  assert.equal(r.product.name, viewed.product.name);
  assert.equal(r.product.price_is_estimate, false);
});

test("a different product, another site, or an old view is left alone", () => {
  const other = rec({ name: "PeakPulse GripSure Drawer Liner Rolls" });
  assert.equal(fillFromViewed(other, viewed, opts), other);
  const elsewhere = rec({ name: null }, "fakehaul.com");
  assert.equal(fillFromViewed(elsewhere, viewed, opts), elsewhere);
  const later = rec({ name: null });
  assert.equal(fillFromViewed(later, viewed, { ...opts, now: 200 * MIN }), later);
  assert.equal(fillFromViewed(later, null, opts), later);
});

test("sameProduct compares words, not exact text", () => {
  assert.ok(sameProduct("phantom lightweight gaming mouse", "Phantom Lightweight Wireless Gaming Mouse (Black)"));
  assert.ok(!sameProduct("Toned Milk 1 L", "Phantom Lightweight Gaming Mouse"));
});

test("the screen recording records only add to cart and placed orders", () => {
  const { isRecorded } = require("../src/flow.cjs");
  assert.ok(isRecorded("added_to_cart") && isRecorded("bought"));
  for (const a of ["viewed", "needs_choice", "wishlisted", "removed_from_cart", "checkout_started", "payment", "subscription", "sensitive"])
    assert.equal(isRecorded(a), false, a);
});
