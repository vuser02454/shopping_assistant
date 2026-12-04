const $ = (id) => document.getElementById(id);
const sw = window.shopwise;
let state = null;
let record = null; // editable copy of the JSON detection record
let tab = "added_to_cart";
let shownDetectionAt = null;
let shownResultAt = null;
let collapseTimer = null;
let hovering = false;

const LABEL = { added_to_cart: "Added to cart", bought: "Bought", needs_choice: "Needs your choice" };
const DID = {
  viewed: "Viewed", added_to_cart: "Added to cart", removed_from_cart: "Removed from cart", wishlisted: "Wishlisted",
  checkout_started: "Checkout started", bought: "Purchase", subscription: "Subscription", payment: "Payment",
};
const STATUS = { pending_confirmation: "awaiting confirmation", confirmed: "confirmed", rejected: "not purchased", recorded: "" };
const KIND = { bought: "Order confirmation", subscription: "Subscription confirmation", payment: "Payment confirmation" };
let shownPending = null;

function text(el, value) { el.textContent = value; }
function money(v, currency) {
  if (!v) return "";
  try { return new Intl.NumberFormat("en-IN", { style: "currency", currency: currency || "INR", maximumFractionDigits: Number(v) % 1 ? 2 : 0 }).format(Number(v)); }
  catch { return `${currency ?? ""} ${v}`.trim(); }
}

function renderRecord() {
  if (!record) return;
  const a = record.action;
  $("act-cart").setAttribute("aria-pressed", String(a === "added_to_cart"));
  $("act-bought").setAttribute("aria-pressed", String(a === "bought"));
  text($("json"), JSON.stringify(record, null, 2));
  const auto = record.status === "auto_classified";
  text($("d-chip"), auto ? `Detected: ${LABEL[a]}` : "Buy / Add to cart on screen");
  $("d-chip").style.color = a === "bought" ? "var(--bought)" : a === "added_to_cart" ? "var(--cart)" : "var(--accent)";
  text($("d-title"), a === "bought" ? "Purchase spotted: please confirm" : a === "added_to_cart" ? "Added to cart detected" : "What did you do with this product?");
  // When the order's item couldn't be told apart from recommendations or delivery details, say so and ask.
  const unresolved = ["bought", "payment", "subscription"].includes(a) && !record.product.name;
  const fromEarlier = record.product_role_source === "earlier_frame" ? " The product name comes from an earlier screen: please check it." : "";
  const orderable = (record.items ?? []).filter((i) => i.available);
  const facts = [record.brand && `Brand ${record.brand}`, record.site].filter(Boolean).join(" · ");
  text($("d-sub"), unresolved
    ? "An order screen, but it doesn't show which item was bought (other names on it look like recommendations or delivery details). Type the product, or dismiss."
    : !record.product.name && orderable.length > 1
      ? `This cart shows ${orderable.length} items you can order. Which one did you add?`
      : !record.product.name
        ? `Spotted: ${record.evidence.slice(0, 4).map((e) => `“${e}”`).join(", ")}, but no product name could be read. Type it, or dismiss.`
        : `${facts ? `${facts}. ` : ""}Read from: ${record.evidence.slice(0, 3).map((e) => `“${e}”`).join(", ")}.${fromEarlier}`);
  // Only the fields that were read approximately, or not read, are flagged.
  const hint = $("f-hint");
  const flags = [];
  if (record.product.name && record.product.price_is_estimate && $("f-price").value === record.product.price) flags.push("price read approximately (₹ symbol)");
  if (record.product.name && !record.product.price) flags.push("no price was shown for this item");
  if ((record.uncertain_fields ?? []).includes("quantity")) flags.push("quantity not shown, 1 assumed");
  hint.hidden = !flags.length;
  hint.textContent = flags.length ? `Please check: ${flags.join("; ")}.` : "";
  hint.style.color = "var(--warn)";
  $("save").disabled = !["added_to_cart", "bought"].includes(a) || $("f-name").value.trim().length < 2;
  // The action was read: no need to choose it. A cart with several items: pick one first, the form comes after.
  const picking = !record.product.name && (record.items ?? []).some((i) => i.available);
  $("act-cart").parentElement.style.display = (record.status === "auto_classified" && record.product.name) || picking ? "none" : "";
  $("f-name").closest("div").style.display = picking ? "none" : "";
}

function fillFields() {
  $("f-name").value = record.product.name ?? "";
  $("f-price").value = record.product.price ?? "";
  $("f-qty").value = String(record.quantity ?? 1);
  $("f-site").value = record.site ?? "";
}

// Read-only while showing what was read; "Edit details" (or nothing read) makes the fields editable.
function setEditable(on) {
  for (const id of ["f-name", "f-price", "f-qty", "f-site"]) $(id).readOnly = !on;
  $("d-edit").hidden = on;
}

