// ShopWise desktop app. The main window is the ShopWise website itself (landing story, shop,
// dashboard). The screen assistant is an extra feature started from the site: it opens the
// consent/permission window if needed, then a side panel docked on the right.
//
// Assistant flow: onboarding (consent + OS screen-recording permission) -> slim panel docked on the right edge ->
// every few seconds the main process captures the primary screen (minus the panel itself), reads it with
// on-device OCR, and runs detect(). When "buy" / "add to cart" text appears the panel activates and shows
// the JSON record; the customer confirms Added to cart or Bought and it is sent to the ShopWise API.
// Screenshots never leave the computer unless the customer opts in to "Help improve detection" (My ShopWise), and then
// only for saved shopping actions (mlsample.cjs). Nothing is sent without the customer's confirmation or that opt-in.

const { app, BrowserWindow, desktopCapturer, ipcMain, nativeImage, Notification, screen, shell, systemPreferences } = require("electron");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { detect, toApiBody } = require("./detect.cjs");
const { shouldSample, sampleBody } = require("./mlsample.cjs");
const { fillFromViewed, isRecorded, cartItemRecords } = require("./flow.cjs");
const ocr = require("./ocr.cjs");

const IS_MAC = process.platform === "darwin";
const IS_WIN = process.platform === "win32";
const SCAN_MS = 3000;
const SNOOZE_MS = 10 * 60 * 1000;
const SAVED_SNOOZE_MS = 6 * 60 * 60 * 1000; // an order page can stay open for hours: save it once
// Customers' home currency: used only to read an ambiguous "¥" (Tesseract's usual reading of "₹") and unmarked prices.
const HOME_CURRENCY = "INR";
const DUMP_DIR = process.env.SHOPWISE_DUMP_DIR || null;
const VIEW_MEMORY_MS = 30 * 60 * 1000; // a cart / order page that doesn't name the product uses the one viewed just before
const PANEL_W = 380;
const COLLAPSED_W = 84;
const SELFTEST_PNG = (process.argv.find((a) => a.startsWith("--selftest-ocr=")) ?? "").split("=")[1] || null;
const SNAPSHOT_DIR = (process.argv.find((a) => a.startsWith("--snapshot=")) ?? "").split("=")[1] || null;

if (IS_WIN) app.setAppUserModelId("com.shopwise.assistant");
const DIAGNOSE = process.argv.includes("--diagnose");
// The OCR self-test and diagnose are one-shot CLI runs, so they must work while the panel app is open.
if (!SELFTEST_PNG && !DIAGNOSE && !app.requestSingleInstanceLock()) app.quit();

// ------------------------------------------------------------------ settings
const settingsPath = () => path.join(app.getPath("userData"), "settings.json");
let settings = {};
function loadSettings() {
  try { settings = JSON.parse(fs.readFileSync(settingsPath(), "utf8")); } catch { settings = {}; }
  settings.apiBase ||= process.env.SHOPWISE_API || "http://localhost:8300";
  settings.webBase ||= process.env.SHOPWISE_WEB || "http://localhost:3000";
  settings.sessionId ||= crypto.randomBytes(16).toString("hex");
  settings.customerId ??= null;
  settings.onboarded ??= false;
  settings.autoSave ??= true; // save cart / order confirmations without asking; every save can be undone
  saveSettings();
}
function saveSettings() {
  fs.mkdirSync(path.dirname(settingsPath()), { recursive: true });
  fs.writeFileSync(settingsPath(), JSON.stringify(settings, null, 2));
}

// ------------------------------------------------------------------ state
const state = {
  running: false,
  status: "Not started",
  lastCheck: null,
  detection: null, // JSON record awaiting confirmation
  lastResult: null,
  expanded: false,
  apiOk: null,
  customerName: null,
  pending: null,    // a purchase/payment waiting for the customer's confirmation
  overview: null,   // GET /screen/overview (month spending, pending, recurring to review, recent activity)
};
let mainWin = null;
let onboarding = null;
let panel = null;
let ticker = null;
let overviewTicker = null;
let busy = false;
let lastSig = null;
let lastViewed = null; // { product, site, at }: the product page on screen most recently
let lastCapture = null; // { lines, image, at }: the screen behind the current detection (memory only, for opt-in samples)
let mlConsent = "off"; // the customer's choice in My ShopWise (off | text | text_and_screenshot)
const snoozed = new Map();

