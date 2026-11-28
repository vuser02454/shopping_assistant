// Shopping detection for the desktop assistant. Pure functions: OCR lines in, JSON record out.
//
// Action classification (what happened on screen), checked in this order:
//   sensitive          card / CVV / OTP / UPI PIN / net-banking / password screens: NOTHING is read or saved
//   subscription       a subscription / membership was confirmed or renewed
//   bought             order-confirmation text ("order placed", "thank you for your order", ...)
//   payment            a payment confirmation without an order ("payment successful", "transaction successful")
//   removed_from_cart  "removed from cart"
//   wishlisted         "added to wishlist", "saved for later"
//   added_to_cart      cart-confirmation text ("added to cart", "added to bag", ...)
//   checkout_started   checkout / payment-method / review-your-order pages. NEVER a purchase.
//   needs_choice       a product page with a "buy now" / "add to cart" button (saved as "viewed"). Seeing a
//                      button is not proof it was clicked.
// A purchase read automatically is only "confirmed" by the server with an order reference and high confidence;
// otherwise it waits for the customer's confirmation.
//
// The record is JSON (schema shopwise.screen-detection/v1) so it can be shown, edited and sent as-is.

const BOUGHT = [
  "order placed", "order confirmed", "your order is confirmed", "thank you for your order", "thanks for your order",
  "order has been placed", "purchase complete", "order successful", "thank you for shopping",
];
const PAID = ["payment successful", "payment received", "transaction successful", "paid successfully", "payment complete"];
const SUBSCRIBED = [
  "subscription confirmed", "subscription activated", "subscription renewed", "your subscription", "membership activated",
  "membership renewed", "welcome to premium", "auto-renew", "renews on", "next billing date", "billed monthly", "billed yearly",
];
const REMOVED = ["removed from cart", "removed from your cart", "removed from bag", "item removed", "was removed from", "has been removed"];
const WISHLISTED = [
  "added to wishlist", "added to your wishlist", "saved to wishlist", "moved to wishlist", "added to your list",
  "saved for later", "added to favourites", "added to favorites",
];
const CHECKOUT = [
  "select a payment method", "choose a payment method", "payment options", "review your order", "place your order",
  "secure checkout", "delivery address", "shipping address", "order summary",
];
// Screens with payment credentials or secrets: never read, never saved.
const SENSITIVE = new RegExp([
  "card number", "cvv", "cvc", "expiry date", "expiration date", "name on card", "mm\\s*/\\s*yy", "upi pin",
  "enter (?:the |your )?otp", "one[- ]time password", "otp (?:sent|has been sent)", "net\\s?banking", "ifsc",
  "account number", "password", "passcode", "security code",
].map((p) => `\\b${p}\\b`).join("|"), "i");
const CARD_NUMBER = /\b(?:\d{4}[ -]){3}\d{4}\b/;
const ORDER_REF = /\b(?:order|transaction|txn|payment|booking)\s*(?:id|no\.?|number|#|ref(?:erence)?(?:\s*no\.?)?)\s*[:#.]?\s*#?\s*([A-Z0-9][A-Z0-9-]{4,30})\b/i;
const QUANTITY = /\b(?:qty|quantity)\s*[:.]?\s*(\d{1,2})\b/i;
const ADDED = [
  "added to cart", "added to your cart", "added to bag", "added to your bag", "added to basket", "added to your basket",
  "item added", "items added", "proceed to checkout", "go to cart",
];
const TRIGGERS = ["buy now", "buy it now", "add to cart", "add to bag", "add to basket", "place order", "add to trolley"];
const CONTEXT = ["in stock", "free delivery", "mrp", "inclusive of all taxes", "customer reviews", "ratings", "you save", "deal of the day"];

const PRICE = /(₹|rs\.?|inr|\$|€|£)\s?(\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)/i;
const DOMAIN = /\b((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|co\.in|store|shop|net|org|co|io|example))\b/i;
const NOISE = /^(home|menu|search|account|sign in|login|cart|orders?|help|categories|deals|sort by|filter|returns?|share|qty|quantity|delivery|sold by|see more|reviews?|ratings?|subtotal|total)\b/i;
const CURRENCY = { "₹": "INR", rs: "INR", "rs.": "INR", inr: "INR", $: "USD", "€": "EUR", "£": "GBP", "¥": "JPY" };
const GROUPED_NUMBER = /^\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?$/;

const phraseRe = (p) => new RegExp(`\\b${p.replace(/ /g, "\\s+")}\\b`, "i");
const find = (text, list) => list.filter((p) => phraseRe(p).test(text));

function findPrice(text) {
  const m = text.match(PRICE);
  return m ? { price: m[2].replace(/,/g, ""), currency: CURRENCY[m[1].toLowerCase()] ?? "INR" } : null;
}

// Tesseract's English model has no "₹" glyph: "₹2,299" comes out as "32,299", a low-confidence word whose first
// digit is its least confident character.
function inferRupeePrice(lines) {
  for (const line of lines) {
    for (const w of line.words ?? []) {
      const t = w.text.trim();
      if (!GROUPED_NUMBER.test(t) || w.confidence >= 60 || w.symbols.length < 3) continue;
      const [first, ...rest] = w.symbols;
      if (/\d/.test(first.text) && first.confidence <= Math.min(...rest.map((s) => s.confidence)) - 5) {
        const stripped = t.slice(1).replace(/^,/, "");
        if (/^\d/.test(stripped)) return stripped.replace(/,/g, "");
      }
    }
  }
  return null;
}

function looksLikeName(text) {
  const t = text.trim();
  const words = t.split(/\s+/).filter((w) => /[a-z]/i.test(w));
  if (t.length < 6 || t.length > 140 || words.length < 2) return false;
  if (NOISE.test(t) || PRICE.test(t) || DOMAIN.test(t)) return false;
  // Button rows ("Proceed to Checkout | Go to Cart") are not product names: drop the phrases and see what's left.
  let rest = t;
  for (const p of [...BOUGHT, ...PAID, ...SUBSCRIBED, ...ADDED, ...REMOVED, ...WISHLISTED, ...CHECKOUT, ...TRIGGERS, ...CONTEXT]) rest = rest.replace(new RegExp(phraseRe(p).source, "gi"), " ");
  if ((rest.match(/[a-z]{2,}/gi) ?? []).length < 2) return false;
  const letters = (t.match(/[a-z]/gi) ?? []).length;
  return letters / t.length > 0.6;
}

function isShortBuyButton(text) {
  const t = text.trim();
  return /^buy\b/i.test(t) && t.split(/\s+/).length <= 3;
}

// Long product titles wrap: join consecutive large lines of the same size that sit directly under each other.
function mergeWrappedHeadings(lines) {
  const heights = lines.map((l) => l.height).sort((a, b) => a - b);
  const median = heights[Math.floor(heights.length / 4)] ?? 0; // typical body-text height (lower quartile)
  const out = [];
  for (const l of [...lines].sort((a, b) => a.top - b.top)) {
    const prev = out[out.length - 1];
    const big = l.height >= median * 1.3;
    if (prev && big && prev.height >= median * 1.3 && l.height / prev.height > 0.8 && l.height / prev.height < 1.25 &&
        l.top - (prev.top + prev.height) < prev.height * 0.8 && looksLikeFragment(prev.text) && looksLikeFragment(l.text)) {
      out[out.length - 1] = { ...prev, text: `${prev.text.trim()} ${l.text.trim()}`, height: Math.max(prev.height, l.height),
                              confidence: Math.min(prev.confidence, l.confidence) };
    } else out.push(l);
  }
  return out;
}
function looksLikeFragment(text) {
  const t = text.trim();
  return /[a-z]/i.test(t) && !PRICE.test(t) && !NOISE.test(t) && !DOMAIN.test(t);
}

// ------------------------------------------------------------------ site + browser chrome
// "amazon.in/cart/..." in the address bar: the domain followed by a path. The most reliable site signal, and everything
// above it (menu bar, tabs, address bar) is browser chrome, never the product.
const URL_LINE = /\b((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|co\.in|store|shop|net|org|co|io|example))\/\S/i;

function findAddressBar(lines) {
  const pageBottom = Math.max(...lines.map((l) => l.top + l.height), 1);
  return [...lines].sort((a, b) => a.top - b.top).find((l) => URL_LINE.test(l.text) && l.top < pageBottom * 0.25) ?? null;
}

// ------------------------------------------------------------------ prices
// Money tokens: a currency mark, or a number written with paise/cents ("1,311.00"). Tesseract reads "₹" as "¥", or as a
// stray leading digit ("21,311.00" next to "1,311.00"); both are repaired and flagged as estimates.
const MONEY = /(₹|\brs\.?|\binr|\$|€|£|¥)?\s?(?<![\w.,])(\d[\d,]*)(\.\d{2})?(?![\d,]|\.\d)/gi;
const VALID_GROUPING = /^(\d+|\d{1,3}(,\d{3})+|\d{1,2}(,\d{2})*,\d{3})$/;
const ITEM_CUE = /\b(qty|quantity|item price|unit price|price|each)\b/i;
const TOTAL_CUE = /\b(sub\s?total|order total|grand total|total|amount payable|you paid|paid)\b/i;
const NOT_THE_PRICE = /\b(m\.?\s?r\.?\s?p|save[sd]?|savings?|discount|off|was|list price|covered|shipping|delivery|charged|refund|cashback|coupon|emi)\b/i;

function moneyCandidates(lines, site) {
  const out = [];
  for (const l of lines) {
    let prevEnd = 0;
    const tokens = [...l.text.matchAll(MONEY)].filter((m) => (m[1] || m[3]) && VALID_GROUPING.test(m[2]));
    for (const m of tokens) {
      const before = l.text.slice(prevEnd, m.index);
      prevEnd = m.index + m[0].length;
      const value = Number(m[2].replace(/,/g, "") + (m[3] ?? ""));
      if (!(value > 0)) continue;
      let score = 0;
      if (ITEM_CUE.test(before)) score += 6;
      else if (TOTAL_CUE.test(before)) score += 3;
      if (NOT_THE_PRICE.test(before)) score -= 5;
      if (tokens.length >= 3) score -= 3; // a row of prices: a carousel of other products
      out.push({ line: l, top: l.top, symbol: m[1]?.toLowerCase().replace(/\.$/, "") ?? null, int: m[2].replace(/,/g, ""), dec: m[3] ?? "", score });
    }
  }
  // "21,311.00" beside "1,311.00": the leading digit is a misread "₹".
  for (const c of out) {
    if (c.symbol) continue;
    const twin = out.find((o) => o !== c && o.int === c.int.slice(1) && o.dec === c.dec);
    if (twin && /^[23]/.test(c.int)) { c.int = twin.int; c.repaired = true; }
  }
  // The same amount seen in several places (header badge, side panel, summary) is more likely the one that matters.
  const tops = new Map();
  for (const c of out) {
    const k = c.int + c.dec;
    const seen = tops.get(k) ?? [];
    if (!seen.some((t) => Math.abs(t - c.top) < 8)) seen.push(c.top);
    tops.set(k, seen);
  }
  const domestic = /\.(in|co\.in)$/i.test(site ?? "");
  return out.map((c) => {
    let currency = c.symbol ? CURRENCY[c.symbol] : null;
    let estimate = !!c.repaired;
    if (c.symbol === "¥") { currency = domestic || !site ? "INR" : "JPY"; estimate = estimate || currency === "INR"; }
    if (!currency) { currency = domestic ? "INR" : null; estimate = true; }
    const value = (c.int.replace(/^0+(?=\d)/, "") + c.dec).replace(/\.00$/, "");
    return { ...c, value, currency, estimate, score: c.score + Math.min(2, tops.get(c.int + c.dec).length - 1) };
  });
}

// ------------------------------------------------------------------ names
const DATE_OR_TIME = /\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b|\b\d{1,2}:\d{2}\b/i;
const NOT_A_NAME = new RegExp("\\b(your|you|we|our|is|are|was|were|has|have|been|please|sign in|skip|wait|tracking|arriving|" +
  "delivered|delivery|receipt|savings?|covered|checkout|subtotal|total|sponsored|customers who|related to|page \\d+ of|eligible|" +
  "details|orders?|cart|search)\\b", "i");
const BUTTON_END = /[>›→»]\s*\)?\s*$|\+\/\s*$/; // "Keep hauling >", "Craving satisfied ✓"
const SENTENCE_END = /(^|[^.])[.?!]\s*\)?\s*$/;
// Pages that state the product outright, e.g. Amazon's added-to-cart page: "Products related to <name>...".
const NAME_HINTS = [
  /products related to\s+(.+?)(?:\s*(?:\.{2,}|…)|\s+page\s+\d|$)/i,
  /^(.+?)\s+(?:was|has been)\s+removed\s+from/i,   // "Aurora Headphones was removed from cart"
];

