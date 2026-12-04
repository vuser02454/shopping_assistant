// OCR line repair (column splits, image noise, repeated readings) and price reading on real captures.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { segmentLines } = require("../src/layout.cjs");
const { detect, moneyCandidates } = require("../src/detect.cjs");

// word with a box; glyph boxes of equal height unless given
const W = (text, x0, y0, x1, y1, confidence = 92, glyphH = null) => ({
  text, confidence, bbox: [x0, y0, x1, y1],
  symbols: [...text].map((c, i) => {
    const w = (x1 - x0) / text.length, h = glyphH?.[i] ?? (y1 - y0);
    return { text: c, confidence, bbox: [x0 + i * w, y0, x0 + (i + 1) * w, y0 + h] };
  }),
});
const line = (words) => ({
  text: words.map((w) => w.text).join(" "), top: Math.min(...words.map((w) => w.bbox[1])), left: words[0].bbox[0],
  width: words.at(-1).bbox[2] - words[0].bbox[0], height: Math.max(...words.map((w) => w.bbox[3])) - Math.min(...words.map((w) => w.bbox[1])),
  confidence: words.reduce((a, w) => a + w.confidence, 0) / words.length, words,
});

test("a line merged across columns is split, and image noise next to it no longer drops it", () => {
  const merged = line([W("[¢]", 100, 600, 130, 640, 12), W("2", 300, 600, 310, 640, 20), W("=", 340, 600, 350, 640, 9),
    W("isa", 380, 600, 420, 640, 18), W("ee", 450, 600, 480, 640, 14), W("-21%", 850, 610, 900, 630, 70),
    W("₹79", 910, 608, 950, 632, 84), W("Enjoy", 1400, 610, 1450, 628, 93), W("Prime", 1460, 610, 1510, 628, 93)]);
  assert.ok(merged.confidence < 55, "the merged line alone would be dropped");
  const segs = segmentLines([merged]);
  assert.deepEqual(segs.map((s) => s.text), ["-21% ₹79", "Enjoy Prime"]);
  assert.ok(segs.every((s) => s.confidence >= 55));
});

test("the same text read twice (normal + inverted pass) is kept once; a junk re-read of confident text is dropped", () => {
  const a = line([W("Vedaka", 780, 420, 860, 444, 87), W("Raisins", 870, 420, 950, 444, 87)]);
  const b = line([W("Vedaka", 781, 421, 861, 445, 80), W("Raisins", 871, 421, 951, 445, 80)]);
  const menu = [line([W("Coupons", 846, 397, 954, 420, 94)]), line([W("New", 997, 397, 1040, 420, 95), W("Releases", 1045, 397, 1166, 420, 95)])];
  const junk = line([W("eal", 850, 388, 900, 428, 75), W("JE", 905, 388, 940, 428, 35), W("Nev", 990, 388, 1040, 428, 62), W("Rel", 1050, 388, 1100, 428, 77)]);
  const out = segmentLines([a, b, ...menu, junk]);
  assert.equal(out.filter((s) => s.text.includes("Vedaka")).length, 1);
  assert.ok(!out.some((s) => s.text.includes("eal")));
});

test("superscript paise are decimals, not two more digits of the price", () => {
  // "₹149⁰⁰": the last two digits are printed small and raised
  const l = line([W("14900", 100, 100, 200, 140, 80, [40, 40, 40, 22, 22])]);
  const c = moneyCandidates([{ ...l, text: "£14900" }], "amazon.in");
  assert.equal(c[0].value, "149");
  assert.equal(c[0].currency, "INR");
  assert.equal(c[0].estimate, true, "the ₹ glyph was misread, so the price is marked as an estimate");
});

test("on an Indian site, £ / € / $ in front of a price is a misread ₹; on other sites it is kept", () => {
  for (const sym of ["£", "€", "$"]) assert.equal(moneyCandidates([{ text: `${sym}499`, top: 0, height: 20 }], "amazon.in")[0].currency, "INR");
  assert.equal(moneyCandidates([{ text: "£499", top: 0, height: 20 }], "shop.example.co.uk")[0]?.currency ?? "GBP", "GBP");
  assert.equal(moneyCandidates([{ text: "$499", top: 0, height: 20 }], "shop.example.com")[0].currency, "USD");
});

test("'7900' beside '79' (no glyph sizes): the trailing 00 was the paise", () => {
  const c = moneyCandidates([{ text: "₹7900", top: 0, height: 20 }, { text: "(₹79 / 100 g)", top: 30, height: 14 }], "amazon.in");
  assert.ok(c.every((x) => x.value === "79"), JSON.stringify(c.map((x) => x.value)));
});

