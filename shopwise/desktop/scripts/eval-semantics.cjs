// Offline evaluation of semantic roles + product extraction on the cross-application suite
// (test/fixtures/semantic-suite.cjs). Not shipped in the app.
// Usage: node scripts/eval-semantics.cjs [--detector <path to detect.cjs>] [--out report.json] [--errors]
//   --detector  score another detector build on the same screens (e.g. the pre-change one from git) for a baseline
// Replays sequences like main.cjs: product pages are remembered, later screens are filled from them (flow.cjs).
const path = require("node:path");
const fs = require("node:fs");
const { cases, sequences } = require("../test/fixtures/semantic-suite.cjs");
const { fillFromViewed, sameProduct } = require("../src/flow.cjs");

const arg = (k) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : null; };
const detectorPath = path.resolve(arg("--detector") ?? path.join(__dirname, "..", "src", "detect.cjs"));
const { detect } = require(detectorPath);
const PRODUCT_ROLES = new Set(["PURCHASED_PRODUCT", "VIEWED_PRODUCT", "PRODUCT_RECOMMENDATION", "WISHLIST_PRODUCT", "CART_PRODUCT", "SEARCH_RESULT_PRODUCT"]);
const MONEY = new Set(["bought", "payment", "subscription"]);
const MIN = 60_000;

// Mirror of backend app/engines/screen_activity.decide() for confirmation="auto".
function autoConfirmable(r) {
  return MONEY.has(r.action) && !!r.order_reference && (r.detection_confidence ?? 0) >= 0.85 && r.product?.price != null &&
    r.product_role === "PURCHASED_PRODUCT" && r.product_role_source === "this_screen" && (r.product_role_confidence ?? 0) >= 0.75;
}

