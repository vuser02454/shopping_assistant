# Flagsmith configuration

`scripts/bootstrap_flagsmith.py` sets up everything below and is idempotent. To do it by hand in the Flagsmith dashboard:

1. **Project**: "ShopWise AI". The self-hosted free plan allows one project per organisation, so the script renames the
   configured `FLAGSMITH_PROJECT_ID`. That uses the admin login, because organisation API keys cannot create or rename projects.
2. **Environment**: "ShopWise Development". Its client key becomes `FLAGSMITH_ENVIRONMENT_KEY`.
3. **Warehouse**: Environment settings → Warehouse → Flagsmith database (`warehouse_type: postgres`, `source: flagsmith_database`).
4. **Feature**: `recommendation_experience`, multivariate.
   - control value `traditional` (Variation A)
   - variation key and value `personalized` (Variation B)
5. **Metrics** (event name → aggregation):
   | Metric | Event | Aggregation |
   |---|---|---|
   | Product engagement (primary) | `product_engagement` | occurrence |
   | Recommendation CTR | `recommendation_click` | occurrence |
   | Add-to-cart rate | `add_to_cart` | occurrence |
   | Purchase conversion | `purchase` | occurrence |
   | Average order value | `order_value` (value = order total) | mean |
6. **Experiment**: "Real-Time Personalization vs Traditional Recommendations", 100% rollout, 50/50 split, all five
   metrics with expected direction *increase*. Start it, and put its id in `FLAGSMITH_EXPERIMENT_ID`.

## How the app uses it

- `Experimentation.assign(f"cust_{customer_id}")` calls `get_experiment_flag`. That evaluates the flag and records `$flag_exposure`.
  `flag.experiment.in_experiment` sets `enrolled`.
- Conversion events use `track_event(event, identifier=..., value=...)` with the same identifier.
- The SDK buffers events and flushes every 10 s. The API calls `close()` on shutdown.
- Opted-out customers are never evaluated, so they are never enrolled.
- Results come from the Admin API's `results/refresh` and `results` endpoints. Flagsmith computes the lift, credible interval,
  chance to win and SRM. ShopWise only applies the display rule: winner = chance to win ≥ 95% and an interval above zero.

`make fresh-experiment` completes the running experiment (keeping the control experience) and starts a new one with the
same flag and metrics. Use it to discard test traffic before a demo.

## Experiment 2: ShopWise Shopping vs Budget Intelligence

Screen recording is the foundation of both variants. The desktop assistant, OCR and detection, purchase
confirmation, the activity tables, the personal catalogue and the privacy controls are identical in both. The
experiment only changes how the collected intelligence is **presented**.

| | A · `shopping` (control) | B · `shopping_budget` |
|---|---|---|
| Screen recording, detection, confirmation, Undo | yes | yes |
| Activity, cart, purchases, Favourites, product intelligence, related products | yes | yes |
| Dashboard Overview spending figures and spending insights | no | yes |
| Dashboard **Expenses** and **Budget** tabs (month, year to date, progress, tips, alerts, simulator) | no | yes |
| My ShopWise chapter 1 "Total spent" and monthly spend chart; chapters 03–05 (AI Prediction, Monthly Budget, Shopping Plan) | no | yes |

**Set-up.** `scripts/bootstrap_flagsmith.py --budget-experiment` creates the following, idempotently. It leaves the
recommendation experiment untouched.
- **Feature:** `budget_intelligence_experience`, multivariate. Control value is `shopping`; variation key and value
  are `shopping_budget`.
- **Metrics:**

  | Event | Aggregation | Role |
  |---|---|---|
  | `budget_adherence` | mean | **primary** |
  | `budget_dashboard_view` | occurrence | secondary |
  | `budget_tip_view` | occurrence | secondary |
  | `budget_tip_action` | occurrence | secondary |
  | `favourite_click` | occurrence | secondary |
  | `related_click` | occurrence | secondary |

