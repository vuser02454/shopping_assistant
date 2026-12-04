// Shopping detection for the desktop assistant. Pure functions: OCR lines in, JSON record out.
//
// Action classification (what happened on screen), checked in this order:
//   sensitive          card / CVV / OTP / UPI PIN / net-banking / password screens: NOTHING is read or saved
//   subscription       a subscription / membership was confirmed or renewed
//   bought             order-confirmation text ("order placed", "thank you for your order", ...)
//   payment            a payment confirmation without an order ("payment successful", "transaction successful")
//   removed_from_cart  "removed from cart"
//   wishlisted         "added to wishlist", "saved for later"
//   added_to_cart      cart-confirmation text ("added to cart", "added to bag", ...), or the cart page itself (a cart
//                      address path, or item rows with "Remove" plus a total). Out-of-stock items are never the item.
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
// A cart page: the address bar path, or the page's structure (item rows with Remove + a total + a cart control).
const CART_PATH = /\/(?:view)?(?:cart|basket|bag|trolley)\b|[?&#](?:cart|basket|bag)(?:=open|=1|=true)?(?:&|$|\s)/i;
// A cart drawer / panel: its heading, and the summary that ends its item list.
const CART_HEADING = /^(?:[<‹←]\s*)?(?:my |your |shopping )?(?:cart|bag|basket|trolley)(?:\s*\(\d+\))?$/i;
const CART_SUMMARY = /^(?:bill summary|bill details|item total|sub\s?total|order summary|price details|to pay|grand total|forgot something|proceed to (?:checkout|pay|buy)|checkout|place order|login to proceed)\b/i;
// What sits under a cart item's title: pack size, weight, variant, quantity or a price.
const ITEM_DETAIL = /\b\d+(?:\.\d+)?\s?(?:pack|pcs|pieces?|g|gm|kg|ml|l|ltr|litre|units?|pairs?)\b|\bpack of\b|\b(?:qty|quantity|size|colou?r)\s*:|₹|\brs\.?\s?\d/i;
const REMOVE_BUTTON = /^(remove|delete)$/i;
const CART_TOTAL = /\b(total amount|sub\s?total|order total|cart total|price details|total)\b/i;
const CART_CONTROL = /\b(save for later|place order|proceed to (?:checkout|buy)|checkout|qty|quantity)\b/i;
const ROW_CONTROL = /^(remove|delete|save for later|move to\.?\s*wish\w*)$/i; // OCR: "Move to wishitst"
// A quantity stepper read into the title line: "Hide & Seek Chocolate Chip [- 1 +]".
const STEPPER = /\s*\[?\s*[−–—-]\s*(\d{1,2})\s*\+\s*\]?\s*$/;
// What's left of a stepper / icon OCR couldn't read ("[(==qia]", "=i +]") and a leading "|" from a border.
const cleanItemName = (t) => t.replace(STEPPER, "").replace(/\s+(?:\[[^\]]*\]?|\S*\+\]?)\s*$/, "").replace(/^[|\s]+/, "").trim();
// Optional extras offered with an item (their price is not the item's price) and charges that aren't product prices.
const ADDON = /\b(extended warranty|warranty (?:plan|for)|protection plan|damage protection|insurance|gift ?(?:wrap|wrapping|packaging|box)|care plan|assurance plan|installation)\b/i;
const CHARGE_LINE = /\b(fees?|charges?|tax(?:es)?|gst|vat|delivery|shipping|handling|convenience|discount|coupon|total|subtotal|savings?|you (?:will )?save)\b/i;
const DISCOUNTED = /%|\boff\b|↓/i;
// An item that can't be ordered right now: it is in the cart, but it isn't what the customer is buying.
const UNAVAILABLE = /\b(out of stock|currently unavailable|sold out|no longer available|not available|unavailable)\b/i;
const CONTEXT = ["in stock", "free delivery", "mrp", "inclusive of all taxes", "customer reviews", "ratings", "you save", "deal of the day"];

const PRICE = /(₹|rs\.?|inr|\$|€|£)\s?(\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)/i;
const DOMAIN = /\b((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|co\.in|store|shop|net|org|co|io|example))\b/i;
const NOISE = /^(home|menu|search|account|sign in|login|cart|orders?|help|categories|deals|sort by|filter|returns?|share|qty|quantity|delivery|sold by|see more|reviews?|ratings?|subtotal|total)\b/i;
const CURRENCY = { "₹": "INR", rs: "INR", "rs.": "INR", inr: "INR", $: "USD", "€": "EUR", "£": "GBP", "¥": "JPY" };
const GROUPED_NUMBER = /^\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?$/;