/** A cart listing several items: each read item is offered as-is; picking one fills the card (nothing to type). */
function renderItems() {
  const ul = $("d-items");
  const items = record.product.name ? [] : record.items ?? [];
  ul.style.display = items.length ? "" : "none";
  ul.replaceChildren(...items.map((i) => {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.disabled = !i.available;
    const meta = [i.price ? `${money(i.price, i.currency)}${i.price_is_estimate ? " (approx.)" : ""}` : "price not shown",
      `qty ${i.quantity}`, i.brand, !i.available && "out of stock"].filter(Boolean).join(" · ");
    b.append(Object.assign(document.createElement("span"), { textContent: i.name }), Object.assign(document.createElement("small"), { textContent: meta }));
    b.addEventListener("click", () => {
      record.product = { name: i.name, price: i.price, currency: i.currency, price_is_estimate: i.price_is_estimate };
      Object.assign(record, { quantity: i.quantity, brand: i.brand, product_role: "CART_PRODUCT", product_role_confidence: i.confidence,
        product_role_source: "this_screen", uncertain_fields: i.quantity_read ? [] : ["quantity"] });
      fillFields(); setEditable(false); renderItems(); renderRecord();
    });
    li.append(b);
    return li;
  }));
}

function showDetection(d) {
  record = structuredClone(d);
  fillFields();
  setEditable(!d.product.name);
  renderItems();
  const box = $("detection");
  box.hidden = false;
  box.classList.remove("slide-in"); void box.offsetWidth; box.classList.add("slide-in"); // replay for each new detection
  $("result").hidden = true;
  $("d-error").hidden = true;
  renderRecord();
  if (!d.product.name && !(d.items ?? []).some((i) => i.available)) $("f-name").focus();
}

function render(s) {
  state = s;
  document.body.classList.toggle("is-collapsed", !s.expanded);
  const active = !!s.detection;
  $("shell").classList.toggle("active", active);
  const color = s.permission !== "granted" ? "var(--bad)" : active ? "var(--accent)" : s.running ? "#e5484d" : "var(--muted)";
  for (const id of ["dot", "c-dot"]) $(id).style.background = color;
  text($("status"), s.status);
  text($("c-status"), active ? "Shopping spotted" : s.running ? "Watching" : "Paused");
  text($("w-title"), s.permission !== "granted" ? "Screen permission needed" : s.running ? "Watching your screen" : "Paused");
  text($("w-last"), s.lastCheck ? `Last check ${new Date(s.lastCheck).toLocaleTimeString()}` : "");
  text($("toggle"), s.running ? "Pause" : "Start");
  if (active && s.detection.detected_at !== shownDetectionAt) {
    shownDetectionAt = s.detection.detected_at;
    showDetection(s.detection);
  }
  if (!active) $("detection").hidden = true;
  $("auto-save").checked = !!s.autoSave;
  text($("privacy-note"), s.autoSave
    ? "Text is read on this computer; payment and sign-in screens are skipped. Purchases wait for your OK unless an order number is read. Every save can be undone."
    : "Text is read on this computer. Nothing is sent unless you press Save.");
  const r = s.lastResult;
  if (r && `${r.at}|${r.undone}` !== shownResultAt) {
    shownResultAt = `${r.at}|${r.undone}`;
    showResult(r);
  }
  if (!r) $("result").hidden = true;
  renderPending(s.pending);
  renderOverview(s.overview);
}

function renderPending(p) {
  const box = $("pending");
  box.hidden = !p;
  if (!p) { shownPending = null; return; }
  if (shownPending === p.id) return;
  shownPending = p.id;
  text($("p-name"), p.detected_name);
  text($("p-meta"), [money(p.detected_price, p.currency), p.merchant || p.site, `Detected: ${KIND[p.action] ?? DID[p.action]}`].filter(Boolean).join(" · "));
  $("p-price-row").hidden = !!p.detected_price;
  $("p-price").value = "";
  $("p-error").hidden = true;
  box.classList.remove("slide-in"); void box.offsetWidth; box.classList.add("slide-in");
}

function renderOverview(o) {
  $("month").hidden = !o;
  if (!o) return;
  const m = o.this_month;
  text($("m-total"), money(m.total_spending, o.currency) || money("0", o.currency));
  text($("m-meta"), [`${m.confirmed_count} confirmed`, m.pending_confirmation.count ? `${m.pending_confirmation.count} waiting` : null,
    Number(m.recurring_monthly_commitment) ? `${money(m.recurring_monthly_commitment, o.currency)}/month recurring` : null,
    Number(m.cart_value) ? `${money(m.cart_value, o.currency)} in carts` : null].filter(Boolean).join(" · "));
  const r = o.recurring_to_review?.[0];
  $("recurring").hidden = !r;
  if (r) {
    $("recurring").dataset.id = r.id;
    const per = { weekly: "week", monthly: "month", quarterly: "quarter", half_yearly: "half-year", yearly: "year" }[r.billing_interval] ?? r.billing_interval;
    text($("r-name"), `${r.merchant} · ${money(r.amount, r.currency)}/${per}`);
    text($("r-meta"), `Based on ${r.occurrence_count} similar payment${r.occurrence_count === 1 ? "" : "s"} · ${r.confidence_label ?? ""} confidence` +
      (r.estimated_next_payment ? ` · next expected ${r.estimated_next_payment}` : ""));
  }
}