function nameHint(lines) {
  for (const l of lines) for (const re of NAME_HINTS) {
    const m = l.text.match(re);
    const n = m?.[1]?.trim().replace(/[\s,;:|-]+$/, "");
    if (n && n.split(/\s+/).length >= 2) return n;
  }
  return null;
}

function pickName(lines, anchor) {
  const hinted = nameHint(lines);
  if (hinted) return { text: hinted, top: null };
  const best = lines
    .filter((l) => looksLikeName(l.text) && !NOT_A_NAME.test(l.text) && !DATE_OR_TIME.test(l.text) && !ORDER_REF.test(l.text) &&
                   !BUTTON_END.test(l.text) && !SENTENCE_END.test(l.text))
    .map((l) => {
      let score = l.confidence / 10 + Math.min(6, l.height / 6);
      if (anchor) {
        const d = anchor.top - l.top; // product titles sit just above their price / quantity
        if (d >= 0 && d <= 200) score += 8 - d / 25;
        else if (d < 0 && d > -60) score += 2;
      }
      return { l, score };
    })
    .sort((a, b) => b.score - a.score)[0];
  return best ? { text: best.l.text.trim().replace(/\s+/g, " "), top: best.l.top } : null;
}

/** True when the screen shows payment credentials or secrets. Then nothing on it is read or saved. */
function isSensitive(text) {
  return SENSITIVE.test(text) || CARD_NUMBER.test(text);
}