const { analyseScreen, PRODUCT_ROLES } = require("./semantics.cjs");
const { segmentLines, glyphHeight, textHeight } = require("./layout.cjs");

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
        l.top - (prev.top + prev.height) < prev.height * 0.8 && looksLikeFragment(prev.text) && looksLikeFragment(l.text) &&
        sameColumn(prev, l)) {
      out[out.length - 1] = { ...prev, text: `${prev.text.trim()} ${l.text.trim()}`, height: Math.max(prev.height, l.height),
                              confidence: Math.min(prev.confidence, l.confidence) };
    } else out.push(l);
  }
  return out;
}
// Lines without positions (older data) are assumed to be in the same column.
function sameColumn(a, b) {
  if (a.left == null || b.left == null || a.width == null || b.width == null) return true;
  return Math.abs(a.left - b.left) < Math.max(a.height, b.height) * 2;
}
function looksLikeFragment(text) {
  const t = text.trim();
  return /[a-z]/i.test(t) && !PRICE.test(t) && !NOISE.test(t) && !DOMAIN.test(t);
}

// ------------------------------------------------------------------ site + browser chrome
// "amazon.in/cart/..." in the address bar: the domain followed by a path. The most reliable site signal, and everything
// above it (menu bar, tabs, address bar) is browser chrome, never the product.
const URL_LINE = /\b((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|co\.in|store|shop|net|org|co|io|example))\/\S/i;

const URL_LIKE = /\b(?:www\.)?[a-z0-9-]+\.(?:com|in|co\.in|store|shop|net|org|co|io)[^\s]{25,}/i;

function findAddressBar(lines) {
  const pageBottom = Math.max(...lines.map((l) => l.top + l.height), 1);
  const top = [...lines].sort((a, b) => a.top - b.top).filter((l) => l.top < pageBottom * 0.25);
  // OCR sometimes misreads the "/" after the domain ("amazon.infAmazon-..."): a long URL-like token without spaces is
  // the address bar too.
  return top.find((l) => URL_LINE.test(l.text)) ?? top.find((l) => URL_LIKE.test(l.text)) ?? null;
}

// ------------------------------------------------------------------ prices
// Money tokens: a currency mark, or a number written with paise/cents ("1,311.00"). Tesseract reads "₹" as "¥", or as a
// stray leading digit ("21,311.00" next to "1,311.00"); both are repaired and flagged as estimates.
const MONEY = /(₹|\brs\.?|\binr|\$|€|£|¥)?\s?(?<![\w.,])(\d[\d,]*)(\.\d{2})?(?![\d,]|\.\d)/gi;
const VALID_GROUPING = /^(\d+|\d{1,3}(,\d{3})+|\d{1,2}(,\d{2})*,\d{3})$/;
const ITEM_CUE = /\b(qty|quantity|item price|unit price|price|each)\b/i;
const TOTAL_CUE = /\b(sub\s?total|order total|grand total|total|amount payable|you paid|paid)\b/i;
const NOT_THE_PRICE = /\b(m\.?\s?r\.?\s?p|save[sd]?|savings?|discount|off|was|list price|covered|shipping|delivery|charged|refund|cashback|coupon|emi)\b/i;

// Amazon-style prices print paise / cents as small raised digits ("₹149⁰⁰"); OCR reads them as "14900".
// The glyph boxes tell them apart: the last two digits are clearly shorter than the digits before them.
function superscriptCents(line, digits) {
  const w = (line.words ?? []).find((x) => x.text.replace(/[^0-9]/g, "").endsWith(digits) && x.symbols?.length);
  const syms = (w?.symbols ?? []).filter((s) => /\d/.test(s.text) && Array.isArray(s.bbox));
  if (syms.length < 3 || syms.map((s) => s.text).join("") !== digits) return false;
  const h = (s) => s.bbox[3] - s.bbox[1];
  const main = syms.slice(0, -2), tail = syms.slice(-2);
  const mainH = Math.min(...main.map(h));
  return tail.every((s) => h(s) <= mainH * 0.75 && s.bbox[1] <= main[0].bbox[1] + mainH * 0.25);
}

// Sites whose address says which country they sell in (other than India).
const FOREIGN_SITE = /\.(?:co\.uk|uk|de|fr|es|it|nl|eu|ie|jp|cn|au|com\.au|ca|us)$/i;

