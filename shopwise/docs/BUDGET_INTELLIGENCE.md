# Budget intelligence

Deterministic budgeting over the customer's confirmed spending. Engine: `backend/app/engines/budget_intelligence.py`.
Data assembly: `services.actual_transactions` / `services.budget_intelligence`. Page: Dashboard → **Budget**
(`frontend/src/components/BudgetDashboard.tsx`).

## 1. Audit of what existed

| Area | Existing | Used as |
|---|---|---|
| `engines/expenses.py` | Monthly summary of **confirmed** screen-ledger rows; currencies kept apart; cart and wishlist reported separately | Unchanged; its rules are reused |
| `engines/recurring_expenses.py` | Recurring payments from confirmed ledger rows (1 payment never recurring, 2 "possible", 3+ "likely"); `monthly_equivalent` | Commitments and upcoming payments |
| `engines/recurring.py` + `engines/budget.py` | Product replenishment patterns from `purchase_history`; next-month product forecast | Upcoming replenishment estimates; the stored forecasts appear in the performance table |
| `engines/insights.py` | Gemini rewording with number validation against facts | Budget explanations |
| `customer_budget_preferences`, `shopping_plans` | Monthly budget, per-group limits, saved monthly plans | Extended (see §5); plans supply "planned" for past months |

**Gaps found**
- Two spending sources were never combined: `purchase_history` (checkouts, demo history, screen purchases matched to
  the catalogue) and `screen_transactions` (the off-site ledger). A matched screen purchase is in both.
- Missing: multi-month history, coverage, a cost breakdown, price history, model comparison, allocation, variance,
  alerts, scenarios, category corrections and evaluation of past estimates.

## 2. Financial integrity

| View | Source | Never includes |
|---|---|---|
| **Actual** | Confirmed ledger rows, plus `purchase_history` lines not already in the ledger and not refunded or cancelled | Views, searches, wishlist, cart, checkout screens, pending detections, predictions, accepted estimates |
| **Planned** | Budget, savings target, CBS allocations, accepted estimates (stored in preferences) | Anything computed |
| **Predicted** | Forecast, month-end projection, upcoming estimates | Anything recorded |

How actual spending is assembled:
- **One row per real payment.** A purchase line that also has a ledger row is counted once, from the ledger.
- **Refunds and cancellations.** Refunded or cancelled rows are excluded, so net spending falls.
- **Currencies.** Each currency is calculated separately and never added together.
- **Months before tracking.** A month before tracking began is `not_tracked`, not zero.
- **Coverage labels.** A month is `partial` when tracking began during it, `in_progress` when it is the current month,
  and `full` otherwise. Averages use full months only.

## 3. Formulas

- **Category share** = category spending ÷ total spending × 100 (full months).
- **Remaining** = budget − confirmed spending this month.
- **Utilisation** = confirmed ÷ budget × 100.
- **Variance** = actual − planned (positive = overspent).
- **Month-end projection** (progressive estimate) = confirmed so far + next-month forecast × (days left ÷ days in month).
- **Monthly equivalent** of a recurring payment = amount × 30.44 ÷ interval in days. A yearly ₹2,400 becomes ₹200.
- **Price change** = (latest − previous) ÷ previous × 100.
  - It compares the same catalogue product only, so the pack size is the same.
  - It is "significant" with 3 or more purchases and a change of 5% or more.
  - A price seen on a screen is labelled "observed", never "paid".
- **Allocation.**
  - Spendable = budget − savings.
  - Each category gets its forecast. Essentials are kept whole first; discretionary and uncertain categories are scaled
    down if needed. An exact rounding step (largest remainder) makes allocations + savings + unallocated = budget.
  - A shortfall and an "insufficient" flag are reported when the budget can't cover the forecast.
- **Alerts.** Configurable thresholds (default 70, 90, 100%) for each category and the total. Further alerts:
  - the projection is above the budget;
  - the projection is more than 1.3 × the 3-month average;
  - a recurring payment is due within 7 days.

  Alerts have stable keys, so a dismissed alert does not return.
- **One-off purchases.** A single purchase is one-off when it is above 3 × the median transaction AND above a quarter of
  that month, and not part of a recurring payment. It counts as actual spending but is left out of the forecast base.

## 4. Forecasting method

Four models run on complete months (with one-off purchases excluded):

| Model | Formula |
|---|---|
| 3-month mean | (M1 + M2 + M3) ÷ 3 |
| Weighted moving average | 0.5·M1 + 0.3·M2 + 0.2·M3 (M1 = most recent; weights sum to 1) |
| Exponential smoothing | α = 0.5 |
| Last month | M1 |