/** lines: [{ text, top, height, confidence, words? }] from OCR. Returns a JSON-ready record, or null. */
function detect(lines, { now = new Date() } = {}) {
  const usable = mergeWrappedHeadings(lines.filter((l) => l.confidence >= 55 && l.text.trim()));
  const text = usable.map((l) => l.text).join("\n");
  // Checked on everything OCR returned (even low-confidence lines): when in doubt, don't read the screen.
  if (isSensitive(lines.map((l) => l.text).join("\n"))) {
    return { schema: "shopwise.screen-detection/v1", action: "sensitive", detected_at: now.toISOString() };
  }
  const bought = find(text, BOUGHT);
  const paid = find(text, PAID);
  const subscribed = find(text, SUBSCRIBED);
  const removed = find(text, REMOVED);
  const wished = find(text, WISHLISTED);
  const added = find(text, ADDED);
  const checkout = find(text, CHECKOUT);
  const triggers = find(text, TRIGGERS);
  if (!triggers.length && usable.some((l) => isShortBuyButton(l.text))) triggers.push("buy");
  const cues = [bought, paid, subscribed, removed, wished, added, checkout, triggers];
  if (!cues.some((c) => c.length)) return null;

  const completed = bought.length || paid.length;
  const action =
    subscribed.length && (completed || find(text, ["subscription confirmed", "subscription activated", "subscription renewed",
      "membership activated", "membership renewed", "welcome to premium"]).length) ? "subscription"
    : bought.length ? "bought"
    : paid.length ? "payment"
    : removed.length ? "removed_from_cart"
    : wished.length ? "wishlisted"
    : added.length ? "added_to_cart"
    : checkout.length ? "checkout_started"
    : "needs_choice";
  const bar = findAddressBar(lines);
  const site = (bar?.text.match(URL_LINE)?.[1] ?? text.match(DOMAIN)?.[1])?.toLowerCase() ?? null;
  const page = bar ? usable.filter((l) => l.top > bar.top + bar.height + 4) : usable;

  // Name and price help each other: the title sits just above the item's price / quantity line.
  const money = moneyCandidates(page, site).sort((a, b) => b.score - a.score || a.top - b.top);
  const anchor = money.find((c) => c.score >= 3) ?? money[0] ?? null;
  const name = pickName(page, anchor);
  for (const c of money) {
    const d = name?.top == null ? null : c.top - name.top;
    if (d != null && d >= 0 && d <= 150) c.score += 3;
  }
  const best = money.sort((a, b) => b.score - a.score || a.top - b.top)[0];
  let price = best ? { price: best.value, currency: best.currency } : null;
  let priceIsEstimate = best?.estimate ?? false;
  if (!price) {
    const guess = inferRupeePrice(lines);
    if (guess) { price = { price: guess, currency: "INR" }; priceIsEstimate = true; }
  }

  const orderRef = ["bought", "payment", "subscription"].includes(action) ? text.match(ORDER_REF)?.[1] ?? null : null;
  const qty = Number(text.match(QUANTITY)?.[1] ?? 1);
  const urlToken = bar?.text.match(/\b((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z.]{2,6}\/\S+)/i)?.[1] ?? null;

  const evidence = [...bought, ...paid, ...subscribed, ...removed, ...wished, ...added, ...checkout, ...triggers, ...find(text, CONTEXT)];
  const strongCues = [bought, paid, subscribed, removed, wished, added].reduce((n, c) => n + c.length, 0);
  // How sure we are about WHAT happened (the action) vs. how well we read WHICH product and price.
  const detection = action === "needs_choice" ? 0.4
    : action === "checkout_started" ? Math.min(0.8, 0.6 + checkout.length * 0.05)
    : Math.min(0.95, 0.75 + strongCues * 0.05 + (orderRef ? 0.1 : 0));
  const extraction = Math.min(1, (name ? 0.5 : 0) + (price ? (priceIsEstimate ? 0.25 : 0.4) : 0) + (site ? 0.1 : 0));
  const confidence = Math.min(1, (action === "needs_choice" ? 0.4 : 0.7) + (name ? 0.15 : 0) + (price ? 0.1 : 0) + Math.min(0.05, evidence.length * 0.01));
  return {
    schema: "shopwise.screen-detection/v1",
    action,
    status: action === "needs_choice" ? "needs_confirmation" : "auto_classified",
    product: { name: name?.text ?? null, price: price?.price ?? null, currency: price?.currency ?? null, price_is_estimate: priceIsEstimate },
    quantity: qty >= 1 && qty <= 99 ? qty : 1,
    site,
    product_url: action === "needs_choice" && urlToken ? `https://${urlToken}`.slice(0, 500) : null,
    order_reference: orderRef,
    evidence,
    confidence: Math.round(confidence * 100) / 100,
    detection_confidence: Math.round(detection * 100) / 100,
    extraction_confidence: Math.round(extraction * 100) / 100,
    detected_at: now.toISOString(),
  };
}