function showResult(r) {
  const res = $("result");
  res.hidden = false;
  res.replaceChildren();
  const where = r.sent.action === "bought" ? "Bought" : "Added to cart";
  const color = r.sent.action === "bought" ? "var(--bought)" : "var(--cart)";
  const h = document.createElement("p");
  h.style.cssText = `font-weight:700;color:${r.undone ? "var(--muted)" : color}`;
  h.textContent = r.undone ? `Undone: not saved under “${where}”` : r.duplicate ? `Already saved under “${where}”` : `✓ ${r.auto ? "Saved automatically" : "Saved"} under “${where}”`;
  const what = document.createElement("p");
  what.style.marginTop = "6px";
  what.textContent = [r.sent.name, money(r.sent.price, r.sent.currency), r.sent.site].filter(Boolean).join(" · ");
  const p = document.createElement("p");
  p.className = "muted";
  p.style.cssText = "margin-top:4px;font-size:12px";
  p.textContent = r.undone ? "It stays ignored while this page is on screen."
    : r.matched_product ? `Matched ShopWise product: ${r.matched_product.name}${r.recorded_as_purchase ? " · in your purchase history" : ""}.`
    : r.category ? `Not in the ShopWise catalogue; noted your interest in ${r.category.name}.` : "";
  res.append(h, what, p);
  if (r.record?.product_source) {
    const src = Object.assign(document.createElement("p"), { className: "muted", textContent: `Product from the ${r.record.product_source}.` });
    src.style.fontSize = "11px";
    res.append(src);
  }
  if (r.record?.product?.price_is_estimate && !r.undone) {
    const est = Object.assign(document.createElement("p"), { className: "error", textContent: "Price read approximately. Edit if it's wrong." });
    est.style.color = "var(--warn)";
    res.append(est);
  }
  if (!r.undone) {
    const row = document.createElement("div");
    row.className = "row";
    row.style.marginTop = "10px";
    const undo = Object.assign(document.createElement("button"), { className: "ghost", textContent: "Undo" });
    undo.addEventListener("click", () => sw.undo().catch(showError));
    const edit = Object.assign(document.createElement("button"), { className: "ghost grow", textContent: "Edit details" });
    edit.addEventListener("click", () => sw.edit().catch(showError));
    row.append(undo, edit);
    res.append(row);
  }
  tab = r.sent.action;
  selectTab();
  // An automatic save shouldn't leave the panel open over the shop: tuck it away unless the customer is using it.
  clearTimeout(collapseTimer);
  if (r.auto) collapseTimer = setTimeout(() => { if (!hovering && !state?.detection) sw.setExpanded(false); }, 12000);
}