function moneyCandidates(lines, site, { homeCurrency = null } = {}) {
  const out = [];
  for (const l of lines) {
    let prevEnd = 0;
    const tokens = [...l.text.matchAll(MONEY)].filter((m) => (m[1] || m[3]) && VALID_GROUPING.test(m[2]));
    for (const m of tokens) {
      const before = l.text.slice(prevEnd, m.index);
      prevEnd = m.index + m[0].length;
      const value = Number(m[2].replace(/,/g, "") + (m[3] ?? ""));
      if (!(value > 0)) continue;
      if (!m[3] && /^\d{3,}$/.test(m[2]) && superscriptCents(l, m[2])) {
        out.push({ line: l, top: l.top, symbol: m[1]?.toLowerCase().replace(/\.$/, "") ?? null, int: m[2].slice(0, -2),
                   dec: `.${m[2].slice(-2)}`, score: (ITEM_CUE.test(before) ? 6 : TOTAL_CUE.test(before) ? 3 : 0) - (NOT_THE_PRICE.test(before) ? 5 : 0) -
                   (tokens.length >= 3 ? 3 : 0), superscript: true });
        continue;
      }
      let score = l.lowConfidence ? -1 : 0;
      if (ITEM_CUE.test(before)) score += 6;
      else if (TOTAL_CUE.test(before)) score += 3;
      if (NOT_THE_PRICE.test(before)) score -= 5;
      if (tokens.length >= 3) score -= 3; // a row of prices: a carousel of other products
      out.push({ line: l, top: l.top, symbol: m[1]?.toLowerCase().replace(/\.$/, "") ?? null, int: m[2].replace(/,/g, ""), dec: m[3] ?? "", score,
                 lowConfidence: !!l.lowConfidence });
    }
  }
  // "21,311.00" beside "1,311.00" (or "279.00" beside "₹79"): the leading digit is a misread "₹".
  const sameMoney = (a, b) => a === b || [a, b].every((d) => d === "" || d === ".00");
  for (const c of out) {
    if (c.symbol) continue;
    const twin = out.find((o) => o !== c && o.int === c.int.slice(1) && sameMoney(o.dec, c.dec));
    if (twin && /^[23]/.test(c.int)) { c.int = twin.int; c.repaired = true; }
  }
  // "7900" beside "79" with no glyph sizes to go on: the trailing "00" was the superscript paise.
  for (const c of out) {
    if (c.dec || c.superscript || c.int.length < 3 || !c.int.endsWith("00")) continue;
    if (out.some((o) => o !== c && o.int === c.int.slice(0, -2))) { c.int = c.int.slice(0, -2); c.repaired = true; }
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
    let estimate = !!c.repaired || c.lowConfidence;
    // "¥" is also Tesseract's usual reading of "₹": INR on an Indian site, with no site, or for a customer whose home
    // currency is INR.
    if (c.symbol === "¥") { currency = domestic || !site || homeCurrency === "INR" ? "INR" : "JPY"; estimate = estimate || currency === "INR"; }
    // Tesseract's English model has no "₹": on an Indian site a "£", "€" or "$" in front of a price is a misread "₹".
    else if (domestic && ["£", "€", "$"].includes(c.symbol)) { currency = "INR"; estimate = true; }
    // An Indian customer on a site that isn't clearly foreign (flipkart.com): "£" / "€" are misreads of "₹" too.
    else if (homeCurrency === "INR" && !FOREIGN_SITE.test(site ?? "") && ["£", "€"].includes(c.symbol)) { currency = "INR"; estimate = true; }
    if (!currency) { currency = domestic ? "INR" : homeCurrency; estimate = true; }
    const value = (c.int.replace(/^0+(?=\d)/, "") + c.dec).replace(/\.00$/, "");
    return { ...c, value, currency, estimate, score: c.score + Math.min(2, tops.get(c.int + c.dec).length - 1) };
  });
}

// ------------------------------------------------------------------ names
const DATE_OR_TIME = /\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b|\b\d{1,2}:\d{2}\b/i;
const NOT_A_NAME = new RegExp("\\b(your|you|we|our|is|are|was|were|has|have|been|please|sign in|skip|wait|tracking|arriving|" +
  "delivered|delivery|receipt|savings?|covered|checkout|subtotal|total|sponsored|customers who|related to|page \\d+ of|eligible|" +
  "details|orders?|cart|search|online|shop by|department|categor(?:y|ies)|coupons?|offers?|login|log in)\\b", "i");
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