const norm = (s) => (s ?? "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const nameMatches = (pred, truth) => pred != null && [truth].flat().some((t) => t != null && (norm(pred) === norm(t) || (sameProduct(pred, t) && sameProduct(t, pred))));

function findEntity(entities, text) {
  return entities.find((e) => norm(e.text) === norm(text)) ??
    entities.find((e) => sameProduct(e.text, text) && sameProduct(text, e.text)) ?? null;
}

function replay(frames) {
  let lastViewed = null, prevKey = null;
  return frames.map((f) => {
    const now = new Date(Date.UTC(2026, 10, 28, 12) + f.at * MIN);
    const t0 = process.hrtime.bigint();
    let rec = detect(f.lines, { now });
    const ms = Number(process.hrtime.bigint() - t0) / 1e6;
    if (rec && rec.action !== "sensitive") {
      if (rec.action !== "needs_choice") rec = fillFromViewed(rec, lastViewed, { now: now.getTime(), memoryMs: 30 * MIN });
      if (rec.product?.name) lastViewed = { product: { ...rec.product }, site: rec.site, at: now.getTime(), role: rec.product_role ?? null, role_confidence: rec.product_role_confidence ?? null };
    }
    const key = rec?.product ? `${rec.action}|${(rec.product.name ?? rec.evidence.join("|")).toLowerCase()}` : null;
    const duplicate = key != null && key === prevKey;
    prevKey = key ?? prevKey;
    return { rec, ms, duplicate };
  });
}

const units = [
  ...cases.map((c) => ({ id: c.id, app: c.app, frame: 0, frames: [{ at: 0, lines: c.lines, expect: c.expect }] })),
  ...sequences.map((s) => ({ id: s.id, app: s.app, frames: s.frames })),
];

const m = { frames: 0, tp: 0, fp: 0, fn: 0, tn: 0, action_ok: 0, money_frames: 0, false_purchase: 0, false_auto_confirm: 0,
  missed_auto_confirm: 0, role_n: 0, role_ok: 0, role_unknown: 0, role_wrong: 0, dp_n: 0, dp_as_product: 0, dp_named: 0,
  rec_n: 0, rec_as_purchase: 0, pur_n: 0, pur_as_rec: 0, seq_expect_n: 0, seq_expect_ok: 0, latencies: [] };
const errors = [];
const byApp = {};

for (const u of units) {
  const out = replay(u.frames);
  u.frames.forEach((f, i) => {
    const exp = f.expect;
    if (!exp) return;
    const { rec, ms, duplicate } = out[i];
    const tag = `${u.id}${u.frames.length > 1 ? `#${i + 1}` : ""}`;
    const app = (byApp[u.app] ??= { frames: 0, product_ok: 0, roles: 0, roles_ok: 0 });
    m.frames++; app.frames++; m.latencies.push(ms);
    const action = rec?.action ?? null;
    if (action === exp.action) m.action_ok++; else errors.push(`${tag}: action ${action} (expected ${exp.action})`);
    const pred = rec?.product?.name ?? null;
    const truth = exp.product ?? null;
    const ok = truth == null ? pred == null : nameMatches(pred, truth);
    if (ok) app.product_ok++;
    if (pred != null && truth != null && ok) m.tp++;
    else if (pred != null) { m.fp++; if (truth != null) m.fn++; errors.push(`${tag}: product "${pred}" (expected ${JSON.stringify(truth)})`); }
    else if (truth != null) { m.fn++; errors.push(`${tag}: no product (expected ${JSON.stringify(truth)})`); }
    else m.tn++;
    if (MONEY.has(action) || MONEY.has(exp.action)) {
      m.money_frames++;
      if (MONEY.has(action) && pred != null && !(MONEY.has(exp.action) && nameMatches(pred, truth))) {
        m.false_purchase++; errors.push(`${tag}: FALSE PURCHASE "${pred}"`);
      }
      if (rec && autoConfirmable(rec) && !(MONEY.has(exp.action) && nameMatches(pred, truth))) { m.false_auto_confirm++; errors.push(`${tag}: FALSE AUTO-CONFIRM "${pred}"`); }
    }
    for (const k of ["role_source", "auto_confirmable", "duplicate_of_previous"]) {
      if (exp[k] === undefined) continue;
      m.seq_expect_n++;
      const got = k === "role_source" ? rec?.product_role_source ?? null : k === "auto_confirmable" ? !!rec && autoConfirmable(rec) : duplicate;
      if (got === exp[k]) m.seq_expect_ok++; else errors.push(`${tag}: ${k} ${got} (expected ${exp[k]})`);
      if (k === "auto_confirmable" && exp[k] === true && got !== true) m.missed_auto_confirm++;
    }
    const entities = rec?.semantic?.entities ?? [];
    for (const [text, role] of Object.entries(exp.roles ?? {})) {
      if (!rec?.semantic) break; // detector without semantic roles (baseline): role metrics not applicable
      const e = findEntity(entities, text);
      const got = e?.role ?? "(not found)";
      m.role_n++; app.roles++;
      if (got === role) { m.role_ok++; app.roles_ok++; }
      else if (got === "UNKNOWN") m.role_unknown++;
      else { m.role_wrong++; }
      if (got !== role) errors.push(`${tag}: "${text}" -> ${got}${e?.alternatives ? ` ${JSON.stringify(e.alternatives)}` : ""} (expected ${role})`);
      if (role === "DELIVERY_PERSON") { m.dp_n++; if (PRODUCT_ROLES.has(got)) m.dp_as_product++; }
      if (role === "PRODUCT_RECOMMENDATION") { m.rec_n++; if (got === "PURCHASED_PRODUCT") m.rec_as_purchase++; }
      if (role === "PURCHASED_PRODUCT") { m.pur_n++; if (got === "PRODUCT_RECOMMENDATION") m.pur_as_rec++; }
    }
    // A delivery person's name used as the product, whatever roles the detector reports.
    for (const [text, role] of Object.entries(exp.roles ?? {})) {
      if (role === "DELIVERY_PERSON" && pred != null && norm(pred).includes(norm(text)) && !nameMatches(pred, truth)) m.dp_named++;
    }
  });
}

const r = (a, b) => (b ? Math.round((a / b) * 1000) / 1000 : null);
const lat = [...m.latencies].sort((a, b) => a - b);
const q = (p) => Math.round(lat[Math.min(lat.length - 1, Math.floor(p * lat.length))] * 100) / 100;
const report = {
  detector: path.relative(process.cwd(), detectorPath),
  screens: m.frames, cases: cases.length, sequences: sequences.length, apps: Object.keys(byApp).length,
  action_accuracy: r(m.action_ok, m.frames),
  product: { precision: r(m.tp, m.tp + m.fp), recall: r(m.tp, m.tp + m.fn), tp: m.tp, fp: m.fp, fn: m.fn, correct_none: m.tn,
    false_identification_rate: r(m.fp, m.tp + m.fp) },
  false_purchase_rate: r(m.false_purchase, m.money_frames), false_purchases: m.false_purchase, money_screens: m.money_frames,
  false_auto_confirmations: m.false_auto_confirm, missed_auto_confirmations: m.missed_auto_confirm,
  delivery_person_named_as_product: m.dp_named,
  roles: m.role_n ? { labelled: m.role_n, accuracy: r(m.role_ok, m.role_n), unknown_rate: r(m.role_unknown, m.role_n), wrong_rate: r(m.role_wrong, m.role_n),
    delivery_person_as_product_rate: r(m.dp_as_product, m.dp_n), delivery_persons: m.dp_n,
    recommendation_as_purchase: `${m.rec_as_purchase}/${m.rec_n}`, purchase_as_recommendation: `${m.pur_as_rec}/${m.pur_n}` } : "not reported by this detector",
  temporal_checks: `${m.seq_expect_ok}/${m.seq_expect_n}`,
  latency_ms: { median: q(0.5), p95: q(0.95), max: q(1) },
  by_app: byApp,
  errors,
};
console.log(JSON.stringify({ ...report, errors: process.argv.includes("--errors") ? errors : `${errors.length} (use --errors)` }, null, 1));
const outPath = arg("--out");
if (outPath) fs.writeFileSync(outPath, JSON.stringify(report, null, 1) + "\n");