- **Experiment:** "ShopWise Shopping vs Budget Intelligence", 50/50, **created but not started**. Its id is written
  to `FLAGSMITH_BUDGET_EXPERIMENT_ID`.
- **Starting it:** `--start-budget-experiment`, and only after review (checklist below).

**Assignment.**
- `GET /experiments/budget-intelligence` evaluates the flag on the server for `cust_<customer id>`. Flagsmith hashes
  the identity, so a customer keeps their variant across refreshes and devices. A request can't choose its variant.
- Customers are **not enrolled** when the experiment isn't running, when personalisation is off (the existing
  policy), or when Flagsmith is unreachable. They get the full experience (B) as it was before the experiment.
  Nothing changes for anyone until the experiment starts.
- Guest sessions are their own customer, so their data never mixes with a signed-in account.
- `BUDGET_EXPERIMENT_FORCE=shopping|shopping_budget` is an environment variable for QA only. It forces a variant
  without enrolling anyone, and no request can set it.

**Events.**
- `POST /experiments/budget-intelligence/events` accepts only the allow-listed events. The server attaches the
  variant, and events from customers who aren't enrolled are dropped.
- Each event is sent to Flagsmith and copied to `experiment_events`, with `experiment = budget_intelligence_experience`
  and `experiment_version` (`BUDGET_EXPERIMENT_VERSION`, default `v1`).
- `budget_adherence` is written only by `scripts/close_budget_month.py`.

**Primary metric: budget adherence.**
- **Eligible:** enrolled customers with an active monthly budget whose month was tracked.
- **Value:** 1 when confirmed spending ended at or under the budget, else 0.
- **Not counted:** customers without a budget are not in the denominator.
- **Each customer-month is written once:** `scripts/close_budget_month.py`, run on the 1st of each month.

Spending less is **not** treated as success in itself.

**Reporting.**
- `GET /admin/budget-experiment` and the admin page show, per variant, separately for real, demo and simulated
  customers:
  - participants and screen-recording activity (customers recording, detections);
  - confirmed purchases;
  - dashboard, tip, favourite and related-product engagement;
  - adherence with a 95% Wilson interval;
  - the customer correction rate and the purchase false-positive rate.
- A two-proportion test on adherence runs only with 30 or more real customers per variant. Flagsmith's own results
  use the same winner rule as experiment 1.
- No winner is declared without enough data.

### Launch checklist (not done: needs your review)

1. Both variants pass the tests: `make test`, `cd desktop && npm test`, `supabase/tests/run.sh`.
2. Check A and B in the browser (manual steps below).
3. Review the feature, metrics, 50/50 split and hypothesis in the Flagsmith dashboard (experiment id in `.env.local`).
4. Start it: `cd backend && .venv/bin/python -m scripts.bootstrap_flagsmith --start-budget-experiment`.
5. Schedule `scripts/close_budget_month.py` for the 1st of each month.

### Manual test

1. **Variant A.** Run `cd backend && BUDGET_EXPERIMENT_FORCE=shopping .venv/bin/uvicorn app.main:create_app --factory --port 8300`,
   sign in as Asha (demo) and open these pages:
   - `/dashboard`: tabs are Overview, Activity, Cart, Purchases and Recurring, with no Expenses or Budget. There is no
     "Spent this month". "Waiting for you" and Favourites are present.
   - **Favourites:** click a favourite to open product intelligence with related products (catalogue, seen on your
     screen, optional web search).
   - `/dashboard/budget`: says budget views aren't part of the experience.
   - `/me`: only chapters 01–02, no "Total spent", and **Start recording** works as before.
2. **Variant B.** Run the same with `BUDGET_EXPERIMENT_FORCE=shopping_budget`. Everything above is present, plus:
   - the Expenses and Budget tabs;
   - year to date;
   - tips, which appear only when a condition holds. For example, set a budget below the month-end estimate and the
     spending-pace tip appears.
3. **Both variants, recording:** record a cart and an order with the desktop app. The same records appear in both
   variants, and the purchase waits for confirmation in both.
4. **Afterwards:** start the backend again with `make backend` (no forced variant).
