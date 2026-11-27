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

function text(el, value) { el.textContent = value; }
function money(v, currency) {
  if (!v) return "";
  try { return new Intl.NumberFormat("en-IN", { style: "currency", currency: currency || "INR" }).format(Number(v)); }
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
  text($("d-title"), auto ? (a === "bought" ? "Looks like you bought this" : "Looks like you added this to your cart") : "What did you do with this product?");
  text($("d-sub"), `Spotted: ${record.evidence.slice(0, 4).map((e) => `“${e}”`).join(", ")}. Check the details, then save.`);
  const hint = $("f-hint");
  hint.hidden = !(record.product.price_is_estimate && $("f-price").value === record.product.price);
  hint.textContent = "Price read approximately (₹ symbol). Please check.";
  hint.style.color = "var(--warn)";
  $("save").disabled = !["added_to_cart", "bought"].includes(a) || $("f-name").value.trim().length < 2;
}

function showDetection(d) {
  record = structuredClone(d);
  $("f-name").value = d.product.name ?? "";
  $("f-price").value = d.product.price ?? "";
  $("f-site").value = d.site ?? "";
  const box = $("detection");
  box.hidden = false;
  box.classList.remove("slide-in"); void box.offsetWidth; box.classList.add("slide-in"); // replay for each new detection
  $("result").hidden = true;
  $("d-error").hidden = true;
  renderRecord();
  if (!d.product.name) $("f-name").focus();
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
    ? "Text is read on this computer. Only the product name, price, site and action are sent, and you can undo any save."
    : "Text is read on this computer. Nothing is sent unless you press Save.");
  const r = s.lastResult;
  if (r && `${r.at}|${r.undone}` !== shownResultAt) {
    shownResultAt = `${r.at}|${r.undone}`;
    showResult(r);
  }
  if (!r) $("result").hidden = true;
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
    const rows = await sw.list(tab);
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
  $("tab-cart").setAttribute("aria-selected", String(tab === "added_to_cart"));
  $("tab-bought").setAttribute("aria-selected", String(tab === "bought"));
  loadList();
}
$("tab-cart").addEventListener("click", () => { tab = "added_to_cart"; selectTab(); });
$("tab-bought").addEventListener("click", () => { tab = "bought"; selectTab(); });

sw.onState(render);
sw.getState().then((s) => { render(s); loadAccounts(); selectTab(); });
