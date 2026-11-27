# Hackathon demo script (≈7 minutes)

## Before you start

```bash
make db-up && make backend          # terminal 1
make frontend                       # terminal 2
cd backend && .venv/bin/python -m scripts.seed --reset-demo   # fresh demo accounts
make fresh-experiment               # clean experiment
make traffic USERS=400              # SIMULATED shoppers, so Flagsmith has enough data to compute
```

Wait about a minute, open `/admin`, and click **Refresh results from Flagsmith** so results are ready.
Use two browser windows: an incognito window for Part 1 (new anonymous shopper) and a normal one for Asha.

## Part 1: Shopping behaviour (incognito, http://localhost:3000)

1. "This is ShopWise AI. I'm a brand-new shopper." The rail says *Popular to get you started* (cold start), and the chip shows
   the Flagsmith variation I was assigned. If it is A (traditional), open another incognito window until you get B, or point out
   that A deliberately ignores browsing.
2. Click **Fitness** and open Stride Pro Running Shoes, the Sports T-shirt and the Resistance Bands, spending a few seconds on each.
3. The **Live interest engine** panel shows *Fitness, Primary, Browsing interest*. Recommendations now read
   "Recommended because you've recently explored running shoes".
4. Search "gaming". Open the mechanical keyboard, the gaming mouse and the headset, and add the mouse to the cart.
5. Gaming becomes Primary and *Emerging ↑*, Fitness turns *Secondary / Declining ↓*, and Gaming shows *Purchase intent*
   because of the cart. The recommendations have moved to gaming.

## Part 2: Old Experience (sign in as Asha (demo) via the top-right menu → My ShopWise)

6. "Every purchase tells a story": animated counters (61 orders, ₹24k+), favourite categories.
7. Scroll: category distribution, interest changes over time, monthly spend (all from actual orders).
8. Purchase timeline: Toned Milk *Bought 26×*, Farm Eggs *18×*. Repeated products are highlighted.
9. The transition: "But do you know what you'll need next month?"

## Part 3: New Experience

10. Click **NEW EXPERIENCE** (or *Switch to the New Experience*). The toggle keeps all the data.
11. 02 Purchase Patterns: rice, oil, eggs, milk and protein are *Confirmed* (every 30/30/10/7/30 days), with restock rings and purchase-date evidence.
    The coffee is *Uncertain* (irregular gaps) and the toothpaste is *Uncertain* (only 2 purchases). One-time purchases are listed as not forecast.
12. 03: click **PREDICT MY UPCOMING MONTH'S BUDGET**. Each step shows real backend output
    ("73 purchase lines across 61 orders", "5 confirmed, 1 likely, 2 uncertain, 3 one-time"…).
13. 04: about ₹2,450 for next month. Show actual vs predicted, the category split, the restocking calendar, and the product table with price
    sources ("last price paid") and confidence. Uncertain items appear greyed out and are left out of the total. Potential savings are listed.
14. Insights: one at a time, each tied to a computed fact. Point out the source label (Gemini or Template) and the number-validation guarantee.
15. 05: set the budget to ₹2,200 and the status turns *Over budget*. Remove the protein powder, add "Bananas ₹60", and the status changes to *Within budget*.
16. **Save my monthly shopping plan**, reload the page, and the plan is still there. "ShopWise never places an order for you."

## Part 4: Flagsmith experiment (/admin)

17. Experiment "Real-Time Personalization vs Traditional Recommendations" is running. Point out the enrolled counts per variation.
18. Variation A = popular products; Variation B = AI-personalised. Customers were assigned by Flagsmith's `get_experiment_flag`
    using a stable identifier.
19. Metrics: product engagement (primary), CTR, add-to-cart, purchase conversion and order value, all computed by Flagsmith.
20. Winner banner: shown only if Flagsmith's chance to win is ≥95% with an interval above zero.
21. Be explicit: "This traffic is **simulated** (`scripts/simulate_traffic.py`). The simulated shoppers have a hidden interest and the same
    click probabilities in both variations, so the difference comes only from what each variation recommended. These are real
    Flagsmith statistics over simulated behaviour, not evidence about real customers." Untick *Include simulated shoppers* to show it.

## On-screen shopping assistant (1 min)

Open any shopping product page in another window (any store). In ShopWise click **Shopping assistant**, then **Allow screen access**, and pick
that window in the browser's prompt. Within a few seconds a popup says "Looks like you're shopping" with the product name, price and site
it read on the device. Fix anything, then **Send to ShopWise**. It matches the catalogue, compares prices and shows similar products. The interest
engine and recommendations update straight away. Point out: "Screenshots never leave this laptop; only what I confirm is sent."
(On macOS, give the browser Screen Recording permission once in System Settings beforehand.)

## Privacy (optional, 20 s)

On /me, untick **Personalisation**: recommendations fall back to best-sellers marked *opted out*, and nothing is tracked or enrolled.
**Clear activity** deletes browsing history but keeps orders.
