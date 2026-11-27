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
