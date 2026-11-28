# ShopWise AI desktop app (macOS and Windows)

The app opens the **ShopWise website** in its own window: a short welcome screen ("Your shopping intelligence starts
here."), then the landing film (playing with its soundtrack), shop and dashboard, the same as in a browser. The **screen assistant** is an extra feature
inside it. Start it from the website (**My ShopWise → Shopping activity → Start recording**, or the *Start shopping
assistant* button); everything it records is listed in that same section under **Interested**, **Added to cart** and
**Bought**, with Undo. It saves to the same session and customer as the website on screen.

```
App launch → welcome screen → ShopWise website (localhost:3000)
                                   │  Start recording
                                   ▼
                 consent + Screen Recording permission (first time only)
                                   ▼
                 assistant panel docked on the right ── saves ──► ShopWise API ──► Shopping activity on /me
```

## The assistant

A small panel docked on the **right edge of the screen**, above every app. Every 3 seconds it reads the text on the
main screen **on this computer** and follows what you do: a product page is remembered, and when an **Added to cart** or
**Order placed** screen follows, it files the product in ShopWise under **Added to cart** or **Bought** by itself, with
**Undo** and **Edit details** in the panel. The product page seen just before fills in a name or price the cart/order
screen doesn't show. Switch off "Save cart and order screens automatically" in the panel to confirm each one instead.

```json
{
  "schema": "shopwise.screen-detection/v1",
  "action": "added_to_cart",
  "status": "auto_classified",
  "product": { "name": "Strike TKL Mechanical Keyboard", "price": "5499", "currency": "INR", "price_is_estimate": false },
  "site": "shop.example",
  "evidence": ["added to cart", "proceed to checkout", "go to cart"],
  "confidence": 0.98,
  "detected_at": "2026-11-25T23:00:37.131Z"
}
```

| On screen | `action` | What the panel does |
|---|---|---|
| Card number, CVV, OTP, UPI PIN, net banking, password | `sensitive` | **Nothing is read or saved**; status says so |
| "Subscription renewed / activated", "membership activated" (+ payment) | `subscription` | Saved; recurring-payment detection uses it |
| "Payment successful / transaction successful" without an order | `payment` | Saved like a purchase (needs an ID or your OK) |
| "Removed from cart", "Added to wishlist / saved for later" | `removed_from_cart` / `wishlisted` | Saved |
| "Review your order", "Select a payment method", "Delivery address" | `checkout_started` | Saved, **never** a purchase |
| "Order placed", "Thank you for your order", "Payment successful"… | `bought` | Pre-selects **Bought** |
| "Added to cart", "Added to bag", "Proceed to checkout"… | `added_to_cart` | Pre-selects **Added to cart** |
| A product page with "Buy now" / "Add to cart" buttons | `needs_choice` | Asks: **Added to cart** or **Bought**? (seeing a button isn't proof you clicked it) |

Automatic saves are sent with `confirmation: "auto"`: a purchase, subscription or payment is then **confirmed only when
an order/transaction reference was read with high confidence**; otherwise the panel shows *Did you purchase this
item?* (Confirm purchase · Added to cart · Not purchased · Ignore) and nothing counts as spending until you answer.
Product pages are recorded as **viewed**. The panel also shows this month's confirmed spending, recurring payments to
review (Confirm recurring · Not recurring · Review history) and an Activity timeline; *Dashboard ↗* opens `/dashboard`.

On **Save**, the app sends `POST /screen-detections` with `action`. ShopWise then:
- `added_to_cart`: records an add-to-cart interest event (purchase intent) for the matched catalogue product or category.
- `bought`: for a near-certain catalogue match (score ≥ 0.75), adds a purchase line (`source = 'screen'`), so
  recurring-purchase and budget predictions include it. Weaker matches count as strong interest only.
- Both appear in the panel's **Added to cart / Bought** tabs and in **Shopping activity** on My ShopWise.

## Privacy

- Nothing runs at launch. Recording starts only when you press *Start recording* on the website.
- Consent first: the set-up window explains what happens and needs an explicit tick before anything runs.
- The website window gets a narrow bridge (`src/web-preload.cjs`): it can switch the assistant on, pause, resume or stop it
  and read its status line. It never receives screen text or images, each call is checked to come from the ShopWise site,
  and links to other sites open in your normal browser.
- Screenshots stay in memory on this computer and are never uploaded or saved, unless you opt in (below). OCR is Tesseract
  with the model bundled in the app.
- **Help improve detection (opt-in, off by default)**, set on the website in My ShopWise → Shopping activity. When the
  assistant *saves* an add to cart, removal, wishlist, checkout, purchase, payment or subscription, it sends that moment
  as a training sample (`POST /screen/ml-samples`, `src/mlsample.cjs`): the OCR lines (the server removes emails, phone
  numbers and long numbers) and, only at the "Text and a small screenshot" level, a JPEG of the screen reduced to 960 px
  wide. Never for product views, duplicates or payment / OTP / sign-in screens, and only for the capture that produced
  the save (at most 2 minutes old, held in memory only). The assistant reads your choice from the server every 15 s;
  turning it off on the website deletes everything shared.
- Only the name, price, site, action and matched phrases are sent. With auto-save off, only after you confirm. Every save can be undone
  (`DELETE /screen-detections/{id}` removes the record, its purchase line and its interest event). The same product and action
  is saved once per 6 hours, so an order page left open isn't counted twice.
- The panel is cut out of every capture, so it never reads its own buttons. It is also hidden from screen sharing where the OS supports it.
- Pause or quit at any time from the panel. Personalisation-off and "Clear activity" in ShopWise apply here too.

## Install

Builds are in `dist/` (run `npm run dist:mac` / `npm run dist:win` to rebuild). **A copy you installed or put on the
Desktop doesn't update itself:** after changing anything here, rebuild and replace the copy with
`dist/mac-arm64/ShopWise Assistant.app` (or install the new DMG). `dist:mac` signs with a local self-signed
certificate (`scripts/make-signing-cert.sh` creates it in `.signing/`, which is git-ignored) so macOS keeps the Screen Recording
permission across rebuilds; without it the build is signed ad-hoc and the permission must be granted again after every rebuild.

| Platform | File |
|---|---|
| macOS (Apple silicon) | `ShopWise Assistant-1.0.0-arm64.dmg` |
| Windows installer (x64 + ARM) | `ShopWise Assistant Setup 1.0.0.exe` |
| Windows portable (x64, no install) | `ShopWise Assistant 1.0.0.exe` |

The builds are **not code-signed**:
- **macOS:** open the DMG and drag the app to Applications. The first launch is blocked, so go to System Settings → Privacy & Security →
  **Open Anyway**. Then grant **Screen Recording** when asked (System Settings → Privacy & Security → Screen Recording →
  ShopWise Assistant), and click **"I've allowed it: restart app"**.
- **Windows:** SmartScreen shows "Windows protected your PC". Click **More info → Run anyway**. Windows has no separate
  screen-recording switch, so the consent tick in onboarding is the permission.

The ShopWise website and backend must be running: website `http://localhost:3000` (`make frontend`), API
`http://localhost:8300` (`make backend`). If the website isn't reachable, the app shows a "Try again" screen. Override the
addresses with `SHOPWISE_WEB` and `SHOPWISE_API`; on another computer, point them at a website and backend it can reach.

## Develop

```bash
npm install
npm start                    # run from source (macOS lists it as "Electron" in Screen Recording)
npm test                     # 25 tests: detection rules, sensitive-screen guard, purchase flow, real OCR on test/fixtures
npx electron . --snapshot=/tmp/shots          # render onboarding + panel to PNG (no permission needed)
npx electron . --selftest-ocr=test/fixtures/added-to-cart.png   # print the JSON record for an image
```

Files:
- `src/main.cjs`: website window, welcome screen, assistant windows, capture loop, IPC, API calls
- `src/web-preload.cjs`: the narrow bridge for the website window (`window.shopwiseDesktop`)
- `src/preload.cjs`: bridge for the assistant's own windows (`window.shopwise`)
- `src/detect.cjs` (rules → JSON), `src/flow.cjs` (product page → cart → order), `src/ocr.cjs` (Tesseract with a dark-button pass)
- `src/ui/`: `splash.html` (welcome / can't-reach screen), `onboarding.html` (consent + permission), `panel.html` (side panel),
  `styles.css` (same monochrome theme as the website's app pages), `fonts/` (Inter, Inter Tight, Instrument Serif; SIL OFL 1.1)

## Limitations

- Reads the **primary display** only.
- OCR is approximate. Fancy fonts and tiny text can be misread, so the panel always shows what it read for you to fix.
  "₹" can't be read by the model; a recovered price is flagged as an estimate.
- Builds are unsigned (see Install). The Windows build was produced on macOS and hasn't been run on a Windows PC yet.
  The Windows files in `dist/` predate the website window; run `npm run dist:win` to rebuild them.
- The app shows the website from a locally running frontend; it doesn't bundle the website.
- Cart and order screens are saved automatically by default (each with Undo). Switch it off in the panel to confirm every save.
