// Semantic roles on a shopping screen. Pure functions: OCR lines in, entities + relationships out (JSON-ready).
//
// Runs inside detect() BEFORE any product is extracted: a product name may only come from a line whose role fits the
// action on screen (an order confirmation needs a PURCHASED_PRODUCT, a cart screen a CART_PRODUCT, ...). Text alone
// never decides the role ("Katsu Curry" can be an order item, a recommendation or a search result). The evidence is:
//   1. the line's own form       sentence about an agent ("<X> is on the way"), status, ETA, order ID, price, quantity
//   2. its section               the nearest section heading above it ("You might also like", "Your order", "Your rider")
//   3. layout                    item rows (a quantity next to the name), grids (several titles side by side)
//   4. other elements            a standalone "Whiskers the Cat" that is the subject of "... is on the way" elsewhere
//   5. the screen's action       from detect() (confirmation / cart / checkout / product page)
//   6. element-detector boxes    optional (offline evaluation only; the ML detector is experiment-only)
// Frames before and after are handled by flow.cjs (identity carried from the product / cart page).
// Section headings and status sentences are generic interface vocabulary, not site names, selectors or person names.
// When the evidence does not separate two roles the entity is UNKNOWN with its alternatives listed: the caller then
// asks the customer instead of guessing.

const { textHeight } = require("./layout.cjs");

const SCHEMA = "shopwise.screen-semantics/v1";

const PRODUCT_ROLES = new Set(["PURCHASED_PRODUCT", "VIEWED_PRODUCT", "PRODUCT_RECOMMENDATION", "WISHLIST_PRODUCT",
  "CART_PRODUCT", "SEARCH_RESULT_PRODUCT"]);
const ROLES = [...PRODUCT_ROLES,
  "ORDER_CONFIRMATION", "ORDER_STATUS", "ORDER_ID", "PAYMENT_STATUS", "PAYMENT_AMOUNT", "REFUND_INFORMATION",
  "DELIVERY_PERSON", "RIDER_NAME", "DELIVERY_STATUS", "DELIVERY_ADDRESS", "ESTIMATED_DELIVERY_TIME", "TRACKING_INFORMATION",
  "MERCHANT_NAME", "STORE_NAME", "BRAND_NAME",
  "ADVERTISEMENT", "NAVIGATION_ELEMENT", "USER_PROFILE", "QUANTITY", "PRICE", "UNKNOWN"];

