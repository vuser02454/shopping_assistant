// Screen-activity classification: new activity types, purchase evidence and the sensitive-screen guard.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { detect, toApiBody, isSensitive } = require("../src/detect.cjs");

const lines = (...texts) => texts.map((text, i) => ({ text, top: 100 + i * 40, height: 20, confidence: 92 }));

test("payment-credential screens are never read", () => {
  for (const t of ["Card number", "CVV", "Enter your OTP", "Expiry MM / YY", "UPI PIN", "Net Banking", "Password", "4111 1111 1111 1111"]) {
    assert.equal(isSensitive(t), true, t);
    const r = detect(lines("Secure checkout", t, "Aurora Wireless Headphones", "₹4,999"));
    assert.equal(r.action, "sensitive", t);
    assert.equal(r.product, undefined, "no product data is extracted from a sensitive screen");
  }
  assert.equal(isSensitive("Thank you for your order"), false);
});

test("a low-confidence OCR line still triggers the guard", () => {
  const r = detect([{ text: "Card number", top: 10, height: 20, confidence: 30 }, ...lines("Place your order", "₹999")]);
  assert.equal(r.action, "sensitive");
});

test("order confirmation: bought, with order reference and quantity", () => {
  const r = detect(lines("Thank you for your order", "Order #402-1234567-1234567", "Aurora Wireless Headphones", "Qty: 2", "₹4,999"));
  assert.equal(r.action, "bought");
  assert.equal(r.order_reference, "402-1234567-1234567");
  assert.equal(r.quantity, 2);
  assert.equal(r.product.name, "Aurora Wireless Headphones");
  assert.ok(r.detection_confidence >= 0.85);
});

test("checkout pages are checkout_started, never a purchase", () => {
  const r = detect(lines("Review your order", "Delivery address", "Aurora Wireless Headphones", "₹4,999"));
  assert.equal(r.action, "checkout_started");
  assert.equal(r.order_reference, null);
  assert.ok(r.detection_confidence < 0.85);
});

test("removed from cart takes the product named in the sentence", () => {
  const r = detect(lines("Aurora Wireless Headphones was removed from cart", "Wireless Mouse Pro Edition", "₹999"));
  assert.equal(r.action, "removed_from_cart");
  assert.equal(r.product.name, "Aurora Wireless Headphones");
});

test("wishlist, subscription and payment are told apart", () => {
  assert.equal(detect(lines("Added to wishlist", "Aurora Wireless Headphones", "₹4,999")).action, "wishlisted");
  const sub = detect(lines("Payment successful", "Netflix Premium membership", "Subscription renewed", "₹649"));
  assert.equal(sub.action, "subscription");
  assert.equal(sub.product.name, "Netflix Premium membership");
  const pay = detect(lines("Payment successful", "Electricity bill Bescom", "Transaction ID TXN98765432", "₹1,250"));
  assert.equal(pay.action, "payment");
  assert.equal(pay.order_reference, "TXN98765432");
  assert.equal(pay.product.name, "Electricity bill Bescom");
});

test("a product page is not a purchase and carries no order reference", () => {
  const r = detect(lines("Aurora Wireless Headphones", "₹4,999", "Add to Cart", "Buy Now"));
  assert.equal(r.action, "needs_choice");
  assert.equal(r.order_reference, null);
});

test("toApiBody sends the new fields and who confirmed it", () => {
  const r = detect(lines("Thank you for your order", "Order #ORD-55555", "Aurora Wireless Headphones", "₹4,999"));
  const auto = toApiBody(r, { confirmation: "auto" });
  assert.equal(auto.confirmation, "auto");
  assert.equal(auto.source, "desktop_ocr");
  assert.equal(auto.order_reference, "ORD-55555");
  assert.equal(toApiBody(r).confirmation, "user");
  assert.equal(toApiBody({ ...r, action: "viewed" }).action, "viewed");
  assert.throws(() => toApiBody({ ...r, action: "needs_choice" }), /Choose/);
});