function permission() {
  // macOS has a system permission (System Settings > Privacy & Security > Screen Recording).
  // Windows and Linux have none, so the in-app consent in onboarding is the gate.
  return IS_MAC ? systemPreferences.getMediaAccessStatus("screen") : "granted";
}

function publicState() {
  return {
    ...state,
    platform: process.platform,
    permission: permission(),
    onboarded: settings.onboarded,
    customerId: settings.customerId,
    apiBase: settings.apiBase,
    autoSave: settings.autoSave,
  };
}
function broadcast() {
  for (const w of [onboarding, panel]) if (w && !w.isDestroyed()) w.webContents.send("state", publicState());
  // The website only needs to know whether the assistant is on, never what was read.
  if (mainWin && !mainWin.isDestroyed()) mainWin.webContents.send("assistant-state", webState());
}
function webState() {
  return { running: state.running, panelOpen: !!panel, status: state.status, onboarded: settings.onboarded, permission: permission(), platform: process.platform };
}
function setStatus(s) {
  // Local troubleshooting log (status lines only, never screen text): ~/Library/Application Support/ShopWise Assistant/assistant.log
  if (s !== state.status) {
    try { fs.appendFileSync(path.join(app.getPath("userData"), "assistant.log"), `${new Date().toISOString()} [${permission()}] ${s}\n`); } catch {}
  }
  state.status = s;
  broadcast();
}

// ------------------------------------------------------------------ API
async function apiFetch(p, opts = {}) {
  const headers = { "Content-Type": "application/json", "X-Session-Id": settings.sessionId };
  if (settings.customerId) headers["X-Customer-Id"] = settings.customerId;
  const res = await fetch(settings.apiBase + p, { ...opts, headers: { ...headers, ...(opts.headers ?? {}) } });
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new Error(body?.detail ? String(body.detail) : `HTTP ${res.status}`);
  return body;
}
async function refreshCustomer() {
  try {
    const me = await apiFetch("/me");
    state.apiOk = true;
    state.customerName = me.kind === "registered" ? me.display_name : "Guest";
  } catch (e) {
    state.apiOk = false;
    if (/Unknown customer/.test(e.message)) { settings.customerId = null; saveSettings(); }
  }
  broadcast();
}

// ------------------------------------------------------------------ windows
function panelBounds(expanded) {
  const wa = screen.getPrimaryDisplay().workArea;
  const width = expanded ? PANEL_W : COLLAPSED_W;
  const height = expanded ? Math.min(wa.height - 32, 780) : 230;
  return { x: wa.x + wa.width - width - 12, y: wa.y + Math.round((wa.height - height) / 2), width, height };
}

const webPreferences = { preload: path.join(__dirname, "preload.cjs"), contextIsolation: true, nodeIntegration: false, sandbox: true };

// ------------------------------------------------------------------ main window: the ShopWise website
const webOrigin = () => new URL(settings.webBase).origin;
const sameOrigin = (url) => { try { return new URL(url).origin === webOrigin(); } catch { return false; } };

async function webReachable() {
  try { await fetch(settings.webBase, { method: "HEAD", signal: AbortSignal.timeout(4000) }); return true; } catch { return false; }
}

async function loadWebsite(pathname = "/") {
  if (!mainWin) return;
  const started = Date.now();
  mainWin.loadFile(path.join(__dirname, "ui", "splash.html"));
  const ok = await webReachable();
  await new Promise((r) => setTimeout(r, Math.max(0, 1700 - (Date.now() - started)))); // let the welcome play once
  if (!mainWin) return;
  if (ok) mainWin.loadURL(new URL(pathname, settings.webBase).toString());
  else mainWin.loadFile(path.join(__dirname, "ui", "splash.html"), { query: { offline: settings.webBase } });
}