// ------------------------------------------------------------------ section headings
// A heading opens a section that runs down to the next heading. BREAK ends a product section without opening one.
const SECTIONS = [
  ["RECOMMENDATION", /\b(you (?:might|may|could) (?:also )?(?:like|enjoy|love)|recommended|recommendations?|similar (?:items|products|to)|(?:customers|people|shoppers) (?:who )?(?:also )?(?:bought|viewed|liked|ordered)|frequently bought|related (?:items|products)|products related to|inspired by|people (?:also|who)|more (?:like this|from|to explore|items)|try (?:these|something)|hungry (?:again|for more)|top picks|picks for you|popular (?:near|items|now|picks)|trending|best ?sellers|order (?:it )?again|buy (?:it )?again|complete your|add more items|don'?t forget|you missed|before you go|sponsored products)\b/i],
  ["SEARCH", /\b(results? for|search results|showing (?:\d+ )?results|\d[\d,]* (?:results|items found)|did you mean)\b/i],
  ["WISHLIST", /\b(your (?:wishlist|wish list|favourites|favorites)|my (?:wishlist|wish list|favourites|favorites)|saved items|saved for later)\b/i],
  ["CART", /\b(your (?:cart|bag|basket|trolley)|shopping (?:cart|bag|basket)|items? in (?:your )?(?:cart|bag|basket)|cart subtotal)\b/i],
  ["ORDER_ITEMS", /\b(your order|order (?:summary|details|items)|items? (?:in|from) (?:your|this) order|your items|items ordered|you ordered|in this order|what you (?:ordered|bought)|order contents|item\(s\))\b/i],
  ["DELIVERY", /\b(your (?:rider|driver|courier|delivery (?:partner|executive|agent|person|hero))|delivery (?:partner|executive|agent|person) details|rider details|driver details|meet your|live tracking)\b/i],
  ["BREAK", /\b(bill details|price details|payment (?:details|method|summary|info)|delivery address|shipping address|delivery instructions|need help|help (?:centre|center)|rate (?:your|this)|how was|order total|grand total)\b/i],
];

function sectionHeading(line) {
  const t = line.text.trim();
  const words = t.split(/\s+/).length;
  for (const [kind, re] of SECTIONS) {
    const m = t.match(re);
    if (!m) continue;
    // A delivery-agent heading starts the line ("Your rider", "Delivery partner details"); "Tip your delivery
    // partner" or "... will go directly to your delivery partner" is a prompt, not a rider card.
    if (kind === "DELIVERY" && t.slice(0, m.index).replace(/[^a-z0-9]/gi, "").length > 0) continue;
    if (words <= 7 || m.index <= 3) return kind;
  }
  return null;
}

// ------------------------------------------------------------------ line forms
const AGENT_NOUN = /\b(rider|driver|courier|delivery (?:partner|executive|agent|person|hero|boy|guy)|valet|shopper|dasher|captain|postman|carrier)s?\b/i;
const VENUE_NOUN = /\b(kitchen|restaurant|store|shop|seller|merchant|chef|cook|warehouse|pharmacy|bakery|cafe|outlet)\b/i;
const SHIPMENT = /^(?:your|the|this|my|our)?\s*(?:whole |entire |food |grocery )?(order|package|parcel|shipment|delivery|items?|food|meal|groceries|everything|it|they)\b/i;
const DELIVERY_PREDICATE = "(?:\\s+(?:is|are|'s|has|have|will be|just|now)){0,2}\\s+(?:on (?:the|their|his|her|its) way|arriving|almost (?:there|here)|nearby|close by|heading (?:to you|your way|over)|picked up|picking up|out for delivery|at your (?:door|doorstep|location|gate|building)|delivering|en route|waiting outside)\\b";
const AGENT_SENTENCE = new RegExp(`^(.{2,60}?)${DELIVERY_PREDICATE}`, "i");
const AGENT_IS_ROLE = /^(.{2,60}?)\s+(?:is|will be)\s+(?:your|the)\s+(?:rider|driver|courier|delivery (?:partner|executive|agent|person|hero))\b/i;
const AGENT_WILL_DELIVER = /^(.{2,60}?)\s+(?:will deliver|is delivering|delivers|will bring|is bringing)\b/i;
const AGENT_LABEL = /^(?:your\s+)?(?:rider|driver|courier|delivery (?:partner|executive|agent|person|hero))\s*[:,\-–]\s*(.{2,60})$/i;

const ORDER_CONFIRMED = /\b(order (?:confirmed|placed|received|accepted|successful|complete)|thank(?:s| you) for (?:your order|shopping|ordering)|order has been placed|purchase complete|your order is confirmed)\b/i;
const ORDER_STATUS = /\b(preparing|being prepared|cooking|is cooking|packed|packing|being packed|processing|accepted|dispatched|shipped|ready for (?:pickup|collection)|cancelled|canceled|on hold|confirmed by)\b/i;
const PAYMENT_STATUS = /\b(payment (?:successful|received|complete|completed|failed|pending|declined|confirmed)|paid (?:via|using|with|successfully|by)|transaction (?:successful|failed|complete)|paid online|cash on delivery|pay on delivery)\b/i;
const REFUND = /\brefund(?:ed|s|ing)?\b/i;
const ETA = /\b(\d+\s*(?:-|–|to)?\s*\d*\s*(?:min|mins|minutes|hr|hrs|hours)\b|eta\b|arriv(?:ing|es?) (?:in|by|today|tomorrow|on|at)|expected (?:by|on|delivery|arrival)|estimated (?:delivery|arrival|time)|deliver(?:y|ed)? (?:by|on|today|tomorrow|in))/i;
const DELIVERY_STATUS = /\b(out for delivery|delivered|on (?:the|its) way|in transit|arriving|track(?:ing)? (?:your )?(?:order|package|shipment)|with the (?:driver|rider|courier)|picked up|reached|nearby)\b/i;
const TRACKING = /\b(tracking (?:id|number|no\.?|code)|awb|consignment (?:no|number)|track(?:ing)? #)\b/i;
const ADDRESS = /\b(deliver(?:ing|y)? to|delivery address|shipping address|ship(?:ping)? to|deliver here|drop[- ]off)\b/i;
const ADVERT = /\b(sponsored|advertisement|promoted|\bad\b)\b/i;
const PROFILE = /(?:^|\s)(?:hello|hi|hey),?\s+[a-z]|\b(sign in|log in|my account|your account|account (?:&|and) lists|my profile)\b/i;
const MERCHANT = /\b(?:sold by|seller|shipped by|fulfilled by|restaurant|store|outlet)\s*[:\-–]?\s+([a-z0-9][^|]{1,60}?)\s*$/i;
const MONEY = /(?:₹|\brs\.?|\binr|\$|€|£|¥)\s?\d|\b\d[\d,]*\.\d{2}\b/i;
const MONEY_ALL = /(?:₹|\brs\.?|\binr|\$|€|£|¥)\s?\d[\d,]*(?:\.\d{1,2})?|\b\d[\d,]*\.\d{2}\b/gi;
const TOTAL = /\b(sub\s?total|order total|grand total|total|amount (?:payable|paid|charged)|you paid|to pay|paid)\b/i;
const QTY = /\b(?:qty|quantity)\s*[:.]?\s*\d|(?:^|\s)[x×]\s?\d{1,2}\b|\b\d{1,2}\s?[x×](?:\s|$)/i;
const NAV = /^(home|menu|search|account|sign in|login|cart|orders?|help|categories|deals|back|view all|see all|see more|show more|keep shopping|continue shopping|go to cart|share|filter|sort by)\b/i;
const BUTTON_END = /[>›→»]\s*\)?\s*$/;

const wordsOf = (s) => (s ?? "").toLowerCase().match(/[a-z0-9]+/g) ?? [];
function similar(a, b) {
  const wa = new Set(wordsOf(a)), wb = new Set(wordsOf(b));
  if (!wa.size || !wb.size) return false;
  let shared = 0;
  for (const w of wa) if (wb.has(w)) shared++;
  return shared / Math.min(wa.size, wb.size) >= 0.8 && shared / Math.max(wa.size, wb.size) >= 0.5;
}
const clean = (s) => s.replace(/^[^a-z0-9]+/i, "").replace(/[\s,;:.!|-]+$/, "").replace(/\s+/g, " ").trim();

/** A short noun phrase that could name a person or agent: no digits, prices, units or shipment words. */
function couldBeAgentName(s) {
  const t = clean(s);
  const w = t.split(/\s+/);
  return w.length >= 1 && w.length <= 5 && /^[a-z]/i.test(t) && !/\d/.test(t) && !MONEY.test(t) && !SHIPMENT.test(t) &&
    !/^(?:your|my|our|the order)\b/i.test(t) && !VENUE_NOUN.test(t);
}

/** A delivery sentence: who / what is coming. Returns { role, person?, item?, evidence } or null. */
function deliverySentence(text) {
  const t = clean(text);
  const label = t.match(AGENT_LABEL);
  if (label && couldBeAgentName(label[1])) return { role: "DELIVERY_STATUS", person: clean(label[1]), evidence: "labelled as the delivery agent" };
  for (const re of [AGENT_IS_ROLE, AGENT_WILL_DELIVER, AGENT_SENTENCE]) {
    const m = t.match(re);
    if (!m) continue;
    let subject = clean(m[1]);
    // "Delivery partner Arjun is on the way" names an agent even though it starts with "delivery".
    if (SHIPMENT.test(subject) && !AGENT_NOUN.test(subject)) return { role: "DELIVERY_STATUS", evidence: "shipment status sentence" }; // "Your order is on the way"
    // "Your Katsu Curry is on the way": the order's item is named, not a person.
    const owned = subject.match(/^(?:your|my|our)\s+(.+)$/i);
    if (owned && !AGENT_NOUN.test(owned[1])) return { role: "DELIVERY_STATUS", item: clean(owned[1]), evidence: "status sentence names an item of the order" };
    if (VENUE_NOUN.test(subject) && !AGENT_NOUN.test(subject)) return { role: "ORDER_STATUS", evidence: "merchant / kitchen status sentence" };
    const agent = subject.match(AGENT_NOUN);
    if (agent) {
      // "Your rider Whiskers the Cat is on the way": the words after the agent noun name the agent.
      const rest = clean(subject.slice(agent.index + agent[0].length).replace(/^[,:\-–\s]+/, ""));
      return rest && couldBeAgentName(rest)
        ? { role: "DELIVERY_STATUS", person: rest, evidence: "delivery agent named in a status sentence" }
        : { role: "DELIVERY_STATUS", agentNoun: true, evidence: "delivery agent status sentence" };
    }
    if (couldBeAgentName(subject)) return { role: "DELIVERY_STATUS", person: subject, evidence: "subject of a delivery sentence" };
    return { role: "DELIVERY_STATUS", evidence: "delivery sentence" };
  }
  return null;
}

/** Role from the line's own form (no context), or null when the line could be a product title / anything else. */
function intrinsicRole(line, orderRef) {
  const t = line.text.trim();
  if (orderRef?.test(t)) return { role: "ORDER_ID", confidence: 0.9, evidence: ["order / transaction reference"] };
  if (TRACKING.test(t)) return { role: "TRACKING_INFORMATION", confidence: 0.85, evidence: ["tracking reference"] };
  if (PAYMENT_STATUS.test(t)) return { role: "PAYMENT_STATUS", confidence: 0.85, evidence: ["payment status"] };
  if (REFUND.test(t)) return { role: "REFUND_INFORMATION", confidence: 0.8, evidence: ["refund"] };
  const sentence = deliverySentence(t);
  if (sentence) return { role: sentence.role, confidence: 0.8, evidence: [sentence.evidence], sentence };
  if (ORDER_CONFIRMED.test(t)) return { role: "ORDER_CONFIRMATION", confidence: 0.9, evidence: ["order confirmation text"] };
  if (ADDRESS.test(t)) return { role: "DELIVERY_ADDRESS", confidence: 0.75, evidence: ["delivery address"] };
  if (ETA.test(t) && !MONEY.test(t)) return { role: "ESTIMATED_DELIVERY_TIME", confidence: 0.75, evidence: ["delivery time"] };
  if (DELIVERY_STATUS.test(t)) return { role: "DELIVERY_STATUS", confidence: 0.75, evidence: ["delivery status"] };
  if (ORDER_STATUS.test(t) && t.split(/\s+/).length <= 8) return { role: "ORDER_STATUS", confidence: 0.7, evidence: ["order status"] };
  if (ADVERT.test(t)) return { role: "ADVERTISEMENT", confidence: 0.75, evidence: ["sponsored / ad label"] };
  if (PROFILE.test(t)) return { role: "USER_PROFILE", confidence: 0.7, evidence: ["account / greeting"] };
  const merchant = t.match(MERCHANT);
  if (merchant) return { role: "MERCHANT_NAME", confidence: 0.7, evidence: ["seller / store label"], text: clean(merchant[1]) };
  if (MONEY.test(t)) {
    if (TOTAL.test(t)) return { role: "PAYMENT_AMOUNT", confidence: 0.75, evidence: ["total / amount paid"] };
    if (QTY.test(t)) return { role: "QUANTITY", confidence: 0.75, evidence: ["quantity with item price"] };
    return { role: "PRICE", confidence: 0.7, evidence: ["price"] };
  }
  if (QTY.test(t) && t.split(/\s+/).length <= 3) return { role: "QUANTITY", confidence: 0.75, evidence: ["quantity"] };
  if (NAV.test(t) || (BUTTON_END.test(t) && t.split(/\s+/).length <= 4)) return { role: "NAVIGATION_ELEMENT", confidence: 0.6, evidence: ["navigation / button"] };
  return null;
}

const STATUS_ROLES = new Set(["ORDER_CONFIRMATION", "ORDER_STATUS", "DELIVERY_STATUS", "ESTIMATED_DELIVERY_TIME", "PAYMENT_STATUS"]);

const SCREEN_OF_ACTION = {
  bought: "order_confirmation", payment: "payment_confirmation", subscription: "subscription_confirmation",
  added_to_cart: "cart", removed_from_cart: "cart", checkout_started: "checkout", wishlisted: "wishlist",
  needs_choice: "product_page", viewed: "product_page",
};
const CONFIRMATION = new Set(["order_confirmation", "payment_confirmation", "subscription_confirmation"]);

const overlapX = (a, b) => a.left == null || b.left == null || a.width == null || b.width == null ||
  Math.min(a.left + a.width, b.left + b.width) - Math.max(a.left, b.left) > 0;
const sameRow = (a, b) => Math.abs(a.top - b.top) < Math.max(a.height, b.height) * 0.6;

function inBox(line, box) {
  if (line.left == null || line.width == null) return false;
  const [x0, y0, x1, y1] = box;
  const ov = (a0, a1, b0, b1) => Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));
  return ov(line.top, line.top + line.height, y0, y1) >= 0.5 * line.height && ov(line.left, line.left + line.width, x0, x1) > 0;
}

