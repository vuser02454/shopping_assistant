// Pure helpers for the on-screen shopping assistant: decide whether recognised screen
// text looks like shopping, and pull out the most likely product name and price.
// Runs entirely in the browser; nothing here talks to the network.

export type OcrWord = { text: string; confidence: number; symbols: { text: string; confidence: number }[] };
export type OcrLine = { text: string; height: number; top: number; confidence: number; words?: OcrWord[] };

export type Detection = {
  isShopping: boolean;
  keywords: string[];
  name: string | null;
  price: string | null;
  priceIsGuess: boolean; // true when the currency symbol could not be read and the price was inferred
  currency: string | null;
  site: string | null;
  sensitive?: boolean; // card / OTP / password / banking screen: nothing was read from it
};

// Screens with payment credentials or secrets are never read (same rule as the desktop assistant).
const SENSITIVE = /\b(card number|cvv|cvc|expiry date|expiration date|name on card|mm\s*\/\s*yy|upi pin|enter (?:the |your )?otp|one[- ]time password|otp (?:sent|has been sent)|net\s?banking|ifsc|account number|password|passcode|security code)\b/i;
const CARD_NUMBER = /\b(?:\d{4}[ -]){3}\d{4}\b/;

export function isSensitive(text: string): boolean {
  return SENSITIVE.test(text) || CARD_NUMBER.test(text);
}

// Phrases that signal a shopping page. "shopping" itself counts on its own.
export const SHOPPING_PHRASES = [
  "shopping", "add to cart", "add to bag", "add to basket", "buy now", "checkout", "check out", "in stock",
  "out of stock", "free delivery", "deal of the day", "add to wishlist", "mrp", "inclusive of all taxes",
  "you save", "ratings", "customer reviews", "order now", "cart",
];

const PRICE = /(₹|rs\.?|inr|\$|€|£)\s?(\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)/i;
const DOMAIN = /\b((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|co\.in|store|shop|net|org|co|io))\b/i;
const NOISE = /^(home|menu|search|account|sign in|login|cart|orders?|help|categories|deals|sort by|filter|returns?|share|qty|quantity|delivery|sold by|see more|reviews?|ratings?)\b/i;

const CURRENCY: Record<string, string> = { "₹": "INR", rs: "INR", "rs.": "INR", inr: "INR", $: "USD", "€": "EUR", "£": "GBP" };

export function findKeywords(text: string): string[] {
  const lower = text.toLowerCase();
  return SHOPPING_PHRASES.filter((p) => new RegExp(`\\b${p.replace(/ /g, "\\s+")}\\b`).test(lower));
}

export function findPrice(text: string): { price: string; currency: string } | null {
  const m = text.match(PRICE);
  if (!m) return null;
  return { price: m[2].replace(/,/g, ""), currency: CURRENCY[m[1].toLowerCase()] ?? "INR" };
}

const GROUPED_NUMBER = /^\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?$/;

/**
 * The English OCR model has no "₹" glyph, so "₹2,299" is usually read as "32,299" or "22,299":
 * a low-confidence word whose first digit is its least confident character. Strip that digit.
 */
export function inferRupeePrice(lines: OcrLine[]): string | null {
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

function looksLikeName(text: string): boolean {
  const t = text.trim();
  const words = t.split(/\s+/).filter((w) => /[a-z]/i.test(w));
  if (t.length < 6 || t.length > 140 || words.length < 2) return false;
  if (NOISE.test(t) || PRICE.test(t) || DOMAIN.test(t)) return false;
  if (findKeywords(t).length && words.length <= 4) return false; // a button label, not a product
  const letters = (t.match(/[a-z]/gi) ?? []).length;
  return letters / t.length > 0.6;
}

/**
 * Shopping = the word "shopping", or a price plus at least one shopping phrase, or two or more phrases.
 * Product name = the largest readable line that sits above (or near) the first price.
 */
export function analyse(lines: OcrLine[]): Detection {
  if (isSensitive(lines.map((l) => l.text).join("\n"))) {
    return { isShopping: false, keywords: [], name: null, price: null, priceIsGuess: false, currency: null, site: null, sensitive: true };
  }
  const usable = lines.filter((l) => l.confidence >= 55 && l.text.trim());
  const text = usable.map((l) => l.text).join("\n");
  const keywords = findKeywords(text);
  const priceLine = usable.find((l) => PRICE.test(l.text));
  let priceInfo: { price: string; currency: string } | null = priceLine ? findPrice(priceLine.text) : null;
  let priceIsGuess = false;
  if (!priceInfo) {
    const guess = inferRupeePrice(lines);
    if (guess) {
      priceInfo = { price: guess, currency: "INR" };
      priceIsGuess = true;
    }
  }
  const isShopping = keywords.includes("shopping") || (!!priceInfo && keywords.length >= 1) || keywords.length >= 2;

  let name: string | null = null;
  if (isShopping) {
    const candidates = usable.filter((l) => looksLikeName(l.text));
    const anchor = priceLine?.top ?? Infinity;
    const scored = candidates.map((l) => {
      const above = l.top <= anchor;
      const distance = Number.isFinite(anchor) ? Math.abs(anchor - l.top) : 0;
      return { l, score: l.height * (above ? 1.5 : 1) - distance * 0.02 };
    });
    scored.sort((a, b) => b.score - a.score);
    name = scored[0]?.l.text.trim().replace(/\s+/g, " ") ?? null;
  }
  return {
    isShopping,
    keywords,
    name,
    price: priceInfo?.price ?? null,
    priceIsGuess,
    currency: priceInfo?.currency ?? null,
    site: text.match(DOMAIN)?.[1]?.toLowerCase() ?? null,
  };
}