function createMain() {
  mainWin = new BrowserWindow({
    width: 1320, height: 860, minWidth: 380, minHeight: 560, title: "ShopWise AI", backgroundColor: "#0b0c10", show: false,
    // The landing film plays with its soundtrack straight away in the app (browsers need a click first).
    webPreferences: { preload: path.join(__dirname, "web-preload.cjs"), contextIsolation: true, nodeIntegration: false, sandbox: true,
                      autoplayPolicy: "no-user-gesture-required" },
  });
  const wc = mainWin.webContents;
  // Only the ShopWise site (and the local splash) may load here; everything else opens in the browser.
  wc.on("will-navigate", (e, url) => {
    if (sameOrigin(url) || url.startsWith("file://")) return;
    e.preventDefault();
    if (/^https?:/.test(url)) shell.openExternal(url);
  });
  wc.setWindowOpenHandler(({ url }) => {
    if (/^https?:/.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  wc.on("did-finish-load", () => broadcast());
  mainWin.once("ready-to-show", () => mainWin.show());
  mainWin.on("closed", () => { mainWin = null; app.quit(); });
  loadWebsite("/");
}

// Starting from the website: reuse its session and customer so saves land on the account on screen.
const SESSION_RE = /^[A-Za-z0-9_-]{8,64}$/;
async function startFromWeb(identity) {
  if (identity && typeof identity === "object") {
    if (typeof identity.sessionId === "string" && SESSION_RE.test(identity.sessionId)) settings.sessionId = identity.sessionId;
    if (identity.customerId === null || (typeof identity.customerId === "string" && SESSION_RE.test(identity.customerId))) settings.customerId = identity.customerId;
    saveSettings();
    await refreshCustomer();
  }
  if (!settings.onboarded || permission() !== "granted") {
    if (onboarding) onboarding.focus(); else createOnboarding();
    return "onboarding";
  }
  if (!panel) createPanel();
  await startWatching().catch((e) => setStatus(e.message));
  return "watching";
}

function createOnboarding() {
  onboarding = new BrowserWindow({
    width: 620, height: 720, resizable: false, title: "ShopWise Assistant: set up", backgroundColor: "#f7f5f0",
    show: false, webPreferences,
  });
  onboarding.setContentProtection(true);
  onboarding.loadFile(path.join(__dirname, "ui", "onboarding.html"));
  onboarding.once("ready-to-show", () => onboarding.show());
  onboarding.on("closed", () => { onboarding = null; broadcast(); });
}

function createPanel() {
  panel = new BrowserWindow({
    ...panelBounds(false), frame: false, transparent: true, resizable: false, movable: true, alwaysOnTop: true,
    skipTaskbar: true, fullscreenable: false, minimizable: false, maximizable: false, show: false, hasShadow: true,
    title: "ShopWise Assistant", webPreferences,
  });
  panel.setAlwaysOnTop(true, "floating");
  panel.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  // Not content-protected: the customer's own screenshots and screen shares show the panel. The scan blanks the
  // panel's rectangle in its capture instead (scan()).
  panel.loadFile(path.join(__dirname, "ui", "panel.html"));
  panel.once("ready-to-show", () => panel.showInactive());
  panel.on("closed", () => { panel = null; stopWatching(); });
}

function setExpanded(expanded) {
  state.expanded = expanded;
  if (panel) panel.setBounds(panelBounds(expanded), IS_MAC);
  broadcast();
}

function activate(record) {
  state.detection = record;
  setExpanded(true);
  if (panel) { panel.show(); panel.moveTop(); panel.focus(); }
  const title = record.action === "bought" ? "Purchase spotted" : record.action === "added_to_cart" ? "Added to cart spotted" : "Looks like you’re shopping";
  if (Notification.isSupported()) {
    new Notification({ title: `ShopWise: ${title}`, body: record.product.name ?? "Confirm the product in the ShopWise panel.", silent: true }).show();
  }
  setStatus(title);
}

// ------------------------------------------------------------------ capture loop
function snoozeKey(r) {
  return `${r.action}|${(r.product.name ?? r.evidence.join("|")).toLowerCase()}`;
}

function withViewedProduct(record) {
  return fillFromViewed(record, lastViewed, { now: Date.now(), memoryMs: VIEW_MEMORY_MS });
}

function remember(record) {
  // Only a product role is remembered (detect() never names a product from a rider, status or recommendation line).
  if (record.product.name) {
    lastViewed = { product: { ...record.product }, site: record.site, at: Date.now(),
                   role: record.product_role ?? null, role_confidence: record.product_role_confidence ?? null };
  }
}

const SAVED_AS = {
  viewed: "Viewed", added_to_cart: "Added to cart", removed_from_cart: "Removed from cart", wishlisted: "Wishlist",
  checkout_started: "Checkout started", bought: "Bought", subscription: "Subscription", payment: "Payment",
};

async function handle(found) {
  if (found.action === "sensitive") {
    // Card, OTP, password or banking screen: nothing from it is kept, not even as context for the next screen.
    lastViewed = null;
    lastCapture = null;
    setStatus("Payment or sign-in screen: not read, nothing saved");
    return;
  }
  if (found.action === "needs_choice") {
    // A product page is not a purchase and is not saved: only remembered, to name the item on the cart/order screen.
    remember(found);
    setStatus(found.product.name ? `Seen: ${found.product.name}` : "Watching: product page on screen");
    return;
  }
  if (!isRecorded(found.action)) {
    // Checkout, payment, wishlist, removal, subscription: recognised but not recorded.
    setStatus("Watching for add to cart / placed order…");
    return;
  }
  // A cart showing several items: each orderable item is recorded on its own (name, price, quantity from its row).
  const perItem = cartItemRecords(found);
  if (perItem.length > 1 && settings.autoSave) return saveCartItems(perItem);
  const record = withViewedProduct(found);
  if ((snoozed.get(snoozeKey(record)) ?? 0) > Date.now()) { setStatus("Watching: already saved this"); return; }
  if (!settings.autoSave || !record.product.name) return maybeAsk(record);
  await autoSave(record);
}

async function saveCartItems(records) {
  const fresh = records.filter((r) => (snoozed.get(snoozeKey(r)) ?? 0) <= Date.now());
  if (!fresh.length) { setStatus("Watching: cart items already saved"); return; }
  for (const r of fresh) await autoSave(r, { quiet: r !== fresh.at(-1) });
  if (fresh.length > 1) setStatus(`Saved ${fresh.length} cart items: ${fresh.map((r) => r.product.name).join("; ").slice(0, 160)}`);
}

function maybeAsk(record) {
  if ((snoozed.get(snoozeKey(record)) ?? 0) > Date.now()) setStatus("Watching: already asked about this product");
  else activate(record);
}

async function autoSave(record, { quiet = false } = {}) {
  const key = snoozeKey(record);
  try {
    // "auto": the server confirms a purchase only with an order reference read with high confidence;
    // otherwise it is kept as pending and the customer is asked.
    const body = toApiBody(record, { confirmation: "auto" });
    const result = await apiFetch("/screen-detections", { method: "POST", body: JSON.stringify(body) });
    sendSample(record.action, result);
    snoozed.set(key, Date.now() + (record.action === "viewed" ? VIEW_MEMORY_MS : SAVED_SNOOZE_MS));
    remember(record);
    refreshOverview();
    if (result.requires_confirmation && !result.duplicate) {
      state.pending = result;
      setExpanded(true);
      if (panel) panel.showInactive();
      if (Notification.isSupported()) {
        new Notification({ title: "ShopWise: did you buy this?", silent: true,
          body: `${body.name}${body.price ? ` · ${body.currency ?? ""} ${body.price}` : ""}. Confirm in the panel.` }).show();
      }
      setStatus(`Waiting for your confirmation: ${body.name}`);
      return;
    }
    if (quiet) { setStatus(result.duplicate ? `Already saved: ${body.name}` : `Saved to ${SAVED_AS[record.action] ?? "ShopWise"}: ${body.name}`); return; }
    const where = SAVED_AS[record.action] ?? "ShopWise";
    state.lastResult = { ...result, sent: body, record, auto: true, undone: false, at: new Date().toISOString() };
    if (!result.duplicate) {
      setExpanded(true);
      if (panel) panel.showInactive(); // show it without taking focus from the shop
      if (Notification.isSupported()) {
        const n = new Notification({ title: `ShopWise saved: ${where}`, silent: true,
          body: [body.name, body.price && `${body.currency ?? ""} ${body.price}`.trim()].filter(Boolean).join(" · ") });
        n.on("click", () => { setExpanded(true); panel?.show(); });
        n.show();
      }
    }
    setStatus(result.duplicate ? "Watching: already saved this" : `Saved to ${where}: ${body.name}`);
  } catch (e) {
    // Couldn't save on its own (backend down, opted out...): ask instead so nothing is lost.
    activate(record);
    setStatus(`Couldn't save automatically (${e.message}). Check and press Save.`);
  }
}

async function scan() {
  if (!state.running || busy || state.detection) return;
  if (permission() !== "granted") { setStatus("Screen recording permission is needed"); return; }
  busy = true;
  try {
    const display = screen.getPrimaryDisplay();
    const scale = Math.min(1, 1800 / (display.size.width * display.scaleFactor));
    const size = { width: Math.round(display.size.width * display.scaleFactor * scale), height: Math.round(display.size.height * display.scaleFactor * scale) };
    const sources = await desktopCapturer.getSources({ types: ["screen"], thumbnailSize: size });
    const source = sources.find((s) => s.display_id === String(display.id)) ?? sources[0];
    let image = source?.thumbnail;
    if (!image || image.isEmpty()) { setStatus("Couldn't capture the screen"); return; }

    // The assistant never reads its own text: the panel's rectangle is blanked in the capture. Only that rectangle:
    // cutting off everything right of the panel hid a cart's price column and "Place order" above and below it.
    if (panel?.isVisible()) image = blankRect(image, panel.getBounds(), display);

    const tiny = image.resize({ width: 32, height: 18 }).toBitmap();
    const sig = [];
    for (let i = 0; i < tiny.length; i += 4) sig.push((tiny[i] + tiny[i + 1] + tiny[i + 2]) / 3);
    const changed = !lastSig || sig.reduce((a, s, i) => a + Math.abs(s - lastSig[i]), 0) / sig.length > 2;
    lastSig = sig;
    state.lastCheck = new Date().toISOString();
    if (!changed) { setStatus("Watching: screen unchanged"); return; }

    setStatus("Reading screen…");
    const lines = await ocr.readLines(image.toPNG());
    const record = detect(lines, { homeCurrency: HOME_CURRENCY });
    lastCapture = record && record.action !== "sensitive" ? { lines, image, at: Date.now() } : null;
    // Developer diagnosis only (off unless SHOPWISE_DUMP_DIR is set): what OCR read on each screen that gave a record.
    if (DUMP_DIR && record && record.action !== "sensitive") {
      fs.writeFileSync(path.join(DUMP_DIR, `${Date.now()}-${record.action}.json`), JSON.stringify({ record, lines }));
    }
    if (record) await handle(record);
    else setStatus("Watching: no buy or add-to-cart on screen");
  } catch (e) {
    setStatus(`Scan failed: ${e.message}`);
  } finally {
    busy = false;
  }
}

function langPath() {
  return app.isPackaged ? path.join(process.resourcesPath, "tesseract") : path.join(__dirname, "..", "assets", "tesseract");
}

async function startWatching() {
  if (permission() !== "granted") throw new Error("Grant screen recording permission first");
  setStatus("Loading on-device text recognition…");
  await ocr.init(langPath());
  state.running = true;
  lastSig = null;
  clearInterval(ticker);
  ticker = setInterval(scan, SCAN_MS);
  clearInterval(overviewTicker);
  overviewTicker = setInterval(refreshOverview, 15000); // stays in step with changes made on the website
  refreshOverview();
  setStatus("Watching for buy / add to cart…");
  scan();
}
function stopWatching() {
  state.running = false;
  lastCapture = null;
  clearInterval(ticker);
  clearInterval(overviewTicker);
  ticker = null;
  setStatus("Paused");
}

// ------------------------------------------------------------------ IPC
ipcMain.handle("state:get", () => publicState());
ipcMain.handle("permission:request", async () => {
  // On macOS the first capture attempt registers the app and shows the system prompt.
  try { await desktopCapturer.getSources({ types: ["screen"], thumbnailSize: { width: 1, height: 1 } }); } catch {}
  broadcast();
  return permission();
});
ipcMain.handle("permission:settings", () => {
  if (IS_MAC) return shell.openExternal("x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture");
  if (IS_WIN) return shell.openExternal("ms-settings:privacy");
});
ipcMain.handle("app:relaunch", () => { app.relaunch(); app.exit(0); });
ipcMain.handle("onboarding:finish", async () => {
  settings.onboarded = true;
  saveSettings();
  if (!panel) createPanel();
  onboarding?.close();
  await startWatching().catch((e) => setStatus(e.message));
});
ipcMain.handle("watch:start", () => startWatching().catch((e) => setStatus(e.message)));
ipcMain.handle("watch:stop", () => stopWatching());
ipcMain.handle("panel:expand", (_e, v) => setExpanded(!!v));
ipcMain.handle("detection:dismiss", () => {
  if (state.detection) snoozed.set(snoozeKey(state.detection), Date.now() + SNOOZE_MS);
  state.detection = null;
  setStatus(state.running ? "Watching for buy / add to cart…" : "Paused");
});
ipcMain.handle("detection:confirm", async (_e, record) => {
  const body = toApiBody(record); // throws with a readable message if incomplete
  const result = await apiFetch("/screen-detections", { method: "POST", body: JSON.stringify(body) });
  sendSample(record.action, result);
  snoozed.set(snoozeKey(state.detection ?? record), Date.now() + SNOOZE_MS);
  remember(record);
  state.detection = null;
  state.lastResult = { ...result, sent: body, record, auto: false, undone: false, at: new Date().toISOString() };
  setStatus(state.running ? "Saved. Watching for buy / add to cart…" : "Saved");
  return result;
});
ipcMain.handle("detection:undo", async () => {
  const r = state.lastResult;
  if (!r || r.undone) return;
  if (!r.duplicate) await apiFetch(`/screen-detections/${r.id}`, { method: "DELETE" });
  state.lastResult = { ...r, undone: true };
  setStatus("Undone. Watching for buy / add to cart…"); // stays snoozed: the same page won't be saved again
});
ipcMain.handle("detection:edit", async () => {
  // Wrong name or price: take the save back and open the form with what was read.
  const r = state.lastResult;
  if (!r) return;
  if (!r.undone && !r.duplicate) await apiFetch(`/screen-detections/${r.id}`, { method: "DELETE" });
  state.lastResult = null;
  activate({ ...r.record, status: "confirmed_by_customer" });
});
ipcMain.handle("settings:auto-save", (_e, v) => {
  settings.autoSave = !!v;
  saveSettings();
  broadcast();
});
const LIST_ACTIONS = new Set(["viewed", "added_to_cart", "removed_from_cart", "wishlisted", "checkout_started", "bought", "subscription", "payment"]);
ipcMain.handle("detections:list", (_e, action) => {
  const q = new URLSearchParams({ limit: "30" });
  if (LIST_ACTIONS.has(action)) q.set("action", action);
  return apiFetch(`/screen-detections?${q}`);
});

// Confirmation cards, monthly summary and recurring payments (screen activity).
// Opt-in training sample for a saved shopping action (see mlsample.cjs). Fire-and-forget: never blocks or breaks saving.
function sendSample(action, result) {
  const capture = lastCapture;
  if (!shouldSample({ action, consent: mlConsent, result, capture })) return;
  lastCapture = null; // one sample per capture
  let jpegB64 = null;
  if (mlConsent === "text_and_screenshot") {
    let img = capture.image;
    if (img.getSize().width > 960) img = img.resize({ width: 960, quality: "good" });
    for (const q of [70, 55, 40]) {
      const buf = img.toJPEG(q);
      if (buf.length <= 380_000) { jpegB64 = buf.toString("base64"); break; }
    }
  }
  apiFetch("/screen/ml-samples", { method: "POST", body: JSON.stringify(sampleBody({ detectionId: result.id, lines: capture.lines, jpegB64, consent: mlConsent })) })
    .catch(() => { /* refused (consent changed, sensitive) or backend down: nothing is retried or kept */ });
}

async function refreshConsent() {
  try { mlConsent = (await apiFetch("/screen/ml-consent")).level ?? "off"; } catch { mlConsent = "off"; }
}

async function refreshOverview() {
  refreshConsent();
  try {
    state.overview = await apiFetch("/screen/overview");
    if (state.pending && !state.overview.pending_confirmations.some((p) => p.id === state.pending.id)) state.pending = null;
    if (!state.pending && state.overview.pending_confirmations.length) state.pending = state.overview.pending_confirmations[0];
    broadcast();
  } catch { /* backend down: the panel keeps its last overview */ }
}
const DECISIONS = new Set(["confirm_purchase", "added_to_cart", "not_purchased", "ignore"]);
ipcMain.handle("detection:resolve", async (_e, id, decision, price) => {
  if (!Number.isInteger(id) || !DECISIONS.has(decision)) throw new Error("Invalid choice");
  const body = { decision };
  if (price != null && /^\d+(\.\d{1,2})?$/.test(String(price))) body.price = String(price);
  await apiFetch(`/screen-detections/${id}/resolve`, { method: "POST", body: JSON.stringify(body) });
  state.pending = null;
  setStatus(decision === "confirm_purchase" ? "Purchase confirmed" : decision === "added_to_cart" ? "Saved as added to cart" : "Not counted as a purchase");
  await refreshOverview();
});
ipcMain.handle("recurring:decide", async (_e, id, decision) => {
  if (!Number.isInteger(id) || !["confirmed", "dismissed"].includes(decision)) throw new Error("Invalid choice");
  await apiFetch(`/screen/recurring/${id}`, { method: "POST", body: JSON.stringify({ decision }) });
  await refreshOverview();
});
ipcMain.handle("overview:refresh", () => refreshOverview());
ipcMain.handle("app:open-dashboard", (_e, section) => {
  const path = ["", "activity", "cart", "purchases", "recurring", "expenses"].includes(section) ? `/dashboard${section ? "/" + section : ""}` : "/dashboard";
  if (!mainWin) createMain();
  mainWin.show(); mainWin.focus();
  return loadWebsite(path);
});
ipcMain.handle("customers:demo", () => apiFetch("/demo/customers"));
ipcMain.handle("customers:set", async (_e, id) => {
  settings.customerId = id || null;
  saveSettings();
  await refreshCustomer();
});
ipcMain.handle("app:open-web", () => {
  if (!mainWin) createMain();
  mainWin.show(); mainWin.focus();
  return loadWebsite("/me");
});
ipcMain.handle("app:retry-web", () => loadWebsite("/"));

// Website → assistant. Only the ShopWise site in the main window may call these.
function fromWebsite(e) {
  return !!mainWin && e.sender === mainWin.webContents && sameOrigin(e.senderFrame?.url ?? "");
}
ipcMain.handle("web:assistant-state", (e) => (fromWebsite(e) ? webState() : null));
ipcMain.handle("web:assistant-start", (e, identity) => (fromWebsite(e) ? startFromWeb(identity) : null));
ipcMain.handle("web:assistant-pause", (e) => { if (fromWebsite(e)) stopWatching(); });
ipcMain.handle("web:assistant-resume", (e) => (fromWebsite(e) ? startFromWeb(null) : null));
ipcMain.handle("web:assistant-stop", (e) => {
  if (!fromWebsite(e)) return;
  stopWatching();
  panel?.close();
});
ipcMain.handle("app:quit", () => app.quit());

/** The capture with one window's rectangle (screen coordinates) painted white. */
function blankRect(image, bounds, display) {
  const { width: W, height: H } = image.getSize();
  const k = W / display.size.width;
  const x0 = Math.max(0, Math.floor((bounds.x - display.bounds.x) * k)), y0 = Math.max(0, Math.floor((bounds.y - display.bounds.y) * k));
  const x1 = Math.min(W, Math.ceil((bounds.x - display.bounds.x + bounds.width) * k)), y1 = Math.min(H, Math.ceil((bounds.y - display.bounds.y + bounds.height) * k));
  if (x1 <= x0 || y1 <= y0) return image;
  const bmp = Buffer.from(image.toBitmap());
  for (let y = y0; y < y1; y++) bmp.fill(255, (y * W + x0) * 4, (y * W + x1) * 4);
  return nativeImage.createFromBitmap(bmp, { width: W, height: H });
}

// ------------------------------------------------------------------ lifecycle
app.whenReady().then(async () => {
  screen.on("display-metrics-changed", () => setExpanded(state.expanded));
  if (DIAGNOSE) {
    const d = screen.getPrimaryDisplay();
    const sources = await desktopCapturer.getSources({ types: ["screen"], thumbnailSize: { width: 1200, height: 800 } }).catch((e) => e.message);
    const out = path.join(app.getPath("temp"), "shopwise-diagnose.png");
    if (Array.isArray(sources) && sources[0]) fs.writeFileSync(out, sources[0].thumbnail.toPNG());
    console.log(JSON.stringify({ permission: permission(), display: d.size, scale: d.scaleFactor,
      sources: Array.isArray(sources) ? sources.map((s) => ({ id: s.id, display_id: s.display_id, empty: s.thumbnail.isEmpty() })) : sources, capture: out }));
    app.exit(0);
    return;
  }
  if (SELFTEST_PNG) {
    // Verifies the bundled OCR end to end (useful on a freshly installed build). Prints the JSON record.
    try {
      await ocr.init(langPath());
      console.log(JSON.stringify(detect(await ocr.readLines(fs.readFileSync(SELFTEST_PNG))), null, 2));
      await ocr.close();
      app.exit(0);
    } catch (e) {
      console.error("OCR self-test failed:", e);
      app.exit(1);
    }
    return;
  }
  loadSettings();
  await refreshCustomer();
  if (SNAPSHOT_DIR) return snapshot();
  createMain(); // the assistant starts only when the customer asks for it on the site
});
app.on("second-instance", () => { if (mainWin) { if (mainWin.isMinimized()) mainWin.restore(); mainWin.show(); mainWin.focus(); } });
app.on("window-all-closed", () => app.quit());
app.on("before-quit", () => { clearInterval(ticker); ocr.close(); });

// Dev/QA only: render each screen to PNG without needing screen-recording permission.
async function snapshot() {
  const fsp = fs.promises;
  await fsp.mkdir(SNAPSHOT_DIR, { recursive: true });
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const grab = async (w, name) => fsp.writeFile(path.join(SNAPSHOT_DIR, name), (await w.webContents.capturePage()).toPNG());
  createOnboarding();
  await wait(1500);
  await grab(onboarding, "onboarding.png");
  createPanel();
  await wait(1500);
  onboarding.destroy();
  state.running = true;
  setStatus("Watching for buy / add to cart…");
  await wait(300);
  await grab(panel, "panel-collapsed.png");
  activate(detect([
    { text: "www.demo-store.example Home Deals", top: 10, height: 12, confidence: 90 },
    { text: "Phantom Lightweight Wireless Gaming Mouse", top: 120, height: 34, confidence: 92 },
    { text: "Rs. 2,299 MRP Rs. 2,999", top: 200, height: 26, confidence: 90 },
    { text: "Add to Cart", top: 300, height: 18, confidence: 90 },
    { text: "Buy Now", top: 330, height: 18, confidence: 90 },
  ]));
  await wait(1200);
  await grab(panel, "panel-active.png");
  app.exit(0);
}