/**
 * lines: usable OCR lines of the page (browser chrome removed). opts:
 *   action       detect()'s action for the screen
 *   isCandidate  (line) => true when the line could be a product title (detect.cjs owns that test)
 *   orderRef     RegExp for order / transaction references
 *   elements     optional [{ label, box: [x0,y0,x1,y1], score }] from the element detector (offline only)
 *   now          Date of the frame
 * Returns { semantic (JSON), roleOf(line) -> entity | null, offTarget(line) -> true for recommendation / search / grid lines }.
 */
function analyseScreen(lines, { action, isCandidate = () => false, orderRef = null, elements = [], now = new Date() } = {}) {
  const screen = SCREEN_OF_ACTION[action] ?? "unknown";
  const sorted = [...lines].sort((a, b) => a.top - b.top);
  const frameAt = now.toISOString();
  const entities = [];
  const byLine = new Map();
  let n = 0;
  const add = (line, e) => {
    const ent = {
      id: `e${++n}`, text: e.text ?? clean(line.text), role: e.role, confidence: Math.round(Math.min(0.99, e.confidence) * 100) / 100,
      ...(e.alternatives?.length ? { alternatives: e.alternatives } : {}),
      source: e.source, evidence: e.evidence,
      frame: { at: frameAt, top: line.top, ...(line.left != null ? { left: line.left } : {}) },
    };
    entities.push(ent);
    return ent;
  };

  // 1. the line's own form
  const intrinsic = new Map();
  for (const l of sorted) { const r = intrinsicRole(l, orderRef); if (r) intrinsic.set(l, r); }

  // 2. sections, from headings. A status sentence that merely contains a cue ("Rider picked up your order",
  //    "Thank you for your order!") is not a heading, and neither is an item of a menu row ("Bestsellers" between
  //    "Grocery & Gourmet Foods" and "Snack Foods"): 4+ separate segments on one baseline are navigation.
  // OCR may merge neighbouring menu items ("Coffee & Beverages Spices & Masalas"), so only the tested line has to be
  // short; a product card in a row of cards has a price under it, a menu item doesn't.
  const priceUnder = (l) => sorted.some((o) => o.top > l.top && o.top - l.top <= Math.max(60, l.height * 3) && overlapX(l, o) && MONEY.test(o.text));
  const menuRow = (l) => l.left != null && l.text.trim().split(/\s+/).length <= 4 && /[a-z]{3,}/i.test(l.text) && !priceUnder(l) &&
    sorted.filter((o) => o !== l && o.left != null && /[a-z]{3,}/i.test(o.text) &&
      Math.abs(o.top - l.top) < Math.max(4, l.height * 0.4) && !(o.left < l.left + l.width && l.left < o.left + o.width)).length >= 3;
  const menu = new Set(sorted.filter(menuRow));
  for (const l of menu) if (!intrinsic.has(l)) intrinsic.set(l, { role: "NAVIGATION_ELEMENT", confidence: 0.7, evidence: ["item of a menu row"] });
  const sectionOf = new Map();
  let current = null;
  for (const l of sorted) {
    const statusSentence = STATUS_ROLES.has(intrinsic.get(l)?.role) && l.text.trim().split(/\s+/).length > 4;
    const kind = statusSentence || menu.has(l) ? null : sectionHeading(l);
    if (kind) { current = kind === "BREAK" ? null : { kind, heading: clean(l.text), top: l.top }; sectionOf.set(l, { heading: true, kind }); continue; }
    sectionOf.set(l, current ? { kind: current.kind, heading: false, headingText: current.heading } : null);
  }

  const persons = []; // { text, line } named as the delivery agent in a sentence
  const items = [];   // item names stated in a status sentence ("your X is on the way")
  let agentCue = false;
  for (const [l, r] of intrinsic) {
    if (r.sentence?.person) persons.push({ text: r.sentence.person, line: l });
    if (r.sentence?.item) items.push({ text: r.sentence.item, line: l });
    if (r.sentence?.agentNoun || r.sentence?.person) agentCue = true;
  }
  if (sorted.some((l) => sectionOf.get(l)?.kind === "DELIVERY") || sorted.some((l) => /\b(?:with|by) (?:the|your) (?:driver|rider|courier)\b/i.test(l.text))) agentCue = true;
  const has = (...roles) => [...intrinsic.values()].some((r) => roles.includes(r.role));
  const orderContext = CONFIRMATION.has(screen) || has("ORDER_CONFIRMATION", "ORDER_ID", "ORDER_STATUS");
  const deliveryContext = agentCue || has("DELIVERY_STATUS", "ESTIMATED_DELIVERY_TIME", "TRACKING_INFORMATION");
  // Names from "<X> is on the way" count as delivery agents only with order / delivery evidence on OTHER lines.
  const contextBesides = (line) => orderContext || [...intrinsic].some(([o, x]) => o !== line &&
    ["DELIVERY_STATUS", "ESTIMATED_DELIVERY_TIME", "TRACKING_INFORMATION"].includes(x.role));
  const agents = persons.filter((p) => contextBesides(p.line));

  // 3. product-title candidates: layout facts
  const candidates = sorted.filter((l) => !intrinsic.has(l) && !sectionOf.get(l)?.heading && isCandidate(l));
  const moneyBelow = (c) => sorted.find((l) => l.top > c.top && l.top - c.top <= Math.max(60, c.height * 3) && overlapX(c, l) && MONEY.test(l.text));
  const qtyNear = (c) => QTY.test(c.text) || sorted.some((l) => l !== c && l.top > c.top && l.top - c.top <= Math.max(70, c.height * 3.5) &&
    overlapX(c, l) && QTY.test(l.text) && !candidates.some((o) => o !== c && o.top > c.top && o.top < l.top && overlapX(o, l)));
  const grid = new Set();
  for (const c of candidates) {
    // Cards of a grid: titles of the same text size side by side, each with its own price below. A page's main column
    // beside its buy box is not a grid.
    const card = (x) => !!moneyBelow(x);
    const sizeRatio = (a, b) => textHeight(a) / textHeight(b);
    const sideBySide = card(c) && candidates.some((o) => o !== c && sameRow(c, o) && c.left != null && o.left != null && !overlapX(c, o) &&
      !similar(c.text, o.text) && card(o) && sizeRatio(c, o) > 0.75 && sizeRatio(c, o) < 1.33);
    const priceRow = moneyBelow(c);
    // A row of 3+ prices under a title is a carousel (same rule as detect.cjs's price scorer); price + M.R.P. is not.
    const carousel = priceRow && (priceRow.text.match(MONEY_ALL) ?? []).length >= 3 && !TOTAL.test(priceRow.text) && !QTY.test(priceRow.text);
    if (sideBySide || carousel) grid.add(c);
  }
  // Distinct items: OCR's two passes and wrapped duplicates of one title count once.
  const distinct = [];
  for (const c of candidates) {
    const sec = sectionOf.get(c)?.kind;
    if (grid.has(c) || ["RECOMMENDATION", "SEARCH", "WISHLIST", "DELIVERY"].includes(sec)) continue;
    if (agents.some((p) => similar(p.text, c.text))) continue;
    if (!distinct.some((d) => (sameRow(d, c) && overlapX(d, c)) || similar(d.text, c.text))) distinct.push(c);
  }
  const boxes = elements.filter((e) => e.label === "PRODUCT_NAME" && Array.isArray(e.box));

  // 4. role of each line in context
  for (const l of sorted) {
    const sec = sectionOf.get(l);
    const r = intrinsic.get(l);
    if (r) {
      const ent = add(l, { role: r.role, confidence: r.confidence, text: r.text, source: "ocr_text",
        evidence: [...r.evidence, ...(sec?.headingText ? [`section "${sec.headingText}"`] : [])] });
      byLine.set(l, ent);
      if (r.sentence?.person) {
        // A name in "<X> is on the way" is a delivery agent only when OTHER lines show an order / delivery in progress.
        add(l, contextBesides(l)
          ? { role: "DELIVERY_PERSON", text: r.sentence.person, confidence: 0.85, source: "ocr_text", evidence: [r.sentence.evidence, `"${clean(l.text)}"`] }
          : { role: "UNKNOWN", alternatives: ["DELIVERY_PERSON"], text: r.sentence.person, confidence: 0.35, source: "ocr_text",
              evidence: [r.sentence.evidence, "no order or delivery context on the screen"] }).fromLine = ent.id;
      }
      continue;
    }
    if (!candidates.includes(l)) continue;
    const ev = [];
    let role = "UNKNOWN", conf = 0.35, alts = [];
    const person = agents.find((p) => similar(p.text, l.text));
    const item = items.find((i) => similar(i.text, l.text));
    const qty = qtyNear(l);
    if (sec?.headingText) ev.push(`section "${sec.headingText}"`);
    if (qty) ev.push("quantity on the item row");
    if (grid.has(l)) ev.push("one of several products side by side / a row of prices");
    if (person) { role = "DELIVERY_PERSON"; conf = 0.85; ev.push(`named as the delivery agent: "${clean(person.line.text)}"`); }
    else if (item && CONFIRMATION.has(screen)) { role = "PURCHASED_PRODUCT"; conf = 0.8; ev.push(`named as the order's item: "${clean(item.line.text)}"`); }
    else if (sec?.kind === "RECOMMENDATION") { role = "PRODUCT_RECOMMENDATION"; conf = 0.85; }
    else if (sec?.kind === "SEARCH") { role = "SEARCH_RESULT_PRODUCT"; conf = 0.8; }
    else if (sec?.kind === "WISHLIST") { role = "WISHLIST_PRODUCT"; conf = 0.8; }
    else if (sec?.kind === "DELIVERY") {
      if (!qty && couldBeAgentName(l.text)) { role = "DELIVERY_PERSON"; conf = 0.7; ev.push("in the delivery-agent section"); }
      else alts = ["DELIVERY_PERSON", "PURCHASED_PRODUCT"];
    } else if (sec?.kind === "ORDER_ITEMS") {
      if (CONFIRMATION.has(screen)) { role = "PURCHASED_PRODUCT"; conf = qty ? 0.95 : 0.85; }
      else if (screen === "wishlist") alts = ["CART_PRODUCT", "WISHLIST_PRODUCT"];
      else { role = "CART_PRODUCT"; conf = screen === "product_page" ? 0.6 : 0.85; }
    } else if (sec?.kind === "CART") {
      role = "CART_PRODUCT"; conf = CONFIRMATION.has(screen) ? 0.6 : 0.85;
    } else if (grid.has(l)) {
      alts = CONFIRMATION.has(screen) ? ["PRODUCT_RECOMMENDATION", "PURCHASED_PRODUCT"] : ["PRODUCT_RECOMMENDATION", "SEARCH_RESULT_PRODUCT"];
    } else if (CONFIRMATION.has(screen)) {
      const ambiguousAgent = deliveryContext && agentCue && couldBeAgentName(l.text);
      if (qty) { role = "PURCHASED_PRODUCT"; conf = 0.8; }
      else if (distinct.length === 1 && distinct[0] === l && !ambiguousAgent) {
        role = "PURCHASED_PRODUCT"; conf = 0.6; ev.push("the only item named on the confirmation screen");
      } else {
        alts = ["PURCHASED_PRODUCT", "PRODUCT_RECOMMENDATION", ...(ambiguousAgent ? ["DELIVERY_PERSON"] : [])];
        ev.push(ambiguousAgent ? "a name on a delivery-tracking screen with no item structure" : "several unstructured items on the screen");
      }
    } else if (screen === "cart" || screen === "checkout") { role = "CART_PRODUCT"; conf = screen === "cart" ? 0.65 : 0.6; }
    else if (screen === "product_page") { role = "VIEWED_PRODUCT"; conf = 0.6; }
    else if (screen === "wishlist") { role = "WISHLIST_PRODUCT"; conf = 0.6; }

    // Element detector: a PRODUCT_NAME box says "a product title", never which product role.
    const box = boxes.find((b) => inBox(l, b.box));
    if (box) {
      ev.push(`element detector: PRODUCT_NAME (${Math.round((box.score ?? 0) * 100) / 100})`);
      if (role === "DELIVERY_PERSON") { alts = ["DELIVERY_PERSON", "PURCHASED_PRODUCT"]; role = "UNKNOWN"; conf = 0.35; ev.push("conflicting evidence"); }
      else if (PRODUCT_ROLES.has(role)) conf += 0.05;
    }
    if (role === "UNKNOWN") conf = 0.35;
    byLine.set(l, add(l, { role, confidence: conf, alternatives: role === "UNKNOWN" ? alts : [], source: person ? "cross_element" : sec?.kind ? "section_context" : "ocr_layout", evidence: ev }));
  }

  // 5. relationships, only between elements actually on this screen
  const relationships = [];
  const rel = (source, relation, target) => relationships.push({ source: source.id, source_text: source.text, relation,
    target: typeof target === "string" ? target : target.id, ...(typeof target === "string" ? {} : { target_text: target.text }) });
  const toOrder = { DELIVERY_PERSON: "DELIVERY_PERSON_FOR", PURCHASED_PRODUCT: "ITEM_OF", ORDER_ID: "IDENTIFIES", ESTIMATED_DELIVERY_TIME: "ETA_OF",
    DELIVERY_STATUS: "STATUS_OF", ORDER_STATUS: "STATUS_OF", ORDER_CONFIRMATION: "CONFIRMS", PAYMENT_STATUS: "PAYMENT_OF",
    DELIVERY_ADDRESS: "DELIVERS_TO", TRACKING_INFORMATION: "TRACKS" };
  for (const e of entities) {
    if (toOrder[e.role] && orderContext) rel(e, toOrder[e.role], "CURRENT_ORDER");
    if (e.role === "PAYMENT_AMOUNT" && CONFIRMATION.has(screen)) rel(e, "AMOUNT_OF", "CURRENT_ORDER");
    if (e.role === "CART_PRODUCT") rel(e, "IN", "CART");
    if (e.fromLine) { const src = entities.find((x) => x.id === e.fromLine); if (src) rel(e, "MENTIONED_IN", src); }
  }
  for (const p of entities.filter((e) => e.role === "DELIVERY_PERSON" && !e.fromLine)) {
    const s = entities.find((e) => e.fromLine && e.role === "DELIVERY_PERSON" && similar(e.text, p.text));
    if (s) rel(p, "SAME_AS", s);
  }
  const productEntities = entities.filter((e) => PRODUCT_ROLES.has(e.role) || e.role === "UNKNOWN");
  for (const l of sorted) {
    const e = byLine.get(l);
    if (!e || !["PRICE", "QUANTITY"].includes(e.role)) continue;
    const owner = productEntities.filter((p) => p.frame.top < l.top && l.top - p.frame.top <= 160 &&
      sectionOf.get(sorted.find((x) => byLine.get(x) === p))?.kind === sectionOf.get(l)?.kind &&
      (p.frame.left == null || l.left == null || Math.abs(p.frame.left - l.left) < 200)).pop();
    if (owner) rel(e, e.role === "PRICE" ? "PRICE_OF" : "QUANTITY_OF", owner);
  }
  for (const e of entities) delete e.fromLine;

  const offTarget = (l) => grid.has(l) || ["RECOMMENDATION", "SEARCH"].includes(sectionOf.get(l)?.kind) && !sectionOf.get(l)?.heading;
  return {
    semantic: { schema: SCHEMA, screen, order_context: orderContext, delivery_context: deliveryContext, entities, relationships },
    roleOf: (l) => byLine.get(l) ?? null,
    offTarget,
  };
}

module.exports = { analyseScreen, deliverySentence, sectionHeading, ROLES, PRODUCT_ROLES, SCHEMA };