function showError(e) {
  const p = Object.assign(document.createElement("p"), { className: "error", textContent: e.message.replace(/^Error invoking remote method '[^']+': (Error: )?/, "") });
  $("result").append(p);
}

async function loadList() {
  const ul = $("list");
  try {
    const rows = await sw.list(tab === "activity" ? null : tab);
    if (tab === "activity") {
      ul.replaceChildren(...(rows.length ? rows : [null]).map((r) => {
        const li = document.createElement("li");
        if (!r) { li.textContent = "No shopping activity recorded yet."; li.className = "muted"; return li; }
        const time = new Date(r.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
        const left = Object.assign(document.createElement("span"), { textContent: `${time} — ${DID[r.action] ?? r.action}: ${r.detected_name}` });
        const right = Object.assign(document.createElement("span"), { className: "muted",
          textContent: [money(r.detected_price, r.currency), STATUS[r.status]].filter(Boolean).join(" · ") });
        li.append(left, right);
        return li;
      }));
      return;
    }
    ul.replaceChildren(...(rows.length ? rows : [null]).map((r) => {
      const li = document.createElement("li");
      if (!r) { li.textContent = tab === "bought" ? "No purchases saved yet." : "Nothing added to cart yet."; li.className = "muted"; return li; }
      const left = document.createElement("span");
      left.textContent = `${r.matched_product ? r.matched_product.image + " " : ""}${r.detected_name}`;
      const right = document.createElement("span");
      right.className = "muted";
      right.textContent = [money(r.detected_price, r.currency), r.site].filter(Boolean).join(" · ") || new Date(r.created_at).toLocaleDateString();
      li.append(left, right);
      return li;
    }));
  } catch (e) {
    ul.replaceChildren(Object.assign(document.createElement("li"), { textContent: `Couldn't load: ${e.message}`, className: "error" }));
  }
}

async function loadAccounts() {
  const sel = $("account");
  const opts = [{ id: "", display_name: "Guest (this computer)" }];
  try { opts.push(...(await sw.demoCustomers())); } catch {}
  sel.replaceChildren(...opts.map((c) => Object.assign(document.createElement("option"), { value: c.id, textContent: c.display_name })));
  sel.value = state?.customerId ?? "";
}

// ------------------------------------------------------------------ events
for (const [id, action] of [["act-cart", "added_to_cart"], ["act-bought", "bought"]]) {
  $(id).addEventListener("click", () => { record.action = action; record.status = "confirmed_by_customer"; renderRecord(); });
}
for (const [id, key] of [["f-name", "name"], ["f-price", "price"]]) {
  $(id).addEventListener("input", (e) => {
    record.product[key] = key === "price" ? e.target.value.replace(/[^\d.]/g, "") || null : e.target.value;
    renderRecord();
  });
}
$("f-site").addEventListener("input", (e) => { record.site = e.target.value || null; renderRecord(); });
$("f-qty").addEventListener("input", (e) => {
  const n = Number(e.target.value.replace(/\D/g, ""));
  record.quantity = n >= 1 && n <= 99 ? n : 1;
  record.uncertain_fields = (record.uncertain_fields ?? []).filter((f) => f !== "quantity");
  renderRecord();
});
$("d-edit").addEventListener("click", () => { setEditable(true); $("f-name").focus(); });
$("save").addEventListener("click", async () => {
  $("save").disabled = true;
  try {
    await sw.confirm(record); // the result card is drawn from state.lastResult
    $("detection").hidden = true;
  } catch (e) {
    const err = $("d-error");
    err.hidden = false;
    err.textContent = e.message.replace(/^Error invoking remote method '[^']+': (Error: )?/, "");
    renderRecord();
  }
});
$("ignore").addEventListener("click", () => sw.dismiss());
$("auto-save").addEventListener("change", (e) => sw.setAutoSave(e.target.checked));
document.addEventListener("mouseenter", () => { hovering = true; });
document.addEventListener("mouseleave", () => { hovering = false; });
$("toggle").addEventListener("click", () => (state.running ? sw.stop() : sw.start()));
$("expand").addEventListener("click", () => sw.setExpanded(true));
$("collapse").addEventListener("click", () => sw.setExpanded(false));
$("account").addEventListener("change", async (e) => { await sw.setCustomer(e.target.value); loadList(); });
$("open-web").addEventListener("click", () => sw.openShopWise());
$("quit").addEventListener("click", () => sw.quit());

function selectTab() {
  $("tab-activity").setAttribute("aria-selected", String(tab === "activity"));
  $("tab-cart").setAttribute("aria-selected", String(tab === "added_to_cart"));
  $("tab-bought").setAttribute("aria-selected", String(tab === "bought"));
  loadList();
}
$("tab-activity").addEventListener("click", () => { tab = "activity"; selectTab(); });
$("tab-cart").addEventListener("click", () => { tab = "added_to_cart"; selectTab(); });

// Confirmation card: nothing counts as spending until the customer answers.
async function resolve(decision) {
  const p = state?.pending;
  if (!p) return;
  const price = $("p-price").value.trim().replace(/[^\d.]/g, "") || null;
  if (decision === "confirm_purchase" && !p.detected_price && !price) {
    $("p-error").hidden = false; text($("p-error"), "Enter the amount you paid first."); return;
  }
  try { await sw.resolve(p.id, decision, price); loadList(); }
  catch (e) { $("p-error").hidden = false; text($("p-error"), e.message.replace(/^Error invoking remote method '[^']+': (Error: )?/, "")); }
}
$("p-confirm").addEventListener("click", () => resolve("confirm_purchase"));
$("p-cart").addEventListener("click", () => resolve("added_to_cart"));
$("p-no").addEventListener("click", () => resolve("not_purchased"));
$("p-ignore").addEventListener("click", () => resolve("ignore"));
$("r-yes").addEventListener("click", () => sw.decideRecurring(Number($("recurring").dataset.id), "confirmed"));
$("r-no").addEventListener("click", () => sw.decideRecurring(Number($("recurring").dataset.id), "dismissed"));
$("r-history").addEventListener("click", () => sw.openDashboard("recurring"));
$("m-open").addEventListener("click", () => sw.openDashboard("expenses"));
$("tab-bought").addEventListener("click", () => { tab = "bought"; selectTab(); });

sw.onState(render);
sw.getState().then((s) => { render(s); loadAccounts(); selectTab(); sw.refreshOverview(); });
