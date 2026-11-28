# Semantic roles before product extraction: errors and improvements

Change: `desktop/src/semantics.cjs` (new stage inside `detect()`), role-restricted name selection in `detect.cjs`,
provenance in `flow.cjs`, and a role gate in `backend/app/engines/screen_activity.decide()`. Design: `docs/ARCHITECTURE.md`
("Screen recording: semantic roles before product extraction").

## Root cause

`detect()` decided the action from page-level cue phrases ("order confirmed"), then took the product to be the single
best-scoring title-shaped line anywhere on the page (font size, OCR confidence, distance to a price). No step recorded
which part of the screen a line belonged to. On a delivery-tracking screen the winner was whichever title scored best:
a recommendation ("Katsu Curry", whose price also became the order amount), or the rider's name. That name was then
saved as a `bought` record and could reach the ledger. `flow.cjs` and the server trusted it.

## Evidence

### 1. Cross-application suite (hand-written OCR screens, `desktop/test/fixtures/semantic-suite.cjs`)

36 screens: 27 single screens plus 3 sequences (9 frames), across 12 app types: food-delivery tracking, grocery,
e-commerce product pages, search results, carts, checkout, wishlist, order confirmation, delivery tracking,
subscriptions, payments and payment options. Most screens show several entities at once.

| | Pre-change detector | New, first run | New, after fixes |
|---|---|---|---|
| Product precision | 0.743 | 0.933 | 1.000 |
| Product recall | 0.929 | 1.000 | 1.000 |
| False product identification rate | 0.257 | 0.067 | 0 |
| False purchase rate (money screens) | 0.35 (7/20) | 0.10 (2/20) | 0 (0/20) |
| Delivery person named as the product | 2 | 1 | 0 |
| Temporal checks (provenance, auto-confirm, dedupe) | 6/11 | 11/11 | 11/11 |
| Role accuracy (66 labelled entities) | n/a | 0.879 | 0.924 |
| Role: UNKNOWN (abstained) / wrong | n/a | 0.045 / 0.076 | 0.076 / 0 |
| Recommendation → purchase / purchase → recommendation | n/a | 3/16 / 0/13 | 0/16 / 0/13 |
| Delivery person → product role | n/a | 1/10 | 0/10 |
| detect() latency median / p95 (ms) | 0.14 / 3.1 | 0.20 / 5.6 | ~0.2 / ~5 |

**Caveat.** The same author wrote these screens and the rules, and the "after fixes" column was tuned on them. Read the
first-run column as the less biased estimate. Neither column shows how the stage performs on unseen applications.
Remaining misses are all UNKNOWN abstentions where the screen gives no distinguishing evidence (recommendations with no
heading, a name alone on a tracking screen). Each of those asks the customer and creates no record.

Errors found on the first run, and their fixes:
- Status sentences that contain "your order" ("Rider picked up your order", "Thank you for your order!") opened an
  order-items section, so recommendations below them became purchases. Status sentences are no longer headings.
- "Delivery partner Arjun is on the way" was read as a shipment status because it starts with "delivery". Agent nouns
  are now checked first.
- "Restaurant: …" was missed because the merchant label match was case-sensitive.
- "Customers also bought" was not a recommendation heading (vocabulary gap).

### 2. Real OCR: 22 Quick Commerce recordings, 6,359 frames (no human labels exist)

- No action changed on any frame. Latency is unchanged (median 0.02 ms, p95 0.36 ms per frame).
- All 8 `bought` frames lose their product name. The old names were "Donate to Feeding India", a delivery address
  containing a person's name, "Cancellation Policy" and "Handling charge". These recordings contain no order
  confirmations, so all 8 old names were false purchases.
- Found and fixed on real data: tip prompts ("Tip your delivery partner") opened a delivery-agent section and made
  "Gift Packaging" a DELIVERY_PERSON. Delivery-agent headings must now start the line. 0 delivery persons remain.
- 116 product-page / checkout frames changed name (78 distinct situations). In my reading of 40 of them (not a human
  label), the new name is better in about 9: the product page's own title instead of a "Similar products" heading or a
  carousel item, and no address read as a product. None is clearly worse. About 31 are wrong both before and after:
  home or category screens where the title-shape test still accepts navigation text. That test predates this change.

### 3. Existing extraction preserved: 300 Klarna test pages (unseen merchants, analyst labels)

Same production OCR and same truth/matching rules as `ml.evaluation.evaluate extraction`:
name 16.7% → 17.0% (McNemar p = 1.0), price 24.7% → 25.3% (p = 0.5), 0 actions changed, the same 161 pages named.
2 names lost: a category banner now wins on one page, and the other page now gives a shorter, still-partial title.