test("real Amazon.in product page at the app's capture size: title and ₹79, not the menu, offers or photo text", () => {
  const r = detect(require("./fixtures/amazon-in-product.lines.json"));
  assert.equal(r.action, "needs_choice");
  assert.equal(r.site, "amazon.in");
  assert.deepEqual(r.product, { name: "Vedaka Popular fresh Raisins, 100gm", price: "79", currency: "INR", price_is_estimate: true });
  assert.equal(r.semantic.entities.find((e) => e.text === "Vedaka Popular fresh Raisins, 100gm")?.role, "VIEWED_PRODUCT",
    "a menu item ('Bestsellers') does not turn the page into a recommendations section");
});

test("real Flipkart cart page: the cart counts as add-to-cart; the item in stock is the item, price ₹ read from '¥'", () => {
  // Captured at the app's size; customer name, PIN and address removed.
  const r = detect(require("./fixtures/flipkart-cart.lines.json"), { homeCurrency: "INR" });
  assert.equal(r.action, "added_to_cart");
  assert.ok(r.evidence.includes("cart page"));
  assert.match(r.product.name, /^PILOT V7 HI-TECPOINT ROLLER PEN/, "not the out-of-stock earbuds, no photo junk ('MZ') in front");
  assert.equal(r.product.price, "160");
  assert.equal(r.product.currency, "INR");
  assert.equal(r.product.price_is_estimate, true);
});

const row = (text, top, left = 100, height = 16) => ({ text, top, left, width: text.length * 8, height, confidence: 92 });
test("a cart page with several orderable items doesn't guess which was added", () => {
  const r = detect([
    row("www.shop.example/cart", 10), row("Shopping Cart", 80, 100, 28),
    row("Aurora Wireless Headphones Black", 140), row("Rs. 2,499", 170), row("Remove", 200),
    row("Lumen Desk Lamp With Dimmer", 260), row("Rs. 1,299", 290), row("Remove", 320),
    row("Subtotal Rs. 3,798", 380, 600), row("Proceed to checkout", 420, 600),
  ]);
  assert.equal(r.action, "added_to_cart");
  assert.equal(r.product.name, null);
});

test("a cart page's 'Saved for later' list is not a wishlist action", () => {
  const r = detect([
    row("www.shop.example/gp/cart/view.html", 10), row("Shopping Cart", 80, 100, 28),
    row("Aurora Wireless Headphones Black", 140), row("Rs. 2,499", 170), row("Delete", 200), row("Save for later", 200, 300),
    row("Subtotal (1 item): Rs. 2,499", 260, 600), row("Saved for later (2 items)", 400, 100, 22),
  ]);
  assert.equal(r.action, "added_to_cart");
  assert.equal(r.product.name, "Aurora Wireless Headphones Black");
});

test("cart page: offer banners and variant lines are never the item; scrolled past the items, no name is guessed", () => {
  const L = require("./fixtures/flipkart-cart.lines.json");
  const scrolled = detect(L.filter((l) => l.top < 230 || l.top > 1000), { homeCurrency: "INR" });
  assert.equal(scrolled.action, "added_to_cart");
  assert.equal(scrolled.product.name, null, "not 'Apply now' / 'Get Welcome' from the voucher banner");
  const noTitle = detect(L.filter((l) => !/PILOT/.test(l.text)), { homeCurrency: "INR" });
  assert.equal(noTitle.product.name, null, "not the variant line 'Pack of 2, Ink Color - Blue'");
});

test("an Indian customer on a .com site: '£' is a misread '₹'; on a .co.uk site it stays GBP", () => {
  assert.equal(moneyCandidates([{ text: "£160", top: 0, height: 20 }], "flipkart.com", { homeCurrency: "INR" })[0].currency, "INR");
  assert.equal(moneyCandidates([{ text: "£160", top: 0, height: 20 }], "shop.example.co.uk", { homeCurrency: "INR" })[0].currency, "GBP");
});

test("cart page with two orderable items: neither the name nor a price is guessed", () => {
  const r = detect([
    row("www.shop.example/cart", 10), row("Aurora Wireless Headphones Black", 140), row("Rs. 2,499", 170), row("Remove", 200),
    row("Lumen Desk Lamp With Dimmer", 260), row("Rs. 1,299", 290), row("Remove", 320), row("Total Amount Rs. 3,798", 380, 600),
  ]);
  assert.equal(r.action, "added_to_cart");
  assert.deepEqual([r.product.name, r.product.price], [null, null]);
});
