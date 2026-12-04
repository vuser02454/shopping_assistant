# ShopWise AI

**Understand your interests. Predict your needs. Plan your budget.**

ShopWise AI is a **shopping intelligence assistant**, not another e-commerce marketplace. With the customer's
permission it watches shopping on other websites (Amazon, Flipkart, quick-commerce apps…) through **screen recording
with on-device text recognition**. It works out what the customer looked at, carted and bought, and turns that into:
- interests and recommendations;
- a catalogue built from real purchases;
- spending and budget intelligence.

Two **Flagsmith** experiments measure whether these experiences actually help.

> **Flagsmith Hackathon · Track 1 — Test Something Real.** A working application with real feature-flagged
> experiments, real event tracking and honest result reporting. See [Why this fits Track 1](#14-why-shopwise-ai-fits-track-1--test-something-real).

| | |
|---|---|
| ![Landing](shopwise/docs/screenshots/01-landing.png) | ![Personal catalogue](shopwise/docs/screenshots/02-personal-catalogue.png) |
| Landing film | Catalogue built from confirmed purchases (seeded demo account) |
| ![Variant B budget](shopwise/docs/screenshots/05-variant-b-budget.png) | ![Admin experiment](shopwise/docs/screenshots/08-admin-experiment-1.png) |
| Variant B: budget intelligence | Admin: Flagsmith results (simulated traffic, see §8) |

---

## Table of contents

1. [The problem](#1-the-problem)
2. [What we built](#2-what-we-built)
3. [Screen recording: how ShopWise sees shopping](#3-screen-recording-how-shopwise-sees-shopping)
4. [Flagsmith experimentation](#4-flagsmith-experimentation)
5. [Architecture](#5-architecture)
6. [Budget intelligence](#6-budget-intelligence)
7. [Installation and setup](#7-installation-and-setup)
8. [Testing the Flagsmith experiments](#8-testing-the-flagsmith-experiments)
9. [Automated tests and evaluation](#9-automated-tests-and-evaluation)
10. [Demo walkthrough for judges](#10-demo-walkthrough-for-judges)
11. [Privacy and security](#11-privacy-and-security)
12. [Troubleshooting](#12-troubleshooting)
13. [Limitations and future work](#13-limitations-and-future-work)
14. [Why ShopWise AI fits Track 1 — Test Something Real](#14-why-shopwise-ai-fits-track-1--test-something-real)
15. [Repository map and further documentation](#15-repository-map-and-further-documentation)

---

## 1. The problem

People shop across many sites and apps, and their spending is scattered. Each store only knows its own cart. Nobody
helps the customer answer simple questions:
- What do I actually buy again and again?
- How much have I really spent this month, as opposed to how much is sitting in carts?
- What will I probably need, and spend, next month?
- Am I on track for the budget I set myself?

Store recommendations push more buying. Budgeting apps need the customer to type everything in by hand.

ShopWise AI collects the shopping signal **where it already happens, on the customer's screen**, with permission and
on the device. It keeps browsing, carts and confirmed purchases strictly apart, and turns them into explainable
interests, forecasts and budget guidance. **Every number is calculated deterministically by the backend; AI only
rewords.**

## 2. What we built

| Capability | What it does | Where |
|---|---|---|
| **Screen recording and on-device OCR** | The desktop app (Electron) reads the screen with Tesseract on the device and recognises shopping activity | `shopwise/desktop/` |
| **Shopping activity recognition** | Classifies screens: viewed, added to cart, removed, wishlisted, checkout, purchase, subscription, payment. Works out *what each line on screen is* (bought item, recommendation, delivery rider, fee…) before choosing a product | `desktop/src/detect.cjs`, `semantics.cjs`, `layout.cjs` |
| **Real-time interest detection** | Weighted, time-decayed interest profile from behaviour | `backend/app/engines/interest.py` |
| **Recommendations** | Popularity-based (A) vs interest-personalised (B): Flagsmith experiment 1 | `engines/recommend.py` |
| **Personal catalogue** | Built **only** from confirmed purchases (empty without any), with product intelligence: the shopping journey and evidence for each product | `engines/catalogue.py`, `components/PersonalCatalogue.tsx` |
| **Favourites and related products** | Most-revisited products; related items from the catalogue, from what the customer saw on other shops (real prices and links), and optional web search | `services.favourite_products`, `related_products` |
| **Expenditure intelligence** | Confirmed monthly and year-to-date spending, categories, coverage, forecast, allocation, alerts, scenarios | `engines/budget_intelligence.py`, `components/BudgetDashboard.tsx` |
| **Conditional budget tips** | Six deterministic rules; a tip appears only when its condition holds on the customer's own data | `budget_intelligence.budget_tips` |
| **Recurring payments** | Subscriptions and bills from confirmed payments, with evidence and confidence | `engines/recurring_expenses.py` |
| **Ask ShopWise** | A chat that answers from the customer's own data; Gemini (optional) may only reword, and every number is checked | `engines/chat.py` |
| **Flagsmith experiments** | Experiment 1: recommendations (running). Experiment 2: Shopping vs Budget Intelligence (created, awaiting launch) | `backend/app/experiment.py` |
| **Admin analytics** | Customers, experiment results from Flagsmith, per-variant analytics with real, demo and simulated customers kept apart | `frontend/src/app/admin/` |
| **ML pipeline** | Datasets, labelling tool, element detector and evaluation (research and offline only) | `backend/ml/`, [docs/ML.md](shopwise/docs/ML.md) |

**Screen recording is the core of the product, not a demo add-on.** It is how ShopWise learns about shopping that
happens outside ShopWise. Both Flagsmith variants of experiment 2 keep it in full.

**Stack:**
- **Web:** Next.js 16, React 19, TypeScript, Tailwind CSS 4.
- **Desktop:** Electron 45 and Tesseract.js.
- **Backend:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16.
- **Experimentation:** the Flagsmith Python SDK and Admin API.
- **AI:** Google Gemini, optional, wording only.

Light (sandstone) and dark (royal-blue) themes, with Light / Dark / System in the top bar.

## 3. Screen recording: how ShopWise sees shopping

```mermaid
sequenceDiagram
    actor C as Customer
    participant W as ShopWise website (My ShopWise)
    participant D as Desktop assistant (Electron)
    participant S as Shopping site (e.g. Flipkart)
    participant A as FastAPI backend
    C->>W: Start recording
    W->>D: start (website bridge, ShopWise origin only)
    D->>C: macOS Screen Recording permission (first time)
    loop every 3 s while recording
        D->>S: capture screen (sensitive screens skipped)
        D->>D: OCR on device → roles → action + product + price
    end
    D->>A: POST /screen-detections (text only: name, price, site, action)
    A->>A: purchase rules: order reference + confidence, else "pending"
    A-->>D: saved / needs confirmation
    C->>W: review · confirm · correct · undo
```

1. The customer opens **My ShopWise → Shopping activity** and presses **Start recording**. Nothing runs at launch.
2. On macOS the desktop app asks for **Screen Recording** permission the first time.
3. **OCR runs locally** (Tesseract in the desktop app); screenshots never leave the device.
4. Each screen is **classified**. Before choosing a product, the app works out what every line is: the order's item,
   a recommendation, the delivery rider, a fee, a menu. On a cart page every item row is read on its own.
5. The desktop assistant **saves add-to-cart and placed orders**. Product pages are remembered so the next cart or
   order screen can name the item.
6. The customer can **review, correct or undo** anything. Dashboard → Activity shows every record with its status and
   confidence.
7. **A purchase is confirmed only with evidence.** That means an order or transaction reference read with high
   confidence on the order screen itself, or the customer's own confirmation. Otherwise it waits as *pending*.
   Browsing and carts are never purchases.
8. **Only confirmed transactions count as spending.** Pending, cancelled and refunded ones never do.

Safeguards:
- Recording starts only on request and can be paused or stopped.
- Card, CVV, OTP, UPI PIN, net-banking and password screens are **skipped**: nothing on them is read.
- Training-data sharing is **opt-in** (off by default), and the shared text is redacted.

A browser-only screen assistant also exists (screen-share prompt, popup confirmation). Details:
[desktop/README.md](shopwise/desktop/README.md), [docs/ARCHITECTURE.md](shopwise/docs/ARCHITECTURE.md).

## 4. Flagsmith experimentation

### 4.1 Configuration (self-hosted Flagsmith)

Everything is created idempotently by `shopwise/backend/scripts/bootstrap_flagsmith.py`.

| Item | Value |
|---|---|
| Flagsmith | Self-hosted, git submodule `flagsmith/` (its `docker-compose.yml` sets `EXPERIMENTATION_ENABLED: 'true'`), UI and API on http://localhost:8000 |
| Project / environment | "ShopWise AI" / "ShopWise Development" |
| Warehouse | Flagsmith database (Postgres), connected by the script |
| SDK | `flagsmith` Python SDK, **server-side only**: `get_experiment_flag(feature, identifier)` and `track_event(event, identifier, value)` |
| Identity | `cust_<customer id>`, stable per customer, so a customer keeps their variant across refreshes and devices |
| Secrets | Organisation API key and environment key stay in `backend/.env.local` (git-ignored); the browser never sees them |

### 4.2 Experiment 1: Real-Time Personalization vs Traditional Recommendations (running)

| | Variant A: `traditional` (control) | Variant B: `personalized` |
|---|---|---|
| Recommendations on the Shop page | Popularity-based | From the customer's current interest profile |

- **Feature:** `recommendation_experience`, 50/50.
- **Metrics:** `product_engagement` (primary), `recommendation_click`, `add_to_cart`, `purchase`, `order_value` (mean).
- **Events:** sent from the backend when a recommended product is clicked, wishlisted or carted, and on checkout.
- **Customers with personalisation off** are never evaluated, so they are never enrolled.

### 4.3 Experiment 2: ShopWise Shopping vs Budget Intelligence (created, not started)

Screen recording, OCR and detection, purchase confirmation, Undo, the personal catalogue, product intelligence and
privacy controls are **identical in both variants**. Only what is *presented* changes.

| | Variant A: `shopping` (control) | Variant B: `shopping_budget` |
|---|---|---|
| Screen recording, detection, confirmation queue, activity history | ✅ | ✅ |
| Interested / added to cart / bought, purchases with prices and quantities | ✅ | ✅ |
| **Favourites** → product intelligence → related products | ✅ | ✅ |
| Current-month confirmed spending (Overview figures, Expenses tab) | — | ✅ |
| Year-to-date and annual overview, highest and lowest month, categories | — | ✅ |
| Budget progress (actual / planned / predicted / target / remaining / month-end estimate) | — | ✅ |
| Conditional budget tips, alerts, what-if simulator | — | ✅ |
| My ShopWise "Total spent", spend chart, chapters 03–05 (AI prediction, monthly budget, plan) | — | ✅ |

**Related products, in both variants.** Prices are always labelled:
- the ShopWise catalogue (catalogue price);
- products the customer saw on real shops (the listed price read on their screen, the exact link read, else a shop
  or Google Shopping search);
- optionally, Gemini with Google Search (search links, **never** prices).

ShopWise does not sell these products.

**Assignment and events.**
- **Assignment.** `GET /experiments/budget-intelligence` evaluates `budget_intelligence_experience` on the server.
  A request can't choose its variant.
- **Who isn't enrolled.** Customers aren't enrolled when the experiment is not running, when personalisation is off,
  or when Flagsmith is unreachable. They get the full experience (B) exactly as before the experiment, so nothing
  changes until launch.
- **Events.** `POST /experiments/budget-intelligence/events` accepts only an allow-list:
  - `budget_dashboard_view`
  - `budget_tip_view`, `budget_tip_action`
  - `budget_simulation`
  - `favourite_click`, `related_click`
  - `product_intelligence_view`

  The variant is attached by the server, and events of customers who aren't enrolled are dropped. Each event goes to
  Flagsmith and is copied to `experiment_events` with the experiment name and version.
- **Primary metric: `budget_adherence`.** It is the share of customer-months, among enrolled customers with an active
  monthly budget and a tracked month, that ended at or under budget (1 / 0, aggregated as a mean).
  `scripts/close_budget_month.py` writes it once per customer-month. Customers without a budget are not in the
  denominator. **Spending less is not treated as success by itself.**
- **Secondary metrics:** dashboard visits, tips viewed and acted on, favourite and related clicks. Guardrails come
  from the shared screen tables: customers recording, detections, confirmed purchases, the customer correction rate
  and the purchase false-positive rate.

**Conditional budget tips** (backend rules, never generic advice). Each tip shows its condition, the figures, why it
appeared, a practical action and the data period.

| Condition | Shows |
|---|---|
| Spending pace projects above the monthly budget | Spent so far, expected month-end, amount above, days left, daily limit (or "you're already over") |
| A category exceeds its allocation (only if an allocation exists) | Category, allocated, spent, amount over, action |
| A confirmed or likely recurring payment is due before the month ends | Name, amount, date, budget left after it |
| Projection within 10% of the budget (at risk) | Remaining budget, days left, maximum per day, month-end position |
| Comfortably below budget (≤ 75% projected, from day 10) | A positive note, **without** encouraging spending |
| Fewer than 2 complete months of confirmed data | "Not enough confirmed spending data to generate a reliable budget recommendation yet." |

With no budget target set, budget progress and tips stay off, and the page asks the customer to set one. Budget
thresholds are also tracked as alerts (70 / 90 / 100%, configurable).

### 4.4 Results and decision rule

- **Flagsmith computes the results** (lift, credible interval, chance to win, sample-ratio check). ShopWise only
  displays them.
- **A winner is shown only** when the chance to win is at least 95% **and** the 95% interval excludes zero, on the
  primary metric.
- **Experiment 2's own analytics** add adherence with 95% Wilson intervals. A two-proportion test runs only with at
  least 30 real customers per variant.
- **Real, demo and simulated customers** are never mixed.

## 5. Architecture

```mermaid
flowchart LR
    C([Customer]) --> W[Next.js website<br/>shop · My ShopWise · dashboard · admin]
    C --> D[Electron desktop app<br/>website window + screen assistant]
    D -->|screen capture| O[On-device OCR<br/>+ semantic roles + activity detection]
    O -->|text only| API
    W -->|REST, session header| API[FastAPI backend]
    API --> DB[(PostgreSQL<br/>activity · ledger · purchases · budgets)]
    API --> E[Intelligence engines<br/>interest · recommend · catalogue · budget · recurring · chat]
    E --> DB
    API <-->|get_experiment_flag · track_event| F[Flagsmith<br/>features · experiments · metrics]
    API -->|Admin API: results| F
    API --> AD[Admin analytics]
    subgraph Variants["One application, two presentations (experiment 2)"]
      VA[A · shopping<br/>activity, favourites, related]
      VB[B · shopping_budget<br/>+ spending, YTD, progress, tips]
    end
    API -->|variant decided server-side| Variants
    Variants --> W
```

| Component | Responsibility |
|---|---|
| **Next.js frontend** (`shopwise/frontend`) | Pages and UI. It never calculates money; it shows backend figures, hides or shows views according to the server-decided variant, and sends allow-listed experiment events |
| **Electron desktop app** (`shopwise/desktop`) | Opens the website; runs the screen assistant (capture → OCR → roles → detection) on the device; sends only extracted text |
| **FastAPI backend** (`shopwise/backend/app`) | Identity (session header and demo sign-in), purchase rules, ledger, every calculation, Flagsmith SDK and Admin API |
| **PostgreSQL** | Customers, activity events, screen detections, screen transactions (ledger), purchases, budgets, experiment event copies |
| **Intelligence engines** (`backend/app/engines`) | Pure, unit-tested functions: interest, recommendations, recurring patterns, catalogue, budget intelligence, insights |
| **Flagsmith** | Variant assignment, exposure and event collection, experiment statistics |

## 6. Budget intelligence

Three kinds of figures are kept apart and **never added together**:

| Kind | Source | Example |
|---|---|---|
| **Actual** | Confirmed transactions only. Each payment is counted once; refunds and cancellations are excluded; currencies are never combined | "Spent this month ₹3,125" |
| **Planned** | The customer's budget, savings target and category allocations | "Monthly budget ₹6,000" |
| **Predicted** | Forecasts and upcoming estimates | "Month-end estimate ₹3,270 (32% confidence)" |

**Predictions never become actual spending.**

- **Monthly and year-to-date.** Confirmed spending since 1 January.
  - Each month is labelled *full*, *partial*, *in progress* or *not tracked*. Before tracking began there is no data;
    it isn't zero.
  - Shows the highest and lowest complete month, category totals, and the variance against saved monthly targets.
  - Nothing is extrapolated.
- **Category breakdown.** 11 cost categories (Groceries … Other), each with its share and marked essential,
  discretionary or uncertain. The customer can correct any transaction's category.
- **Forecasting.**
  - Four methods are backtested on the customer's own complete months: 3-month mean, weighted moving average
    (0.5/0.3/0.2), exponential smoothing and last month.
  - The lowest-error method is used. Large one-off purchases are left out of the forecast base.
  - Confidence reflects history length and backtest error.
- **Allocation.** A suggested split that adds up exactly to the budget. Essentials are kept whole first, and any
  shortfall is reported.
- **Also:** upcoming expenses (recurring payments, replenishment estimates) that can be accepted, edited or dismissed;
  a what-if simulator that never changes records; alerts; and the tips in §4.3.

Formulas and evaluation are in [docs/BUDGET_INTELLIGENCE.md](shopwise/docs/BUDGET_INTELLIGENCE.md).

## 7. Installation and setup

### 7.1 Prerequisites

| Tool | Version | Check |
|---|---|---|
| Git | any recent | `git --version` |
| Docker Desktop | running | `docker info` |
| Python | 3.11+ | `python3 --version` |
| Node.js and npm | Node 20+ | `node -v && npm -v` |
| GNU make | macOS: included with the Xcode Command Line Tools | `make -v` |
| psql (PostgreSQL client) | only for the Supabase security tests | `psql --version` |

**Windows.** The Makefile uses Unix paths (`.venv/bin`), so run the commands from **WSL2** or **Git Bash with make**.
The project was developed and tested on macOS; the Windows desktop build was produced on macOS and hasn't been run on
a Windows PC.

### 7.2 Clone

```bash
git clone --recurse-submodules https://github.com/vuser02454/shopping_assistant.git
cd shopping_assistant/shopwise
# Already cloned without submodules? Run: git submodule update --init
```

### 7.3 Install dependencies and the database

```bash
make install                 # backend/.venv (pip install -r requirements.txt) + frontend npm install
(cd desktop && npm install)  # desktop app dependencies (make install doesn't cover the desktop app)
make db-up                   # ShopWise PostgreSQL in Docker on localhost:5434
cp backend/.env.example backend/.env.local
cp frontend/.env.example frontend/.env.local
make migrate                 # alembic upgrade head (creates every table)
make seed                    # catalogue (52 products) + 2 demo accounts: "Asha (demo)" with history, "Rohan (demo, new customer)"
```

### 7.4 Environment variables (`backend/.env.local`)

| Variable | Required | Purpose / where it comes from |
|---|---|---|
| `DATABASE_URL` | yes (default works) | `postgresql+psycopg://shopwise:shopwise@localhost:5434/shopwise` |
| `CORS_ORIGINS` | yes (default works) | `http://localhost:3000` |
| `ADMIN_TOKEN` | yes, for `/admin` | Any long random string. You type it on the Admin page. It also lets the traffic simulator mark its shoppers as simulated |
| `FLAGSMITH_API_URL` | yes, for the experiments | `http://localhost:8000` |
| `FLAGSMITH_MASTER_API_KEY` | yes, for the experiments | Flagsmith → **Organisation settings → API Keys** → create a key |
| `FLAGSMITH_ADMIN_EMAIL` / `FLAGSMITH_ADMIN_PASSWORD` | first bootstrap only | The Flagsmith account you created; used once to create or rename the project |
| `FLAGSMITH_PROJECT_ID` | optional | Reuse an existing project (the self-hosted free plan allows one per organisation) |
| `FLAGSMITH_ENVIRONMENT_KEY`, `FLAGSMITH_EXPERIMENT_ID` | written by `make bootstrap` | Experiment 1 |
| `FLAGSMITH_BUDGET_EXPERIMENT_ID` | written by `--budget-experiment` | Experiment 2 |
| `FLAGSMITH_FEATURE_NAME`, `FLAGSMITH_BUDGET_FEATURE_NAME`, `BUDGET_EXPERIMENT_VERSION` | defaults | `recommendation_experience`, `budget_intelligence_experience`, `v1` |
| `BUDGET_EXPERIMENT_FORCE` | **QA only**, leave empty | `shopping` or `shopping_budget` forces a variant for everyone **without enrolling anyone** |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | optional | Without a key, explanations use deterministic templates (labelled as such). With one, Gemini only rewords computed facts; a sentence with a number that isn't in the facts is discarded |
| `WEIGHT_*` | optional | Interest-engine weights |

`frontend/.env.local` needs only `NEXT_PUBLIC_API_URL=http://localhost:8300`. **Never commit `.env.local`**; it is
git-ignored.

### 7.5 Flagsmith

```bash
make flagsmith-up            # cd ../flagsmith && docker compose up -d   (API + UI on http://localhost:8000)
```

1. Open http://localhost:8000, **sign up**, and create an organisation.
2. Create an **organisation API key** (Organisation settings → API Keys). Put it in `FLAGSMITH_MASTER_API_KEY`, and
   your login in `FLAGSMITH_ADMIN_EMAIL` and `FLAGSMITH_ADMIN_PASSWORD`.
3. Create both experiments:

```bash
make bootstrap               # project, environment, warehouse, feature, 5 metrics, experiment 1 (started)
cd backend && .venv/bin/python -m scripts.bootstrap_flagsmith --budget-experiment && cd ..   # experiment 2 (NOT started)
```

Both commands print the ids they create and write the keys to `backend/.env.local`.

### 7.6 Run (one terminal each)

| What | Command (from `shopwise/`) | URL |
|---|---|---|
| PostgreSQL | `make db-up` | localhost:5434 |
| Flagsmith | `make flagsmith-up` | http://localhost:8000 |
| FastAPI backend | `make backend` | http://localhost:8300 (OpenAPI docs: http://localhost:8300/docs) |
| Next.js frontend | `make frontend` | http://localhost:3000 |
| Electron desktop app | `cd desktop && npm start` | opens the website; needs the frontend and backend |

Pages:
- `/`: landing film
- `/shop`: shop, recommendations, your catalogue, search
- `/me`: My ShopWise (Shopping activity, chapters)
- `/dashboard`: screen activity, Overview / Activity / Cart / Purchases / Recurring / Expenses / Budget
- `/admin`: admin analytics (needs `ADMIN_TOKEN`)
- `/admin/labels`: labelling tool

Sign in as a demo account from the top bar (*Guest session* → **Asha (demo)**).

## 8. Testing the Flagsmith experiments

**1. Start everything** (§7.6) and check that the services answer: `curl http://localhost:8300/health` returns
`flagsmith_configured: true`.

**2. Check stable assignment.**

```bash
H="X-Session-Id: judge-$(date +%s)"
curl -s localhost:8300/experiments/budget-intelligence -H "$H"   # repeat: same answer every time
curl -s "localhost:8300/recommendations?limit=4" -H "$H" | python3 -c "import json,sys; print(json.load(sys.stdin)['variant'])"
```
- **Different sessions:** they are different customers, so they can get different variants of experiment 1.
- **Experiment 2 before launch:** it answers `"enrolled": false, "variant": "shopping_budget"`, because it isn't
  started yet.

**3. Compare the two variants of experiment 2 without enrolling anyone.** Restart the backend with the QA override:

```bash
cd backend
BUDGET_EXPERIMENT_FORCE=shopping .venv/bin/uvicorn app.main:create_app --factory --port 8300         # Variant A
BUDGET_EXPERIMENT_FORCE=shopping_budget .venv/bin/uvicorn app.main:create_app --factory --port 8300  # Variant B
```
- **Variant A:**
  - `/dashboard` has no Expenses or Budget tab and no "Spent this month". Favourites, the confirmation queue and
    activity are there.
  - `/dashboard/budget` explains it isn't part of the experience.
  - `/me` shows chapters 01–02, and **Start recording** is present.
- **Variant B:** everything above, plus the spending views, year to date, budget progress and tips.
  - To see a tip, set a budget below Asha's month-end estimate in **Budget → Your plan**.
  - Reset it afterwards: clear the budget field and **Save plan**.

When you're done, go back to `make backend` with no override.

**4. Generate representative activity:**
- **Recommendations:** browse `/shop` and click, cart and check out recommended products.
- **Simulated traffic, optional and labelled:**

```bash
make traffic USERS=400       # simulated shoppers (is_simulated=true), real HTTP requests to the API
```

**5. Check that events reach Flagsmith:**
- **Local copy:** every event is copied to `experiment_events` with `sent_to_flagsmith`.
- **Flagsmith UI:** open the experiment and its exposures.
- **Live tests:** `make test-live` runs 2 tests against your running Flagsmith. They **add `livetest_` identities to
  experiment 1**, so run `make fresh-experiment` afterwards to start clean.

**6. Read the results:** `/admin` → enter `ADMIN_TOKEN`.
- **Experiment 1 panel:** Flagsmith's enrolled counts, metrics, lift, interval and chance to win per variant, with
  "Refresh results from Flagsmith".
- **Experiment 2 panel:** status, plus per-variant analytics with real, demo and simulated customers kept apart.

> **Honest reading of the current results.** In this repository's local Flagsmith, experiment 1 has 200 + 200
> enrolled identities, and **they are almost all simulated shoppers** from `make traffic`. Each simulated shopper has
> a hidden interest and clicks recommendations matching it more often, so the simulator *by construction* favours the
> personalised variant. Flagsmith's "B wins, +55% engagement" therefore shows that the **pipeline works end to end**
> (assignment → events → warehouse → inference). It is **not** evidence about real customers. Experiment 2 has no
> results: it is created but not started.

**7. Launch experiment 2** (only after review):
`cd backend && .venv/bin/python -m scripts.bootstrap_flagsmith --start-budget-experiment`. Then schedule
`.venv/bin/python -m scripts.close_budget_month` for the 1st of each month. The checklist is in
[docs/FLAGSMITH.md](shopwise/docs/FLAGSMITH.md).

## 9. Automated tests and evaluation

### 9.1 Automated tests

Last run on 29 November 2026, on macOS:

| Suite | Command (from `shopwise/`) | Result |
|---|---|---|
| Backend (engines + API on a Postgres test DB) | `cd backend && .venv/bin/python -m pytest -q` | **181 passed** (2 live tests deselected) |
| Frontend | `cd frontend && npm test && npx tsc --noEmit -p . && npx eslint src` | **8 passed**; TypeScript and ESLint clean |
| Desktop (detection, semantic roles, cart pages, OCR repair, privacy guard, purchase flow) | `cd desktop && npm test` | **68 passed** |
| Supabase migrations and RLS between customers | `supabase/tests/run.sh` | **50 checks, all passed** |
| ML pipeline | `make ml-test` (needs `make ml-install`) | **28 passed** |
| Live Flagsmith | `make test-live` | 2 tests; **not run for this README** (they add identities to the running experiment) |

`make test` runs the backend, frontend and (if installed) ML suites together.

### 9.2 Model and method evaluation (offline)

These are separate from the tests above; full reports are in `shopwise/datasets/reports/`.

| Evaluation | Result | Caveat |
|---|---|---|
| Semantic-role suite (`node desktop/scripts/eval-semantics.cjs`) | Precision 1.0, recall 1.0, 0 false purchases on 36 screens | Hand-written screens, tuned on; the first-run numbers (precision 0.93) are the less biased estimate |
| Product-name extraction on 300 Klarna pages from unseen merchants | 16.7% → 22.7% correct after the OCR-layout repair (McNemar p = 0.01) | Absolute accuracy is still low |
| Element detector (ML, research only) | Held-out mAP@0.5 0.67 | Non-commercial licence; not used in the app |
| Budget forecast backtest (`python -m scripts.eval_budget_forecast`) | 3-month mean chosen, MAE ₹1,566, WAPE 61% | **One seeded demo customer, 2 backtest months**: a smoke test, not accuracy evidence |

### 9.3 Live experiment results

These come from Flagsmith; see §8, step 6. Simulated demonstration traffic is labelled everywhere and is not real
customer evidence.

## 10. Demo walkthrough for judges

The steps need the **seeded data** (`make seed`) and **demo account Asha**. Steps 4–7 need the **desktop app on
macOS** with Screen Recording permission and a real shopping site.

1. **Open** http://localhost:3000. The landing film shows four lines in one play.
2. **Shop** (`/shop`): recommendations (experiment 1 variant shown in the badge), then **Your catalogue**, built from
   Asha's confirmed purchases. Click a card to open **product intelligence** (journey and evidence).
3. **My ShopWise** (`/me`) → *Shopping activity* → **Start recording** (the desktop app opens its assistant).
4. On a shopping site, **add a product to the cart**. The sidebar saves it as *Added to cart* with name, price and
   site. On a cart with several items, each item is saved separately.
5. Place an order (on a test store). Without a readable order reference, the purchase waits: **Confirm** it in the
   sidebar or on Dashboard → Overview.
6. **Dashboard → Activity** shows each record with its status and confidence; Undo works.
7. Show a **sensitive screen** (a card form): it is skipped, and nothing is saved.
8. **Compare the variants** (§8, step 3): Variant A has no spending views; Variant B has the **Budget** tab.
9. **Variant B Budget tab:**
   - this month's confirmed spending, year to date, highest and lowest month;
   - budget progress against the target;
   - a conditional tip once a budget is set;
   - the what-if simulator.
10. **Favourites** (both variants): open one and see its related products, with every price labelled.
11. **Admin** (`/admin`): the experiment 1 results with the simulated-traffic note, and the experiment 2 panel
    (created, not started).

## 11. Privacy and security

| Area | What is enforced |
|---|---|
| Consent | Recording starts only when the customer presses Start; the first time on macOS there is a permission prompt; Pause and Stop are always available |
| On device | OCR runs locally; only extracted text (name, price, site, action) is sent; screenshots never leave the device unless the customer opts in to share training samples at the "text and screenshot" level |
| Sensitive screens | Card number, CVV, expiry, OTP, UPI PIN, net-banking and password screens are skipped entirely |
| Financial integrity | Views, carts, wishlists and checkout screens are never purchases; purchases need an order reference read with high confidence on the confirmation screen, or the customer's confirmation; pending, cancelled and refunded don't count |
| Customer isolation | Every query is scoped to the customer resolved on the server; no endpoint accepts another customer's id; Supabase RLS policies are tested (`supabase/tests/`) |
| Experiments | Variants are decided on the server; events are allow-listed; personalisation off means no enrolment; Flagsmith keys are server-side only |
| AI | Gemini never calculates; it only rewords computed facts, and any sentence with a number not in the facts is discarded |
| Data control | Undo or delete any detection; *Clear activity* deletes history; turning off training sharing deletes every shared sample |

## 12. Troubleshooting

| Symptom | Fix |
|---|---|
| Red banner "The ShopWise API is not reachable" | `make backend` (port 8300) |
| Backend error mentioning port 5434 | Start Docker Desktop, then `make db-up` |
| `make bootstrap`: "experimentation_enabled: false" | Use the bundled `flagsmith/docker-compose.yml` (it sets `EXPERIMENTATION_ENABLED: 'true'`); `make flagsmith-up` |
| `make bootstrap`: "FLAGSMITH_MASTER_API_KEY missing" | Create an organisation API key in the Flagsmith UI (§7.5) |
| Shop shows "Flagsmith not configured" | Flagsmith not running, or keys missing in `backend/.env.local` |
| Style changes don't appear | The dev server sometimes stops rebuilding `globals.css`: stop and rerun `make frontend`, then hard-reload |
| Desktop app "Can't reach the ShopWise website" | `make frontend`, then **Try again** |
| Desktop assistant asks for screen permission | macOS System Settings → Privacy & Security → Screen Recording → enable the app, then restart it |
| A packaged desktop app behaves like an old version | It doesn't update itself: `cd desktop && npm run dist:mac` and replace the copy |

More: [shopwise/README.md → Troubleshooting](shopwise/README.md#troubleshooting).

## 13. Limitations and future work

**Implemented but limited:**
- **Sign-in is a demo picker** (session header + seeded accounts), not real authentication. Data is filtered per
  customer on the server, but anyone can pick a demo account.
- **Experiment 2 is configured but not launched.** It has no results. Adherence uses the customer's current budget,
  because when a budget was set isn't recorded.
- **Experiment 1's results** come from simulated shoppers (§8) and say nothing about real customers yet.
- **Screen reading depends on OCR.** Product-name accuracy on unseen shops is low (about 23%). Dimmed pop-ups and
  small coloured prices can leave fields empty; they are shown as "please check", never guessed.
- **Budget forecast accuracy on real customers is unknown** (one seeded customer with enough history).
- **Off-catalogue spending** lands in "Other" until the customer corrects it.
- **Related products** have prices only from the catalogue and from what the customer saw on screen; there is no live
  price source, and images exist only for catalogue products.
- **The light theme** puts white text on `#B69D74` (2.6:1), below the usual readability minimum.

**Not implemented (future work):**
- Real authentication.
- Merchant-based categorisation.
- Seasonality in forecasts.
- Automatic month-end snapshots.
- Telemetry for recording failures and latency (guardrails).
- Using the trained ML detector in the app (blocked by licences and labels).
- Running the Windows build on Windows.

## 14. Why ShopWise AI fits Track 1 — Test Something Real

- **A real use case and a working app.** Customers shop across many stores; ShopWise turns their real on-screen
  shopping into intelligence. Website, desktop app, backend, database and tests all run locally from this repository.
- **Real feature-flagged experiments.** Two Flagsmith experiments with server-side, stable assignment, real
  exposures, real `track_event` metrics and Flagsmith's own Bayesian results. The application isn't duplicated:
  variants change presentation inside one codebase.
- **Measurable customer behaviour.**
  - *Experiment 1:* do recommendations that follow current interests increase engagement?
  - *Experiment 2:* does adding budget intelligence to shopping intelligence help customers finish the month within
    their own budget?

  Experiment 2's primary metric is adherence to the customer's *own* target, not "spend less", plus engagement and
  recording guardrails.
- **Screen recording as the data source.** It is identical in both variants, so the experiment isolates the effect of
  how the intelligence is presented.
- **Honest results.** Simulated traffic is labelled everywhere, a winner needs 95% chance to win and an interval
  excluding zero, and experiment 2 stays unlaunched until reviewed.

## 15. Repository map and further documentation

| Path | What it is |
|---|---|
| [`shopwise/`](shopwise/) | The application: `frontend/`, `backend/`, `desktop/`, `docs/`, `Makefile`, detailed [README](shopwise/README.md) |
| `flagsmith/` | Self-hosted Flagsmith (git submodule) |
| `shopwise/backend/app/experiment.py` | Flagsmith SDK wrapper (both experiments) |
| `shopwise/backend/app/flagsmith_admin.py` | Flagsmith Admin API client (results, experiments, metrics) |
| `shopwise/backend/scripts/` | `seed`, `bootstrap_flagsmith`, `simulate_traffic`, `close_budget_month`, `eval_budget_forecast` |
| `shopwise/supabase/` | Supabase migrations with RLS and their tests |
| `shopwise/datasets/` | Dataset manifests, licences, evaluation reports (raw data is never committed) |
| `shopwise/docs/screenshots/` | Real screenshots of the running app with the seeded demo account ([index](shopwise/docs/screenshots/README.md)) |
| `archive/` | Archived earlier project; parts of its Flagsmith client are reused |
| `shopping_trends.csv` | Kaggle "Customer Purchase Behavior" dataset (3,900 rows), kept for planned work |

**Documentation:**
- [Flagsmith set-up and both experiments](shopwise/docs/FLAGSMITH.md)
- [Budget intelligence: formulas and evaluation](shopwise/docs/BUDGET_INTELLIGENCE.md)
- [Architecture](shopwise/docs/ARCHITECTURE.md)
- [API](shopwise/docs/API.md)
- [Demo script](shopwise/docs/DEMO.md)
- [ML pipeline](shopwise/docs/ML.md)
- [Desktop app](shopwise/desktop/README.md)
- [Detailed project README](shopwise/README.md)
