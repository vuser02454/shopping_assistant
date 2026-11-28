# ShopWise AI architecture

Business logic lives in the backend. The frontend only displays results and sends interactions.

## Recommendation pipeline

```
Customer interaction (view, click, search, dwell, cart, wishlist, purchase, skip)
  → POST /events, /cart, /wishlist, /checkout        (customer_activity_events)
  → Interest engine  engines/interest.py             (customer_interest_profiles)
  → Recommendation engine  engines/recommend.py
  → Flagsmith flag  recommendation_experience        (get_experiment_flag → $flag_exposure)
      control "traditional"  → popularity + rating, spread across category groups
      "personalized"         → interest scores, related categories, tag similarity, wishlist, repeats, rating, popularity
  → Engagement events → Flagsmith track_event         (copy kept in experiment_events)
  → Flagsmith Experimentation results → /experiment, /admin
```

## Budget prediction pipeline

`POST /predictions` creates a `budget_predictions` row and runs `services.run_prediction` in a background
thread. Each step writes its status and a detail line, and the UI polls `GET /predictions/{id}`. The progress
shown is therefore the server's real progress, not a timed animation.

```
history    load purchase_history (completed purchases only)
recurring  engines/recurring.detect per product         → recurring_purchase_patterns
restock    engines/budget.forecast: expected dates in next calendar month
expenses   quantity × price, category totals            → predicted_shopping_items
insights   build_facts → engines/insights.generate (Gemini or templates)
plan       mark completed; the editable plan is saved separately (shopping_plans)
```

## Interest engine

`score = weight(type) × time_decay(age) × recency_rank(position)`

| Activity | Weight |
|---|---|
| Purchase | 10 |
| Add to cart | 8 |
| Wishlist | 6 |
| Search | 5 |
| Click | 4 |
| View | 2 |
| Category view | 1 |
| Dwell | 1 (<10 s), 2 (<30 s), 3 (≥30 s) |
| Remove from cart | −3 |
| Skipped recommendation | −0.5 |

All weights are configurable through environment variables (`WEIGHT_*`).

- Time decay: ≤24 h ×1.0, ≤7 days ×0.6, then halves every 14 days.
- Recency rank: `0.5 + 0.5 × 0.93^rank`, so a shift within a single session updates gradually.
- Output per category group: share, *browsing* vs *purchase intent* signal (cart, wishlist and purchase scored separately),
  primary (share ≥ 25%), secondary (≥ 12%), emerging and declining (last 12 interactions compared with everything before them), and confidence.

## Recurring purchase classification

Purchases on the same day count as one occasion. `cv` = standard deviation of the intervals ÷ their mean.

| Class | Rule |
|---|---|
| one_time | 1 occasion |
| uncertain | 2 occasions, or cv > 0.45 |
| likely | ≥3 occasions, cv ≤ 0.45 |
| confirmed | ≥4 occasions, cv ≤ 0.30 |

A pattern is *lapsed* if the time since the last purchase is more than 2.5 × the median interval. A lapsed pattern drops one class and its confidence halves.
Confidence = 0.5 × min(1, (n−1)/5) + 0.5 × (1 − cv), capped at 0.35 for two purchases.
The next purchase date is the last purchase plus the median interval.

## Budget

`Predicted monthly expense = Σ expected quantity × estimated unit price`, over confirmed and likely items that fall due in the month.
Uncertain items are listed as optional and left out of the total.
Expected quantity = occurrences in the month × median quantity per purchase.
Savings suggestions only compare products in the same category, with the same pack size and main tag, rated no more than 0.4 lower.

## Insight grounding

`build_facts` produces facts, each with a template sentence and the numbers behind it. Gemini receives only those facts.
`insights.validate` rejects any sentence that contains a number not found in its fact, and that sentence falls back to the template.

## Database (Alembic migration `alembic/versions/*_initial_schema.py`)

`customers`, `customer_sessions`, `products`, `product_categories`, `customer_activity_events`,
`customer_interest_profiles`, `purchase_history`, `recurring_purchase_patterns`, `budget_predictions`,
`predicted_shopping_items`, `customer_budget_preferences`, `shopping_plans`, `shopping_plan_items`,
`experiment_events`, `recommendation_logs`, `cart_items`, `wishlist_items`.
Check constraints cover event types, prices, quantities, statuses and purchase sources. Indexes cover (customer, time) on events and purchases.

## Identity

The browser generates a random session ID (`X-Session-Id`). Anonymous visitors get an anonymous `customers` row
bound to that session. Demo accounts send a persistent `X-Customer-Id`. The Flagsmith identifier is `cust_<customer id>`,
so a customer stays in the same variation across sessions.

## Screen recording: semantic roles before product extraction