/** Could this line be a product title? (Form only: semantics.cjs decides WHICH product role it has.) */
// Text OCR invents from a photo or an icon strip ("CTS { As") has few confidently read words; a product name has some.
function hasRealWords(l) {
  if (!l.words?.length || l.words.some((w) => typeof w.confidence !== "number")) return true; // no word detail: can't tell
  return l.words.filter((w) => /^[^a-z]*[a-z][a-z'’-]{2,}/i.test(w.text) && w.confidence >= 60).length >= 2;
}

function isNameCandidate(l) {
  return hasRealWords(l) && looksLikeName(l.text) && !NOT_A_NAME.test(l.text) && !DATE_OR_TIME.test(l.text) && !ORDER_REF.test(l.text) &&
    !BUTTON_END.test(l.text) && !SENTENCE_END.test(l.text) && !UNAVAILABLE.test(l.text) && !ITEM_CONTROL.test(l.text.trim());
}
// Buttons on an item row, not product names.
const ITEM_CONTROL = /^(save for later|buy this now|buy now|move to wishlist|remove|delete|add to cart|add to bag)$/i;

// The product role each action needs. A purchase / payment / subscription takes its name ONLY from a line read as the
// order's item: never a recommendation, a delivery person, a search result or a product merely viewed.
const ROLE_FOR_ACTION = {
  bought: ["PURCHASED_PRODUCT"], payment: ["PURCHASED_PRODUCT"], subscription: ["PURCHASED_PRODUCT"],
  added_to_cart: ["CART_PRODUCT"], removed_from_cart: ["CART_PRODUCT"], checkout_started: ["CART_PRODUCT"],
  wishlisted: ["WISHLIST_PRODUCT", "CART_PRODUCT"], needs_choice: ["VIEWED_PRODUCT"],
};
const MONEY_ACTIONS = new Set(["bought", "payment", "subscription"]);

function pickName(lines, anchor, { hint = true, allowed = () => true } = {}) {
  const hinted = hint ? nameHint(lines) : null;
  if (hinted) return { text: hinted, top: null, hinted: true };
  // Text size relative to the page's body text: a product title is printed larger than the lines around it. Only
  // measured glyph sizes are trusted for this; a line's box height (older OCR data) is inflated by image noise, so
  // without glyph boxes the original, weaker size term is used.
  const glyphs = lines.map(glyphHeight).filter((h) => h != null).sort((a, b) => a - b);
  const body = glyphs[Math.floor(glyphs.length / 2)] || 1;
  const sizeScore = (l) => { const g = glyphHeight(l); return g != null ? 10 * Math.min(2, g / body) : Math.min(6, l.height / 6); };
  const best = lines
    .filter((l) => isNameCandidate(l) && allowed(l))
    .map((l) => {
      let score = l.confidence / 10 + sizeScore(l);
      if (anchor) {
        const d = anchor.top - l.top; // product titles sit just above their price / quantity
        if (d >= 0 && d <= 200) score += 8 - d / 25;
        else if (d < 0 && d > -60) score += 2;
      }
      return { l, score };
    })
    .sort((a, b) => b.score - a.score)[0];
  return best ? { text: best.l.text.trim().replace(/\s+/g, " "), top: best.l.top, line: best.l } : null;
}

/** True when the screen shows payment credentials or secrets. Then nothing on it is read or saved. */
function isSensitive(text) {
  return SENSITIVE.test(text) || CARD_NUMBER.test(text);
}

const LONE_MONEY = /^[^\w]{0,3}(?:₹|rs\.?|\$|€|£|¥)\s?\d[\d,]*(?:\.\d{2})?$/i;

/** Item rows of a cart page. A row ends at its controls (Remove / Save for later); its title is the largest name-like
 *  line just above its price; its price is the row's own price (the selling price after a discount, not the MRP, a
 *  fee or an add-on's); quantity from "Qty: N"; out of stock when the row says so. Add-on blocks (extended warranty,
 *  protection plans, gift wrap) between rows are listed separately. Nothing is invented: a field not read is null. */
function cartItems(page, withLowMoney, { roleOk, site, homeCurrency }) {
  const controls = page.filter((l) => ROW_CONTROL.test(l.text.trim())).sort((a, b) => a.top - b.top);
  const rows = [];
  for (const c of controls) {
    const r = rows.at(-1);
    if (r && c.top - r.top <= 12) r.ctrls.push(c); else rows.push({ top: c.top, ctrls: [c] });
  }
  const items = [], addons = [];
  let prev = -Infinity;
  for (const r of rows) {
    const x0 = Math.min(...r.ctrls.map((c) => c.left ?? 0)) - 250;
    const x1 = Math.max(...r.ctrls.map((c) => (c.left ?? 0) + (c.width ?? 0))) + 50;
    const prev0 = prev;
    const inRows = (l) => l.top > prev + 4 && l.top < r.top - 2;
    const rowWide = withLowMoney.filter(inRows).sort((a, b) => a.top - b.top);
    const region = rowWide.filter((l) => (l.left ?? 0) >= x0 && (l.left ?? 0) <= x1);
    prev = r.top;
    // Add-on blocks: the add-on line and the price under it.
    const addonLines = new Set();
    for (const a of region.filter((l) => ADDON.test(l.text))) {
      addonLines.add(a);
      const priced = region.find((l) => l.top >= a.top && l.top - a.top <= 60 && moneyCandidates([l], site, { homeCurrency }).length);
      if (priced) addonLines.add(priced);
      if (!addons.some((x) => x.name === a.text.trim())) {
        const m = priced ? moneyCandidates([priced], site, { homeCurrency })[0] : null;
        addons.push({ name: a.text.trim(), price: m?.value ?? null, currency: m?.currency ?? null, kind: "ADDON" });
      }
    }
    const body = region.filter((l) => !addonLines.has(l));
    const isPrice = (l) => !addonLines.has(l) && !ADDON.test(l.text) && !CHARGE_LINE.test(l.text) && moneyCandidates([l], site, { homeCurrency }).length > 0;
    const priceLines = body.filter(isPrice);
    const firstPrice = priceLines[0] ?? null;
    const limit = firstPrice ? firstPrice.top : r.top;
    const titles = body.filter((l) => l.top < limit && limit - l.top <= (firstPrice ? 150 : 250) && !l.lowConfidence &&
      isNameCandidate(l) && roleOk(l));
    if (!titles.length) continue;
    const size = (l) => Math.round(textHeight(l));
    const title = titles.sort((a, b) => size(b) - size(a) || a.top - b.top)[0];
    // Price: lines below the title; in a discounted line ("↓5% ₹3,499 ₹3,299") the selling price is the lower one.
    let price = null;
    // The row's own column first (under the title); then the rest of the row's height (a price at the row's right end,
    // level with the title). Summary / charge lines never count.
    const wide = rowWide.filter((l) => !region.includes(l) && isPrice(l) && l.top >= title.top - 4);
    for (const l of [...priceLines.filter((l) => l.top > title.top), ...wide]) {
      const cands = moneyCandidates([l], site, { homeCurrency }).filter((c) => c.score > -3);
      if (!cands.length) continue;
      const pick = DISCOUNTED.test(l.text) && cands.length > 1 ? cands.reduce((a, b) => (Number(b.value) < Number(a.value) ? b : a))
        : cands.at(-1);
      price = pick;
      break;
    }
    // Quantity anywhere in the row, including the controls line ("Qty: 2 | Delete | Save for later").
    const stepper = title.text.match(STEPPER);
    const qtyLine = withLowMoney.find((l) => l.top > title.top - 4 && l.top <= r.top + 4 && l.top > prev0 + 4 && QUANTITY.test(l.text));
    const quantity = qtyLine ? Number(qtyLine.text.match(QUANTITY)[1]) : stepper ? Number(stepper[1]) : 1;
    const available = !body.some((l) => l.top > title.top && UNAVAILABLE.test(l.text));
    const name = cleanItemName(title.text);
    items.push({
      name, brand: brandOf(name, page), price: price?.value ?? null, currency: price?.currency ?? null,
      price_is_estimate: price ? !!price.estimate : false, quantity: quantity >= 1 && quantity <= 99 ? quantity : 1,
      quantity_read: !!(qtyLine || stepper), available, role: "CART_PRODUCT", line: title,
      confidence: Math.round((0.5 + (price ? (price.estimate ? 0.15 : 0.3) : 0) + (qtyLine ? 0.1 : 0) + 0.1) * 100) / 100,
      evidence: ["cart item row (Remove / Save for later)", ...(price ? [`price ${price.value} in the row`] : []),
        ...(qtyLine ? [`quantity ${quantity}`] : []), ...(available ? [] : ["out of stock"])],
    });
  }
  if (!items.length) items.push(...panelItems(page, withLowMoney, { roleOk, site, homeCurrency }));
  // Titles are printed larger than the variant line under them ("Pack of 2, Ink Color - Blue"). A row whose "title" is
  // clearly smaller than the other rows' titles had its real title missed by OCR: that row has no name.
  const sizes = items.map((i) => textHeight(i.line));
  const big = Math.max(0, ...sizes);
  return { items: items.filter((i, k) => items.length < 2 || sizes[k] >= 0.75 * big), addons };
}

/** Cart drawers / panels whose rows have no readable Remove button (a "− 1 +" stepper instead): the item list runs from
 *  the cart heading to its summary; an item is a title line with an item detail under it (pack size, quantity, price).
 *  A title wrapped onto a second line is joined. */
function panelItems(page, withLowMoney, { roleOk, site, homeCurrency }) {
  const head = page.find((l) => CART_HEADING.test(l.text.trim()));
  if (!head) return [];
  const end = page.filter((l) => l.top > head.top && CART_SUMMARY.test(l.text)).sort((a, b) => a.top - b.top)[0];
  const x0 = (head.left ?? 0) - 80;
  const region = withLowMoney.filter((l) => l.top > head.top && l.top < (end?.top ?? Infinity) && (l.left ?? 0) >= x0)
    .sort((a, b) => a.top - b.top);
  const detailBelow = (l) => region.some((o) => o !== l && o.top > l.top && o.top - l.top <= 70 && ITEM_DETAIL.test(o.text));
  const titles = region.filter((l) => !l.lowConfidence && !ADDON.test(l.text) && isNameCandidate(l) && roleOk(l) && detailBelow(l));
  const out = [];
  titles.forEach((t, k) => {
    const next = titles[k + 1]?.top ?? end?.top ?? Infinity;
    const row = region.filter((l) => l.top > t.top && l.top < next);
    // "Kellogg's Corn Flakes Almonds & Honey | Power" + "Breakfast": a short line right under, at the same indent.
    const cont = row.find((l) => l.top - t.top <= 1.8 * Math.max(t.height, 12) && Math.abs((l.left ?? 0) - (t.left ?? 0)) < 15 &&
      !ITEM_DETAIL.test(l.text) && l.text.trim().split(/\s+/).length <= 4 && /^[A-Za-z(&]/.test(l.text.trim()));
    const stepper = t.text.match(STEPPER);
    const base = cleanItemName(t.text);
    const name = cont ? `${base} ${cleanItemName(cont.text)}` : base;
    const priceLine = row.find((l) => !CHARGE_LINE.test(l.text) && !ADDON.test(l.text) && moneyCandidates([l], site, { homeCurrency }).length);
    const cands = priceLine ? moneyCandidates([priceLine], site, { homeCurrency }).filter((c) => c.score > -3) : [];
    const price = cands.length ? cands.at(-1) : null; // "₹144 ₹137": the selling price comes last
    const qtyLine = row.find((l) => QUANTITY.test(l.text) || /^[−–—-]\s*\d{1,2}\s*\+$/.test(l.text.trim()));
    const quantity = qtyLine ? Number(qtyLine.text.match(/\d{1,2}/)[0]) : stepper ? Number(stepper[1]) : 1;
    out.push({
      name, brand: brandOf(name, page), price: price?.value ?? null, currency: price?.currency ?? null,
      price_is_estimate: price ? !!price.estimate : false, quantity: quantity >= 1 && quantity <= 99 ? quantity : 1,
      quantity_read: !!(qtyLine || stepper), available: !row.some((l) => UNAVAILABLE.test(l.text)), role: "CART_PRODUCT", line: t,
      confidence: Math.round((0.45 + (price ? (price.estimate ? 0.15 : 0.3) : 0) + (qtyLine ? 0.1 : 0)) * 100) / 100,
      evidence: ["item in the cart panel", ...(price ? [`price ${price.value}`] : []), ...(qtyLine ? [`quantity ${quantity}`] : [])],
    });
  });
  return out;
}

/** The brand, only when the page shows it apart from the title: "Brand: X", "Visit the X Store", or the title's first
 *  word printed again elsewhere (the logo on the product photo). Otherwise null: a first word alone proves nothing. */
function brandOf(name, lines) {
  const labelled = lines.map((l) => l.text.match(/\b(?:brand\s*[:\-]\s*|visit the\s+)([A-Z][\w&'-]{1,30})/i)?.[1]).find(Boolean);
  if (labelled) return labelled;
  const first = name.match(/^[A-Za-z][A-Za-z&'-]{2,}/)?.[0];
  if (!first) return null;
  const re = new RegExp(`\\b${first}\\b`, "i");
  return lines.some((l) => !l.text.includes(name.slice(0, 20)) && re.test(l.text)) ? first : null;
}

/** The cart page itself: a cart path in the address bar, or item rows with "Remove", a total and a cart control. */
function isCartPage(lines, bar) {
  if (bar && CART_PATH.test(bar.text)) return true;
  const has = (re) => lines.some((l) => re.test(l.text.trim()));
  // A cart drawer over another page: its heading, and its summary below it in the same column.
  const head = lines.find((l) => CART_HEADING.test(l.text.trim()));
  if (head && lines.some((l) => l.top > head.top && CART_SUMMARY.test(l.text.trim()) && Math.abs((l.left ?? 0) - (head.left ?? 0)) < 400)) return true;
  const rowButtons = lines.filter((l) => ROW_CONTROL.test(l.text.trim())).length;
  return (has(REMOVE_BUTTON) || rowButtons >= 2) && has(CART_TOTAL) && has(CART_CONTROL);
}

/** Item rows on a cart page that can be ordered: one per "Remove" button, minus rows that say the item is out of stock. */
function orderableCartRows(lines) {
  const removes = lines.filter((l) => REMOVE_BUTTON.test(l.text.trim())).sort((a, b) => a.top - b.top);
  let prev = -Infinity, n = 0;
  for (const r of removes) {
    if (Math.abs(r.top - prev) < 8) continue; // two readings of the same row
    if (!lines.some((o) => o.top > prev && o.top < r.top && UNAVAILABLE.test(o.text))) n++;
    prev = r.top;
  }
  return n;
}

/** lines: [{ text, top, height, confidence, words? }] from OCR. Returns a JSON-ready record, or null. */
function detect(lines, { now = new Date(), elements = [], homeCurrency = null } = {}) {
  // Lines merged across columns are split first, so image noise next to a price or title doesn't drop it.
  const segmented = segmentLines(lines);
  const usable = mergeWrappedHeadings(segmented.filter((l) => l.confidence >= 55 && l.text.trim()));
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
  const bar = findAddressBar(segmented);
  const cartPage = isCartPage(usable, bar) ? ["cart page"] : [];
  const cues = [bought, paid, subscribed, removed, wished, added, cartPage, checkout, triggers];
  if (!cues.some((c) => c.length)) return null;

  const completed = bought.length || paid.length;
  const action =
    subscribed.length && (completed || find(text, ["subscription confirmed", "subscription activated", "subscription renewed",
      "membership activated", "membership renewed", "welcome to premium"]).length) ? "subscription"
    : bought.length ? "bought"
    : paid.length ? "payment"
    : removed.length ? "removed_from_cart"
    : added.length || cartPage.length ? "added_to_cart" // a cart page's "Saved for later" list is not a wishlist action
    : wished.length ? "wishlisted"
    : checkout.length ? "checkout_started"
    : "needs_choice";
  const site = (bar?.text.match(URL_LINE)?.[1] ?? text.match(DOMAIN)?.[1])?.toLowerCase() ?? null;
  const page = bar ? usable.filter((l) => l.top > bar.top + bar.height + 4) : usable;

  // Semantic roles first: which line is the order's item, which a recommendation, a rider, a status, a price...
  const sem = analyseScreen(page, { action, isCandidate: isNameCandidate, orderRef: ORDER_REF, elements, now });
  const wanted = ROLE_FOR_ACTION[action] ?? [];
  // On a cart page an out-of-stock item is in the cart but is not the item being bought.
  const unavailable = (l) => cartPage.length > 0 && page.some((o) => o.top > l.top && o.top - l.top <= Math.max(120, 8 * l.height) &&
    Math.abs((o.left ?? 0) - (l.left ?? 0)) < 200 && UNAVAILABLE.test(o.text));
  // On a cart page an item's name sits at the top of its row, above the row's own controls (Remove, Save for later).
  // Offer banners ("Get ₹1,500 Welcome Voucher", "Apply now") have no such row; a variant line ("Pack of 2, Blue") is
  // below the row's title.
  const rowControls = cartPage.length ? page.filter((o) => ROW_CONTROL.test(o.text.trim())) : [];
  const inItemRow = (l) => rowControls.some((c) => c.top > l.top && c.top - l.top <= 300 &&
    (c.left ?? 0) < (l.left ?? 0) + (l.width ?? 0) && (c.left ?? 0) + (c.width ?? 0) > (l.left ?? 0) - 200);
  const roleOk = (l) => wanted.includes(sem.roleOf(l)?.role) && !unavailable(l);
  const rowTitleAbove = (l) => page.some((o) => o !== l && o.top < l.top && l.top - o.top <= 3 * Math.max(o.height, l.height) &&
    Math.abs((o.left ?? 0) - (l.left ?? 0)) < 40 && roleOk(o) && isNameCandidate(o));
  const allowed = (l) => roleOk(l) && (!cartPage.length || (inItemRow(l) && !rowTitleAbove(l)));

  // Name and price help each other: the title sits just above the item's price / quantity line. Prices of
  // recommendations, search results and product grids are not this product's price.
  // A price read with low confidence (a "₹160" beside a quantity dropdown) is still a price, but only as an estimate.
  const lowMoney = segmented.filter((l) => l.confidence >= 25 && l.confidence < 55 && LONE_MONEY.test(l.text.trim()) &&
    (!bar || l.top > bar.top + bar.height + 4)).map((l) => ({ ...l, lowConfidence: true }));
  const money = moneyCandidates([...page.filter((l) => !sem.offTarget(l)), ...lowMoney], site, { homeCurrency })
    .sort((a, b) => b.score - a.score || a.top - b.top);
  const anchor = money.find((c) => c.score >= 3) ?? money[0] ?? null;
  // A sentence naming the product ("X was removed from cart", "Products related to X") is read only for cart-type
  // actions: on a confirmation screen the name has to be the order's item.
  let name = pickName(page, anchor, { hint: !MONEY_ACTIONS.has(action), allowed });
  // A cart page: every item row is read on its own (title, price, quantity, in stock or not), apart from add-ons
  // (warranty, protection, gift wrap) and charges. One orderable item: that's the item. Several: the cart doesn't say
  // which was just added, so the record lists them all (flow.cjs matches the product page viewed just before; the
  // panel lets the customer pick one) and names none. An "Added to cart: <item>" message names the item itself.
  const justAdded = added.some((c) => !["proceed to checkout", "go to cart"].includes(c));
  const cart = cartPage.length ? cartItems(page, [...page, ...lowMoney], { roleOk: (l) => !sem.offTarget(l) && wanted.includes(sem.roleOf(l)?.role), site, homeCurrency }) : null;
  let cartItem = null;
  if (cart && !justAdded && !name?.hinted) {
    const orderable = cart.items.filter((i) => i.available);
    cartItem = orderable.length === 1 ? orderable[0] : null;
    name = cartItem ? { text: cartItem.name, line: cartItem.line, top: cartItem.line.top } : null;
  }
  const nameEntity = name?.line ? sem.roleOf(name.line) : null;
  if (name?.hinted) {
    sem.semantic.entities.push({ id: `e${sem.semantic.entities.length + 1}`, text: name.text, role: wanted[0], confidence: 0.8,
      source: "ocr_text", evidence: ["product named in a cart / removal sentence"], frame: { at: now.toISOString(), top: null } });
  }
  const productRole = name ? (nameEntity?.role ?? wanted[0]) : null;
  const productRoleConfidence = name ? (nameEntity?.confidence ?? 0.8) : null;
  for (const c of money) {
    const d = name?.top == null ? null : c.top - name.top;
    if (d != null && d >= 0 && d <= 150) c.score += 3;
  }
  const best = money.sort((a, b) => b.score - a.score || a.top - b.top)[0];
  // Which item's price it is is unknown when the item is: no price rather than another item's, a banner's or the total.
  const noCartItem = cartPage.length > 0 && !name; // a banner's "₹1,500" or the cart total isn't the item's price
  let price = best && !noCartItem ? { price: best.value, currency: best.currency } : null;
  let priceIsEstimate = best?.estimate ?? false;
  if (cartItem) { // the row's own price, or none: never another row's, an add-on's or the total
    price = cartItem.price ? { price: cartItem.price, currency: cartItem.currency } : null;
    priceIsEstimate = cartItem.price_is_estimate;
  }
  if (!price && !noCartItem) {
    const guess = inferRupeePrice(lines);
    if (guess) { price = { price: guess, currency: "INR" }; priceIsEstimate = true; }
  }

  const orderRef = ["bought", "payment", "subscription"].includes(action) ? text.match(ORDER_REF)?.[1] ?? null : null;
  // A cart whose item isn't known has no quantity of its own (one row's "Qty: 2" isn't the record's).
  const qty = cartItem ? cartItem.quantity : cart ? 1 : Number(text.match(QUANTITY)?.[1] ?? 1);
  const brand = cartItem ? cartItem.brand : name?.text ? brandOf(name.text, page) : null;
  // Fields shown to the customer as "please check": read approximately, or not read at all.
  const uncertain = [
    ...(name && priceIsEstimate ? ["price"] : []), ...(name && !price ? ["price"] : []),
    ...(cartItem && !cartItem.quantity_read ? ["quantity"] : []),
  ];
  const urlToken = bar?.text.match(/\b((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z.]{2,6}\/\S+)/i)?.[1] ?? null;

  const evidence = [...bought, ...paid, ...subscribed, ...removed, ...wished, ...added, ...cartPage, ...checkout, ...triggers, ...find(text, CONTEXT)];
  const strongCues = [bought, paid, subscribed, removed, wished, added, cartPage].reduce((n, c) => n + c.length, 0);
  // How sure we are about WHAT happened (the action) vs. how well we read WHICH product and price.
  const detection = action === "needs_choice" ? 0.4
    : action === "checkout_started" ? Math.min(0.8, 0.6 + checkout.length * 0.05)
    : Math.min(0.95, 0.75 + strongCues * 0.05 + (orderRef ? 0.1 : 0));
  const extraction = Math.min(1, (name ? 0.5 : 0) + (price ? (priceIsEstimate ? 0.25 : 0.4) : 0) + (site ? 0.1 : 0));
  const confidence = Math.min(1, (action === "needs_choice" ? 0.4 : 0.7) + (name ? 0.15 : 0) + (price ? 0.1 : 0) + Math.min(0.05, evidence.length * 0.01));
  return {
    schema: "shopwise.screen-detection/v1",
    action,
    // A purchase screen whose item could not be told apart from recommendations / delivery details asks the customer.
    status: action === "needs_choice" || (MONEY_ACTIONS.has(action) && !name) ? "needs_confirmation" : "auto_classified",
    product: { name: name?.text ?? null, price: price?.price ?? null, currency: price?.currency ?? null, price_is_estimate: priceIsEstimate },
    quantity: qty >= 1 && qty <= 99 ? qty : 1,
    brand,
    uncertain_fields: uncertain,
    // Cart pages: every item row, and the add-ons offered with them (never product prices).
    ...(cart ? { items: cart.items.map(({ line, ...i }) => i), addons: cart.addons } : {}),
    site,
    product_url: action === "needs_choice" && urlToken ? `https://${urlToken}`.slice(0, 500) : null,
    order_reference: orderRef,
    evidence,
    confidence: Math.round(confidence * 100) / 100,
    detection_confidence: Math.round(detection * 100) / 100,
    extraction_confidence: Math.round(extraction * 100) / 100,
    product_role: productRole,
    product_role_confidence: productRoleConfidence,
    product_role_source: name ? "this_screen" : null,
    semantic: sem.semantic,
    detected_at: now.toISOString(),
  };
}

const SAVEABLE = ["viewed", "added_to_cart", "removed_from_cart", "wishlisted", "checkout_started", "bought", "subscription", "payment"];

/** Turns a record into the ShopWise API body. confirmation: "user" (the customer pressed Save) or "auto". */
function toApiBody(record, { confirmation = "user" } = {}) {
  if (!SAVEABLE.includes(record.action)) throw new Error("Choose Added to cart or Bought first");
  const name = (record.product?.name ?? "").trim();
  if (name.length < 2) throw new Error("Product name is required");
  if (record.product_role && !PRODUCT_ROLES.has(record.product_role) && record.product_role !== "UNKNOWN") {
    throw new Error(`"${name}" was read as ${record.product_role}, not a product`);
  }
  return {
    name,
    price: record.product.price ? String(record.product.price) : null,
    currency: record.product.currency ?? "INR",
    site: record.site || null,
    keywords: (record.evidence ?? []).slice(0, 20).map((k) => String(k).slice(0, 40)),
    action: record.action,
    confirmation,
    quantity: record.quantity ?? 1,
    brand: record.brand ? String(record.brand).slice(0, 80) : null,
    product_url: record.product_url ?? null,
    order_reference: record.order_reference ?? null,
    detection_confidence: record.detection_confidence ?? null,
    extraction_confidence: record.extraction_confidence ?? null,
    source: confirmation === "user" ? "user" : "desktop_ocr",
    // Which product role the name was read with, and from which frame. The server auto-confirms a purchase only
    // for a PURCHASED_PRODUCT read on the confirmation screen itself.
    product_role: record.product_role ?? null,
    product_role_confidence: record.product_role_confidence ?? null,
    product_role_source: record.product_role_source ?? null,
  };
}

module.exports = { isCartPage, detect, toApiBody, isSensitive, isNameCandidate, findPrice, inferRupeePrice, moneyCandidates, ROLE_FOR_ACTION, BOUGHT, ADDED, TRIGGERS };