## Financial integrity (enforced in code, covered by tests)

- `detect()` names a purchase / payment / subscription product only from a PURCHASED_PRODUCT line. Otherwise
  `name: null` and `status: needs_confirmation`.
- Recommendation, search-result and grid prices are excluded from the order amount.
- The server auto-confirms only with an order reference, detection ≥ 0.85, an amount, PURCHASED_PRODUCT read on this
  screen, and role confidence ≥ 0.75. Recommendations, viewed / cart products, UNKNOWN, names from an earlier frame and
  old clients that send no role all wait for the customer. The API returns 422 for non-product roles
  (DELIVERY_PERSON, …).
- Checkout and payment-option screens stay `checkout_started`. Predictions stay `pending_confirmation`, separate from
  confirmed history. The privacy guard (sensitive screens), consent and redaction are unchanged.

## Not done / limits

- No trained role model. No dataset here has role labels, order confirmations or delivery screens. Annotation events now
  accept `entities: [{text, role}]` so labels can be collected; the labelling UI does not edit them yet.
- The element detector (experiment-only licence) is offline evidence only.
- Section and status cues are generic English UI vocabulary. Other languages, or unusual phrasings, fall back to
  UNKNOWN (asks) rather than to a guess.
- The detector id in opt-in samples is still `screen-activity/rules-ocr-v1`. A v2 id needs a registry entry.
- There is no FoodNeverComes recording or screenshot in the repository. The FoodNeverComes case is reconstructed from the
  brief's description.
- The browser assistant (`frontend/src/lib/screenText.ts`) saves only on the customer's click and was not changed.

Files: `semantic_eval.json` (current), `semantic_eval_firstrun.json`, `semantic_eval_baseline.json`,
`semantic_quick_commerce_diff.json`, `semantic_klarna_regression.json`.

## Round 2: real captures (OCR layout, prices)

Trigger: a live amazon.in product page (Vedaka Raisins, ₹79) was saved with a junk name and the Keeros snack as
"14900.00 GBP". Replaying the screenshot at the app's capture width (1800 px) showed the failures sit before the role
stage, and that the hand-written suite had never exercised real OCR:

| Cause | Fix (`desktop/src/layout.cjs`, `detect.cjs`, `semantics.cjs`) |
|---|---|
| Tesseract joins columns (gallery noise + title + buy box) into one line; noise drags confidence below 55 and the price line is dropped | split lines at wide word gaps into column segments; drop image-noise words (`ocr.cjs` now keeps word and glyph boxes) |
| Normal and inverted OCR passes duplicated and glued together | keep one reading per position; drop low-confidence re-reads of confidently read text |
| "₹" read as £ / € / $ / ¥ or a leading digit | on .in sites a foreign symbol is a misread ₹ (estimate); "279.00" beside "79" repaired |
| Superscript paise read as digits ("₹149⁰⁰" → 14900) | glyph heights: two small raised trailing digits are decimals; fallback "7900" beside "79" |
| A menu item ("Bestsellers") read as a recommendation heading, so the page became "recommendations" | 4+ segments on one baseline with no price under them = menu row: navigation, never a heading |
| The page's main column beside the buy box treated as a product grid | grid = same-size titles side by side, each with its own price |
| Photo text ("CTS { As") and inverted-pass junk chosen as the name | a name needs 2+ confidently read words of 3+ letters; title size from measured glyphs (only when glyph boxes exist) |
| Address bar missed when "/" was read as "f" | a long URL-like token near the top also marks the address bar |

Results:
- The supplied page, at app resolution and full resolution: "Vedaka Popular fresh Raisins, 100gm", ₹79 (estimate).
  Before: "|B Q a A Cashback Bank Offer Partner Offers In stock", ₹22.
- 300 Klarna pages, unseen merchants (`ocr_layout_klarna_regression.json`): name 16.7% → 22.7% (McNemar p = 0.01),
  precision when named 31% → 43%, price 24.7% → 27.0% (p = 0.17). 13 pages worse, 31 better. The main loss is a
  two-line title where only the second line wins ("Fourth Edition").
- Quick Commerce recordings (no glyph boxes in the cached OCR, so segmentation is inactive): unchanged from round 1
  (127 vs 124 names changed, 0 actions). A first version that weighted line height without glyph boxes made these
  worse and was reverted.
- Not fixed: apps without an address bar have no site, so a misread "£3" stays GBP (needs the customer's home
  currency). The "wishlisted" records on Amazon are suspected to come from the cart's "Saved for later" section heading,
  but they can't be confirmed without the OCR lines (no opt-in samples were stored). Existing wrong records in the
  database were left as they are.

Annotation worklist for the recordings: `annotation_worklist/` (258 episodes in 7 groups).