const SAVEABLE = ["viewed", "added_to_cart", "removed_from_cart", "wishlisted", "checkout_started", "bought", "subscription", "payment"];

/** Turns a record into the ShopWise API body. confirmation: "user" (the customer pressed Save) or "auto". */
function toApiBody(record, { confirmation = "user" } = {}) {
  if (!SAVEABLE.includes(record.action)) throw new Error("Choose Added to cart or Bought first");
  const name = (record.product?.name ?? "").trim();
  if (name.length < 2) throw new Error("Product name is required");
  return {
    name,
    price: record.product.price ? String(record.product.price) : null,
    currency: record.product.currency ?? "INR",
    site: record.site || null,
    keywords: (record.evidence ?? []).slice(0, 20).map((k) => String(k).slice(0, 40)),
    action: record.action,
    confirmation,
    quantity: record.quantity ?? 1,
    product_url: record.product_url ?? null,
    order_reference: record.order_reference ?? null,
    detection_confidence: record.detection_confidence ?? null,
    extraction_confidence: record.extraction_confidence ?? null,
    source: confirmation === "user" ? "user" : "desktop_ocr",
  };
}

module.exports = { detect, toApiBody, isSensitive, findPrice, inferRupeePrice, moneyCandidates, BOUGHT, ADDED, TRIGGERS };
