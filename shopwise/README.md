# ShopWise AI

**Understand your interests. Predict your needs. Plan your budget.**

ShopWise AI is an e-commerce demo that:

1. learns what a customer is interested in *right now* from their behaviour and recommends products to match,
2. finds products they buy repeatedly and predicts next month's shopping budget as an editable plan,
3. runs a real **Flagsmith Experimentation** A/B test: *Real-Time Personalization vs Traditional Recommendations*,
4. records shopping on other sites with an **on-screen shopping assistant**, started from the website (**My ShopWise →
   Shopping activity → Start recording**). With the customer's permission it reads the screen on the device, notices shopping
   (words like "add to cart", "buy now" or a price) and saves the product under **Interested**, **Added to cart** or **Bought**.
   Everything recorded is listed in that same section, with Undo,
5. ships a **desktop app**, ShopWise AI for macOS and Windows (`desktop/`). It opens the full ShopWise website in its own
   window; the screen assistant is an extra feature inside it (a panel docked on the right of the screen, started from the
   site). It uses the same session and customer as the website on screen. See [desktop/README.md](desktop/README.md),
6. has a **chat assistant, Ask ShopWise** (the *Ask* button in the top bar, on every page). It answers from the customer's
   own data: what to buy, current interests, what they buy regularly, next month's budget, the cart, what was recorded
   from the screen, privacy, and product search, with product cards that can be added to the cart. It works without any
   AI key (template answers); with `GEMINI_API_KEY` set, Gemini rewords the answer but a rewrite that changes any number is
   rejected,
7. has a **screen-activity ML pipeline** ([docs/ML.md](docs/ML.md)): four datasets (Quick Commerce screen recordings,
   Synerise RecSys 2025 events, Klarna product pages as WTL boxes and screenshots) inspected, de-duplicated and split
   without leakage; a shopping-element detector (held-out mAP@0.5 0.67 on unseen merchants) and a next-event model
   trained and evaluated; the detector reads product names far better than the existing rules (70% vs 31%); a model
   registry with promotion rules and rollback,
8. has a **labelling tool in the app**: **Admin → Label recordings** (`/admin/labels`, admin token). Step through the
   recordings' frames, mark where each shopping action happens (added to cart, removed, wishlisted, checkout, purchase,
   payment, subscription…) with the product, price and quantity seen on screen, and mark a recording fully reviewed.
   These human labels are the only ground truth for the activity model. An **AI suggestions** panel offers drafts read
   from the screen text (marked AI-generated, never counted until a person checks and saves them),
9. lets customers **share shopping moments for training (opt-in)**: in My ShopWise → Shopping activity → *Help improve
   detection* (Off by default · Text only · Text and a small screenshot). When the desktop assistant saves an add to
   cart, removal, wishlist, checkout, purchase, payment or subscription, it sends that moment to the database
   (`screen_ml_samples`) for future training. Views and payment / OTP / sign-in screens are never sent. The customer's
   confirmation or correction of the detection becomes the sample's label. Turning it off deletes everything shared,
10. has a **personal catalogue built from confirmed purchases** (Shop → *Your catalogue*). With no confirmed purchase it
   is empty; after one it shows what you bought, other products in the same category and products in categories the
   catalogue lists as related (headphones → audio accessories). Views, carts, wishlists and unconfirmed detections never
   add anything; a refund or cancellation removes it again. Clicking a card opens **product intelligence**: what ShopWise
   read on screen, the shopping journey in order, confirmed purchases and spending, and evidence marked *AI detected*,
   *Customer confirmed* or *Transaction verified*,
11. has a **budget dashboard** (Dashboard → **Budget**, `/dashboard/budget`, [docs/BUDGET_INTELLIGENCE.md](docs/BUDGET_INTELLIGENCE.md)):
   actual (confirmed only), planned (yours) and predicted spending kept apart; month-by-month history with data
   coverage; a cost breakdown by category; a forecast chosen by backtesting four methods, with its confidence; a
   suggested allocation that adds up to your budget; alerts; upcoming estimated expenses; price changes; needs vs
   wants; year to date; conditional budget tips (only when a rule is met on your own data); and a what-if simulator,