**Backtest.** A rolling-origin backtest forecasts each month from the 4th onward using only the earlier months. It
reports MAE, RMSE, MAPE (months with spending only), WAPE and bias.

**Model choice.** The model with the lowest MAE is used, with ties going to the simpler model. This needs at least 2
backtest months; with fewer, the weighted moving average is used and confidence stays low.

**Confidence** = max(0.1, 1 − WAPE) × min(1, complete months ÷ 6), clamped to between 0.05 and 0.95.

**Recurring commitments.** These payments are already inside the history. The forecast is never below them and never
has them added a second time.

**Categories.** Each category is forecast as its 3-month mean, then scaled exactly to the total forecast.

**Adapting.** The model is chosen again from the backtest on every request, so it adapts as months accumulate.
Nothing else is trained.

### Results (`datasets/reports/budget_forecast_backtest.json`, `python -m scripts.eval_budget_forecast`)

Only one customer has 5 or more complete months: Asha, a seeded demo account with 7 months. That gives 2 backtest
months per model.

| Model | MAE (₹) | RMSE (₹) | WAPE |
|---|---|---|---|
| 3-month mean (chosen) | 1,566 | 1,610 | 61.4% |
| Exponential smoothing | 1,690 | 1,724 | 66.2% |
| Weighted moving average | 1,704 | 1,725 | 66.8% |
| Last month | 2,342 | 2,342 | 91.8% |

Category MAE (3-month mean) over the same 2 months: Groceries ₹104, Personal Care ₹140, Health & Wellness ₹1,366.

This is a smoke test of the method, not evidence of accuracy. The resulting forecast confidence is a low 0.32, and the
page shows it.

## 5. Database and API

**Migration `d5f2b8c3e1a7`**
- Adds columns to `customer_budget_preferences` only: `savings_target`, `allocations`, `alert_thresholds`,
  `category_overrides`, `acknowledged_alerts`, `estimate_decisions` and `saved_scenarios`.
- No new table, so the existing Supabase RLS covers it (checked with `supabase/tests/run.sh`).
- Existing rows are untouched.

**API.** The customer always comes from the session; no customer ID is accepted in a body.

| Endpoint | Purpose |
|---|---|
| `GET /budget/intelligence` | Everything above in one call |
| `PUT /budget/settings` | Budget, savings, allocations and thresholds (partial update) |
| `PUT /budget/categories` | Correct the CBS category of one of your own transactions (kept across recalculation; `Custom: …` allowed) |
| `POST /budget/alerts/ack` | Dismiss alerts |
| `POST /budget/estimates` | Accept (with an optional amount), dismiss or reset an upcoming estimate. Never makes it actual |
| `POST /budget/scenario` | What-if over the forecast; saved only with `save_as` |
| `GET /budget/insights` | Gemini or template sentences over computed facts; every number is validated |

`GET/PUT /budget/preferences` and `/plans` are unchanged.

## 6. Tests (`backend/tests/test_budget_intelligence.py`, 23)

| Group | What is checked |
|---|---|
| Integrity | View, cart, wishlist and pending purchases don't count. A confirmed purchase counts once. Refunded and cancelled purchases are excluded. Recurring payments aren't counted twice. Currencies are kept apart. Estimates and scenarios never become actual. Checkout lines count. |
| Calculations | Window average and median, shares, missing and partial months, model formulas and weights, backtest metrics, insufficient history, one-off detection, remaining / utilisation / variance / alerts / projection, allocation reconciliation and shortfall, scenarios, same-product price change, classification basis |
| Security | Another customer can't read or correct your data. Requests without a session are rejected, as are unknown demo IDs. There is no endpoint that writes a transaction. |

## 7. Limitations (not done)

- **Little history.** Only seeded demo data has enough history to backtest, so accuracy on real customers is unknown.
- **Categories are coarse.**
  - The catalogue has no Food & Dining, Household or Transportation products.
  - Ledger rows from merchants outside the catalogue fall to "Other" (marked uncertain) until corrected.
  - Merchant-based classification isn't implemented.
- **No seasonality.** Seasonal patterns aren't modelled; only an unusual-month flag exists, and only with 6 or more
  complete months.
- **Price changes don't move the forecast.** They are reported, and you can apply them in scenarios.
- **No automatic month-end snapshots.**
  - Past "planned" figures come from saved shopping plans.
  - The month-by-month table is built by the API but not shown on the page yet; the page shows the model comparison.
- **Partial decision history.** Saved scenarios and accepted estimates are listed, but there is no history view or
  editing for them yet.
- **Sign-in.** Identity is the existing session plus demo sign-in, not real authentication.