```
capture → sensitive-screen guard (nothing read) → OCR (on device) → detect(): action from cue phrases
  → semantics.cjs: a role for every line           (desktop/src/semantics.cjs, schema shopwise.screen-semantics/v1)
  → product name only from the role the action needs   (bought / payment / subscription → PURCHASED_PRODUCT,
                                                         cart / checkout → CART_PRODUCT, product page → VIEWED_PRODUCT)
  → flow.cjs: identity from earlier frames, marked product_role_source "earlier_frame"
  → confirmation / auto-save → POST /screen-detections → screen_activity.decide() → ledger
```

Roles: PURCHASED / VIEWED / CART / WISHLIST / SEARCH_RESULT product, PRODUCT_RECOMMENDATION, ORDER_CONFIRMATION /
STATUS / ID, PAYMENT_STATUS / AMOUNT, REFUND, DELIVERY_PERSON / STATUS / ADDRESS / ETA / TRACKING, MERCHANT_NAME,
ADVERTISEMENT, NAVIGATION_ELEMENT, USER_PROFILE, QUANTITY, PRICE, UNKNOWN. Evidence, in order: the line's form (a delivery
sentence "<X> is on the way", a status, an ETA, an order ID, a price), its section (nearest heading above: "You might also
like", "Your order", "Your rider"), layout (a quantity on the item row; titles side by side or a row of 3+ prices = a grid),
other elements (a standalone name that is the subject of a delivery sentence), the action, and, offline only,
element-detector boxes. Each entity carries role, confidence, alternatives (when UNKNOWN), source, evidence and the frame
time / position. Relationships: DELIVERY_PERSON_FOR, ITEM_OF, ETA_OF, STATUS_OF, IDENTIFIES → CURRENT_ORDER; PRICE_OF /
QUANTITY_OF → the product above; SAME_AS, MENTIONED_IN between elements.

On a confirmation screen a name is a PURCHASED_PRODUCT only under an order-items heading, with a quantity on its row, named
in "your X is on the way", or as the only item on a screen with no delivery agent. Otherwise UNKNOWN: no product is named,
the record asks the customer (`status: needs_confirmation`). A purchase is auto-confirmed only with an order reference,
detection confidence ≥ 0.85, an amount, AND `product_role = PURCHASED_PRODUCT`, `product_role_source = this_screen`,
role confidence ≥ 0.75 (`screen_activity.decide`). The API rejects non-product roles. Headings and status sentences are
generic interface vocabulary (no site names, selectors or lists of names); a new interface phrased differently can fall
back to UNKNOWN, which asks rather than guesses. Evaluation: `node desktop/scripts/eval-semantics.cjs` (suite in
`desktop/test/fixtures/semantic-suite.cjs`), report `datasets/reports/semantic_roles_report.md`.

### Cart pages: one product per item row

A cart page counts as an add-to-cart screen. It is recognised by a cart address path (`/cart`, `/viewcart`,
`/basket`, `/bag`), or by item rows with Remove buttons, a total and a cart control. The detector
(`desktop/src/detect.cjs`, `cartItems`) reads every item row on its own:
- **Row boundary:** each row ends at its own controls (Remove / Delete / Save for later / Move to wishlist).
- **Title:** the largest name-like line above the row's price. A variant line ("Pack of 2, Blue") is printed smaller,
  so it never stands in for a missed title.
- **Price:** the row's own selling price (after a discount, not the MRP), read under the title or at the row's right
  end.
- **Quantity:** from "Qty: N" anywhere in the row.
- **Out of stock:** when the row says so.

Kept apart from product prices:
- **Add-ons** (extended warranty, protection plans, gift wrap) are listed separately as `addons`.
- **Fees, taxes, delivery, discounts and totals** are never a product price.
- **Brand** is set only when the page shows it apart from the title ("Brand: X", or the first word printed again
  elsewhere). Otherwise it is null.

How the record's product is chosen:
- **One orderable row:** that row is the record's product.
- **Several orderable rows:** the record names none, because nothing on a cart page says which one was just added.
  `flow.cjs` matches the product page viewed just before. The name, price and quantity still come from the cart row
  on this screen; the earlier frame only chooses which row. A product that isn't among the rows is never guessed in.
- **Still unresolved:** the panel lists the read items to pick from, so nothing has to be typed.

The panel card:
- Shows what was read, read-only, with Confirm / Edit details / Dismiss.
- Flags only the uncertain fields (`uncertain_fields`: a price read approximately, a quantity not shown).

Extraction confidence (`extraction_confidence`, per item `confidence`) is separate from the activity's
`detection_confidence`. A well-read cart item is still only `added_to_cart`. Purchases keep every rule above.