12. has a **second Flagsmith A/B experiment, *ShopWise Shopping vs Budget Intelligence*** ([docs/FLAGSMITH.md](docs/FLAGSMITH.md)).
   Screen recording is identical in both variants. A presents the shopping intelligence (activity, purchases,
   **Favourites** with product intelligence and related products); B adds the spending and budget views. It is
   **created but not started**: until it is reviewed and started, nobody is enrolled and everyone sees B.

The landing page (`/`) is **the ShopWise film**: your product video playing full-screen on a loop with its own
soundtrack. All four lines are told within **one play** of the 5-second clip: the headline ("Every product you look at,
*wherever you shop.*") shows from the start, and "Spotted on your screen, *saved only with your OK.*", "Your interests,
*connected in real time.*" and "Next month's needs, *planned and budgeted.*" each appear at their quarter of the clip and
stay; later loops don't restart the text. Then **Explore ShopWise AI** (→ `/shop`) / **See my shopping story** (→ `/me`).
There is no scroll animation.

Sound: browsers only autoplay muted video, so on the website the soundtrack starts with one click on **🔊 Sound on**;
the desktop app plays it straight away. With *reduce motion* switched on, nothing plays: a still frame with all four
lines. The app itself lives on separate pages reached from the top navigation: **Shop** (`/shop`), **My ShopWise**
(`/me`) and **Admin** (`/admin`).

The customer dashboard (`/me`) opens with **Shopping activity**, then a scroll-driven story in two chapters:
**Old Experience** (My Shopping Choices) and **New Experience** (AI Budget Prediction).

### Look and feel

Two themes, switched with **Light · Dark · System** in the top bar (on phones, in the second row). The choice is saved,
applies at once and is set before the page draws, so there is no flash of the wrong theme. *System* follows the
computer's setting and updates live.

| | Light | Dark |
|---|---|---|
| Page background (one colour for the whole page) | Sandstone brown `#B69D74` | Royal blue `#14214D` |
| Cards | Deeper brown `#A58A62` | Lighter blue `#1B2C63` |
| Menus, dialogs, drawers | `#8F7755` | `#233879` |
| Buttons | Deep brown `#5E4C33` | Royal blue `#3155A4` (hover `#4169C1`) |
| Text | White, secondary text too | White; secondary text white at 78% |
| Lines | Cream hairline, 34% | Blue hairline, 22% |

- **No split backgrounds or background blocks.** Sections are set apart by 1px hairlines, layered card surfaces and
  soft shadows. `Split.tsx` keeps only the two-column layout.
- **Cards:** 1px line, soft shadow, 16px corners (22px for major containers, about 10px for controls); the line
  brightens and buttons lift slightly on hover; focus rings stay visible.
- **Type:** **Inter** for all interface text, **Inter Tight** for bold headings, metric titles and every number,
  **Instrument Serif** (`.display`) for large editorial headlines.
- **Contrast:** white on `#B69D74` is 2.6:1 (the colour as chosen); inside cards it is 3.3:1 and in menus and dialogs 4.3:1.
  Dark mode is 10:1 or better everywhere.

Tokens live at the top of `frontend/src/app/globals.css`: one semantic set (`--background`, `--surface`,
`--surface-secondary`, `--surface-raised`, `--primary`, `--primary-hover`, `--accent`, `--text-primary`,
`--text-secondary`, `--border`, `--shadow` …) with a value per theme on `html[data-mode]`; components use only these
(Tailwind `bg-bg`, `bg-surface`, `text-ink`, `bg-primary`, `text-on-primary` …). The theme switcher and the no-flash
script are in `components/ThemeSwitcher.tsx`. The desktop windows use the same values in `desktop/src/ui/styles.css`
(following the computer's light/dark setting), with the three fonts bundled in `desktop/src/ui/fonts/`.

```
Discover → Understand → Predict → Plan → Save
```

## Stack

| Layer | Tech |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4, Framer Motion, Recharts, Tesseract.js (web screen assistant) |
| Desktop | Electron 45, Tesseract.js (on-device OCR), electron-builder |
| Type | Inter, Inter Tight, Instrument Serif (Google Fonts via `next/font`; bundled woff2 in the desktop app) |
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16 |
| AI | Google Gemini (optional, explanations only), deterministic engines for every number |
| Experimentation | Flagsmith Python SDK (`get_experiment_flag`, `track_event`) + Flagsmith Admin API |

## Layout

```
shopwise/
├── backend/
│   ├── app/
│   │   ├── engines/        interest.py · recommend.py · recurring.py · budget.py · insights.py · chat.py
│   │   │                   catalogue.py (purchase-driven catalogue) · budget_intelligence.py (budget dashboard)
│   │   │                   screen_activity.py · expenses.py · recurring_expenses.py (pure, unit-tested)
│   │   ├── services.py     database-backed business logic
│   │   ├── main.py         FastAPI routes
│   │   ├── experiment.py   Flagsmith SDK wrapper (variants, events)
│   │   ├── flagsmith_admin.py  Flagsmith Admin API client (reused from the archived ShipSafe AI project)
│   │   └── models.py       SQLAlchemy schema
│   ├── alembic/            migrations
│   ├── scripts/            seed.py · bootstrap_flagsmith.py · simulate_traffic.py · eval_budget_forecast.py
│   ├── tests/              engine, API and live Flagsmith tests
│   ├── ml/                 screen-activity ML pipeline (own venv: requirements-ml.txt → .venv-ml), see docs/ML.md
│   │   ├── dataset/        fetch, inspect, parse WTL boxes, extract frames, de-duplicate, label taxonomy, splits
│   │   ├── annotation/     label store + schema (shared by /admin/labels and the standalone label_tool)
│   │   ├── training/ · evaluation/ · registry.py · models/registry.json
│   │   └── tests/          metrics, dataset pipeline, registry
│   └── app/labelling.py    Admin → Label recordings API (/admin/labels/*)
├── frontend/src/
│   ├── app/                / (landing film) · /shop · /me (dashboard) · /dashboard · /admin · /admin/labels · globals.css
│   ├── components/         LandingVideo.tsx (landing film + headlines + sound) · Reveal.tsx (fade-in on scroll)
│   │                       ShoppingActivity.tsx (recording + Interested / Added to cart / Bought) · ScreenAssistant.tsx
│   │                       TrainingConsent.tsx (opt-in: share shopping moments for training)
│   │                       Split.tsx (split backgrounds + crossing headlines) · ChatPanel.tsx (Ask ShopWise)
│   │                       PersonalCatalogue.tsx (catalogue + product intelligence) · BudgetDashboard.tsx
│   │                       ThemeSwitcher.tsx (light / dark / system) · AppTheme.tsx · Header.tsx
│   │                       OldExperience.tsx · NewExperience.tsx
│   └── lib/                api.ts (API client) · desktop.ts (bridge to the desktop app) · motion.ts (reduced motion, easing)
├── frontend/public/media/  landing.mp4 (desktop) · landing-sm.mp4 (phones), both with sound · hero-app-poster.jpg · hero-app-final.jpg
├── desktop/                ShopWise AI desktop app (Electron): website window + screen assistant panel
│   ├── src/                main.cjs · web-preload.cjs (website bridge) · preload.cjs · detect.cjs · ocr.cjs · mlsample.cjs · ui/
│   │                       semantics.cjs (what each line on screen is) · layout.cjs (OCR line repair) · flow.cjs (across screens)
│   └── scripts/            eval-extraction.cjs (offline: existing detector vs ML boxes) · eval-semantics.cjs (role suite)
├── supabase/               accounts + privacy, screen activity and training-sample migrations (RLS) and tests; see supabase/README.md
├── datasets/               ML data: manifests, licences, reports (raw videos/frames/parquet git-ignored; Klarna symlinked)
├── docker/                 PostgreSQL for ShopWise (:5434)
└── docs/                   ARCHITECTURE.md · API.md · BUDGET_INTELLIGENCE.md · DATASET_ANNOTATION.md · DEMO.md · FLAGSMITH.md · ML.md
```

## Set-up

Requirements: Docker Desktop, Python 3.11+, Node 20+. Flagsmith runs from `../flagsmith` (self-hosted, experimentation enabled).

Start **Docker Desktop** first. Both databases and Flagsmith run in Docker containers.

```bash
cd shopwise
make install              # Python venv + npm packages
make db-up                # ShopWise Postgres on :5434
cp backend/.env.example backend/.env.local   # then fill in Flagsmith + ADMIN_TOKEN (+ optional GEMINI_API_KEY)
make migrate              # alembic upgrade head
make seed                 # catalogue (52 products) + 2 labelled demo accounts
make flagsmith-up         # if Flagsmith is not already running on :8000
make bootstrap            # creates flag, variation, 5 metrics and the experiment; writes keys to .env.local
cp frontend/.env.example frontend/.env.local
```

Run (one terminal each):

```bash
make backend              # API on http://localhost:8300 (OpenAPI docs at /docs)
make frontend             # app on http://localhost:3000
```

Pages: `/` landing film · `/shop` shop (recommendations, live interest engine, your purchase-driven catalogue, store search) · `/me` dashboard
(Shopping activity + Old/New chapters) · `/admin` analytics (enter `ADMIN_TOKEN`). The logo goes back to `/`.

`/me` opens with **Shopping activity**: a *Start recording* button (the native assistant in the desktop app, the web
screen assistant in a browser), *Recording · Pause · Stop* while it runs, and everything recorded so far under
**Interested**, **Added to cart** and **Bought** (name, price, site, time), each with Undo. It refreshes as new items are saved.

### Screen activity (screen recording → dashboard)

The screen assistant (desktop app or browser) classifies what it reads into **viewed, added to cart, removed from cart,
wishlisted, checkout started, purchase, subscription or payment**, and the website shows it at **`/dashboard`**
(overview, activity, cart, purchases, recurring, expenses, budget; linked from My ShopWise → Shopping activity). Pages
refresh every 10 seconds, so a desktop detection appears without reloading.

The **desktop assistant saves only add-to-cart and placed orders**. It still recognises product pages, checkout, payment,
wishlist and removal screens (so a checkout is never mistaken for an order) but doesn't save them; product pages are
remembered so the cart or order screen that follows can name the item. Before choosing a product it works out what each
line on screen is (`desktop/src/semantics.cjs`): the bought item, a recommendation, the delivery rider, a status line, a
menu. On a **cart page or cart drawer** every item row is read on its own (title, price, quantity, out of stock), apart
from warranties, fees and totals, and each orderable item is saved as its own add-to-cart.

Rules (enforced in `backend/app/engines/screen_activity.py`):
- A product page, cart or checkout is **never** a purchase, and a displayed price is not proof of payment.
- A purchase/payment saved automatically is **confirmed** only when an order or transaction reference was read with
  high confidence (≥ 0.85); otherwise it is **pending** and shown as a *Did you purchase this item?* card
  (Confirm purchase · Added to cart · Not purchased · Ignore). Pending, cancelled and refunded payments never count.
- Card, CVV, OTP, UPI PIN, net-banking and password screens are **skipped**: nothing on them is read or saved.
- The same screen captured again (same product, action and site; or the same order reference) is one event.
- Recurring payments are found in **confirmed** payments only (`engines/recurring_expenses.py`): 1 payment is never
  recurring, 2 one billing interval apart are *possible*, 3+ at a steady interval are *likely*; each comes with its
  evidence, and the next date is last payment + interval (never invented; flagged if the payment seems to have stopped).
- Expenses (`engines/expenses.py`) count confirmed payments only, per currency (currencies are never added together);
  recurring commitments, upcoming payments, carts and wishlists are shown separately as forecasts.

Data lives in `screen_detections` (activity log, with confirmation status and confidences), `screen_transactions`
(money that moved) and `recurring_expenses`; the shop's own cart, wishlist and purchase tables are untouched.
API: `docs/API.md` → *Screen activity*. "ML-assisted" here means deterministic, documented scoring: there is no labelled
data yet to train a model on.

### Desktop app

Needs the frontend (:3000) and backend (:8300) running.

```bash
cd desktop
npm start                 # run from source
npm run dist:mac          # build + sign the Mac app → desktop/dist/mac-arm64/ShopWise Assistant.app (and a .dmg)
npm run dist:win          # Windows installer + portable .exe (built on macOS, not yet run on Windows)
```

What happens when it opens: a welcome screen ("Your shopping intelligence starts here."), then the ShopWise website.
Recording starts only from the site. The first time, a consent window explains what is read and, on macOS, asks for
**Screen Recording** (System Settings → Privacy & Security → Screen Recording → ShopWise Assistant, then restart the app).

The sidebar shows up in your own screenshots and screen shares; the assistant blanks only the sidebar's rectangle in
what it reads, so the page around it is still read. For diagnosis, `SHOPWISE_DUMP_DIR=/some/folder npm start` saves the
OCR text of every screen that produced a record (off unless set).

**A copy of the app (for example on the Desktop or in Applications) does not update itself.** After changing anything in
`desktop/`, run `npm run dist:mac` again and replace the copy with `desktop/dist/mac-arm64/ShopWise Assistant.app`.
`dist:mac` signs with the local certificate in `desktop/.signing/`, so the Screen Recording permission survives rebuilds.

### Starting again later

After a restart or reboot, bring the services up in this order:

```bash
open -a Docker            # 1. Docker Desktop (wait until it is running)
make db-up                # 2. ShopWise Postgres on :5434
make flagsmith-up         # 3. Flagsmith on :8000 (check: curl http://localhost:8000/health/ → 200)
make migrate              # 4. only needed after pulling new migrations; safe to re-run
make backend              # 5. API on :8300
make frontend             # 6. app on :3000
```

The desktop app (`desktop/`, `npm start`) shows the website from :3000 and its assistant talks to the API on :8300, so start
the frontend and backend before opening it. If the website isn't running, the app shows a "Try again" screen.

To stop Flagsmith: `cd ../flagsmith && docker compose down`. To stop the ShopWise database:
`docker compose -f docker/docker-compose.yml -p shopwise down` (data is kept in the `shopwise-db` volume).

### Updating the landing video

Source: `../kling_20261128_VIDEO_SHOPWISE_A_1601_0.mp4` (5 s, 1280×720, with its soundtrack). The crop trims the outer
edges so the generator's watermark in the bottom-right corner doesn't show. Use **new file names** when replacing the
video (and update `LandingVideo.tsx`), so browsers and the desktop app don't keep a cached copy of the old one.

```bash
SRC=../kling_20261128_VIDEO_SHOPWISE_A_1601_0.mp4
CROP="crop=iw*0.84:ih*0.84:iw*0.08:ih*0.04"
cd frontend/public/media
ffmpeg -i ../../../$SRC -vf "$CROP,scale=1280:-2:flags=lanczos" -c:v libx264 -preset slow -crf 21 -pix_fmt yuv420p -c:a aac -b:a 128k -movflags +faststart landing.mp4
ffmpeg -i ../../../$SRC -vf "$CROP,scale=960:-2:flags=lanczos"  -c:v libx264 -preset slow -crf 24 -pix_fmt yuv420p -c:a aac -b:a 96k  -movflags +faststart landing-sm.mp4
ffmpeg -ss 0.1 -i ../../../$SRC -frames:v 1 -vf "$CROP,scale=1280:-2" -q:v 3 hero-app-poster.jpg      # shown while loading
ffmpeg -sseof -0.1 -i ../../../$SRC -frames:v 1 -vf "$CROP,scale=1280:-2" -q:v 3 hero-app-final.jpg   # reduce-motion still
```

The headlines are the `LINES` list at the top of `LandingVideo.tsx`; all four are shown within one play of the clip.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Red banner "The ShopWise API is not reachable" | Backend not running on :8300 | `make backend` |
| Desktop app: `Error invoking remote method 'detections:list': TypeError: fetch failed` | Same: the desktop app can't reach the API on :8300 | Start Docker Desktop, `make db-up`, `make backend`, then reopen the panel |
| Backend logs a connection error mentioning port 5434 | Docker Desktop closed, so Postgres on :5434 is down | `open -a Docker`, then `make db-up` |
| `failed to connect to the docker API ... docker.sock` | Docker Desktop not running | `open -a Docker` |
| Shop shows "Flagsmith not configured" next to the experiment variation | Flagsmith not running on :8000, or keys missing from `backend/.env.local` | `make flagsmith-up`; if keys are missing, `make bootstrap` |
| Landing film plays without sound in the browser | Browsers block autoplaying sound | Click **🔊 Sound on** (the desktop app plays sound straight away) |
| Style changes (colours, fonts) don't show up | The dev server sometimes stops rebuilding `globals.css` (seen four times; likely the custom `@tailwindcss/turbopack` loader in `next.config.ts`) | Stop and rerun `make frontend`, then hard-reload the tab (Cmd+Shift+R) |
| Opening the desktop app goes straight to "read my screen" set-up instead of the website | It is an old build from before the website window | Rebuild (`cd desktop && npm run dist:mac`) and replace the copy you open |
| Desktop app shows "Can't reach the ShopWise website" | Frontend not running on :3000 | `make frontend`, then **Try again** |
| Desktop assistant says screen permission is needed | macOS Screen Recording is off for the app | System Settings → Privacy & Security → Screen Recording → switch on ShopWise Assistant (shown as Electron from source), restart the app |

Optional: `make traffic USERS=400` generates **simulated, labelled** shoppers for the experiment.
`make fresh-experiment` completes the current experiment and starts a clean one (use before a demo).

## Tests

```bash
make test                  # 181 backend tests (engines + API on a Postgres test DB) + 8 frontend screen-text tests + TypeScript + ESLint
make test-live             # 2 tests against the running Flagsmith instance (adds test identities to the experiment)
cd desktop && npm test     # 68 desktop tests: detection rules, semantic roles, cart pages, OCR repair, sensitive-screen guard, purchase flow, training samples
cd desktop && node scripts/eval-semantics.cjs   # cross-app semantic role suite (precision, recall, false purchases)
supabase/tests/run.sh      # 50 SQL checks: Supabase migrations, RLS between customers, history triggers, training samples
make ml-test               # 28 ML pipeline tests (metrics, dataset tools, drafting rules, registry); also run by make test
cd backend && .venv/bin/python -m scripts.eval_budget_forecast   # forecast backtest → datasets/reports/budget_forecast_backtest.json
```

## Accuracy and honesty rules (enforced in code)

- A product bought once is never recurring; two purchases are at most *uncertain* (`engines/recurring.py`).
- Only checkouts create purchases; carts, wishlists and browsing never do. Checkout needs `confirm: true`. Nothing is bought automatically.
- Every number (intervals, quantities, prices, totals, % changes, savings) is computed by the backend. Gemini only rephrases
  computed facts; any sentence containing a number not present in its fact is discarded and replaced by the template (`engines/insights.py`).
- Prices: last price the customer paid, else catalogue price; anything else is marked *estimate*.
- The personal catalogue is built only from confirmed purchases (ShopWise checkouts, purchases confirmed in the screen
  assistant, verified order references); refunded or cancelled ones drop out. Screen events are linked to a product
  only on a near-certain match, so similar products are never merged (`engines/catalogue.py`, `services.product_intelligence`).
- Budget: actual spending is confirmed transactions only, each payment counted once (a screen purchase that is both a
  purchase line and a ledger row counts once), refunds and cancellations excluded, currencies never combined. Planned
  and predicted figures are never added to it; scenarios and accepted estimates never change records
  (`engines/budget_intelligence.py`).
- A screen item is a purchase only when it is the order's own item on the confirmation screen; recommendations, the
  delivery rider and products from an earlier screen never become a purchase, and the server auto-confirms only an order
  item read on that screen (`desktop/src/semantics.cjs`, `engines/screen_activity.decide`).
- Predictions are stored separately from purchases (`budget_predictions`, `predicted_shopping_items` vs `purchase_history`).
- Experiment 2 never changes screen recording, detection or purchase rules; the variant only decides what is shown.
  The variant is decided on the server from the customer id (a request can't choose it); budget tips appear only when
  their condition holds on the customer's confirmed spending.
- Experiment results are read from Flagsmith. A winner is shown only when Flagsmith's inference gives ≥95% chance to win and a
  95% interval above zero on the primary metric.
- Simulated shoppers are flagged `is_simulated` and labelled in the admin dashboard. Demo accounts are labelled "(demo)".
- Chat (`POST /chat`, `engines/chat.py`) is read-only and answers only from the customer's data; it says so when there
  is nothing to report (no forecast yet, one purchase is not a pattern) instead of guessing. Gemini may only reword
  the computed answer, and any rewrite containing a number that isn't in it is discarded.
- Recording starts only when the customer presses *Start recording* (or the assistant button). Nothing runs at launch.
- Screen assistant (browser): the browser's own screen-share prompt grants access, and ShopWise's own tab is excluded from the picker.
  Text recognition (Tesseract.js) runs on the device from `/tesseract`, and screenshots are never uploaded. Only the name, price, site and matched
  keywords the customer confirms in the popup are sent (`POST /screen-detections`). It is off when personalisation is off, cleared by
  *Clear activity*, and the same product isn't asked about again for 10 minutes. Text recognition can't read "₹", so a price recovered from a
  misread is labelled "Read approximately. Please check."
- Desktop app: the website window can only switch the assistant on or off and read its status line; it never receives screen
  text or images. Each call is checked to come from the ShopWise site, and other sites open in the normal browser.
- Customers can switch personalisation off (no behaviour tracked, not enrolled in the experiment) and delete their activity history.
- Training samples (`app/engines/ml_samples.py`, enforced by the server whatever the client sends): only with the
  customer's opt-in; only for saved shopping actions, never views; never for sensitive screens; emails, phone numbers and
  7+ digit runs are redacted; screenshots only at the "text and screenshot" level, as a JPEG of at most 1600 px and
  400 KB. A sample is *unverified* until the customer confirms or corrects the detection; unverified predictions are
  never used as labels. Lowering consent deletes the screenshots; turning it off deletes every sample; deleting a
  detection deletes its sample. In Supabase, customers can read only their own samples and cannot write labels or consent.
- Labels for the recordings dataset are written only by a person in **Admin → Label recordings** (validated: known
  activity, frame in range, non-negative price, whole-number quantity); nothing there is ever written by a model.
- Models trained on Klarna (CC BY-NC-SA) or Synerise (CC BY-NC) data are registered as non-commercial and the registry
  refuses to promote them to production. No model is promoted automatically; the existing rules detector stays the
  fallback, with rollback.

## Known limitations

- The screen assistant needs a desktop browser with screen sharing (Chrome, Edge or Firefox). On macOS the browser also needs
  Screen Recording permission. Reading text from a screen image is approximate, so the popup always asks the customer to confirm.
- The chat understands questions with keyword rules (no AI needed); unusual phrasing falls back to a product search and
  then to suggestions. It answers one message at a time and doesn't remember earlier turns.
- Product images are emoji illustrations on neutral grey tiles. The design brief asks for real product photography; that
  needs licensed photos for the 52 catalogue products, which the project doesn't have yet.
- The desktop app shows the website from a locally running frontend (:3000); it does not bundle the website.
- The desktop assistant reads the primary display only (no single-window choice yet). It saves shopping activity
  automatically by default (each with Undo); purchases still wait for confirmation unless an order number is read.
- Screen activity is still classified with keyword rules on OCR text in the app. The activity model, the comparison with
  the existing detector and the Flagsmith A/B test wait for human labels on the recordings (Admin → Label recordings);
  the element detector and the event model are trained and evaluated but not used in the recorder yet (both non-commercial).
  No recording in the dataset shows a completed order, so purchases can't be learned from it. See [docs/ML.md](docs/ML.md).
- Training samples are sent only by the desktop app (the browser recorder doesn't send them).
- The Windows builds were produced on macOS and haven't been run on a Windows PC.
- The landing film is 1.2 MB on desktop and 0.6 MB on phones; on slow connections the opening frame
  (`hero-app-poster.jpg`) shows until it is ready. Its soundtrack is the 5-second one generated with the clip, looping.
- Demo sign-in is a picker for seeded accounts, not real authentication. The catalogue and budget are filtered to the
  signed-in customer on the server, but anyone can pick a demo account.
- Light mode puts white text on `#B69D74` (2.6:1), below the usual readability minimum; deepening the page to
  `#8A7250` would bring it to about 4.5:1.
- Budget forecast accuracy is unknown on real customers: only the seeded demo account has enough history to backtest
  (2 months; the chosen 3-month average was 61% off on average, so confidence shows 32%). Food & Dining, Household and
  Transportation have no catalogue products, so off-catalogue spending lands in "Other" until corrected.
- The personal catalogue gives a card only to purchases that match a catalogue product; other confirmed purchases
  only make their category eligible. The "Popular on ShopWise" row above it is the Flagsmith experiment and still shows
  general products.
- Screen reading on cart pages depends on OCR: a page dimmed by a pop-up, or small coloured prices, can leave a field
  empty (shown as "please check"), never guessed.
- Without `GEMINI_API_KEY`, insights are deterministic templates (the UI says so).
- The self-hosted Flagsmith free plan allows one project, so the bootstrap reuses and renames the existing project and
  creates a separate `ShopWise Development` environment.
- Flagsmith's `mean` metric over `order_value` averages across all enrolled customers (non-buyers count as ₹0). The admin
  dashboard labels it "order value per enrolled customer" and shows true average order value from ShopWise's event copy.
