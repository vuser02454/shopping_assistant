"use client";

// Screen-activity dashboard (/dashboard/*): what the screen assistant recorded, the confirmation queue, the screen
// cart, confirmed purchases/payments, recurring payments and monthly expenses. All figures come from the backend
// (GET /screen/*); nothing is computed or invented here. Pages refresh every 10 s while visible so they follow
// the desktop assistant.

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { LabelledBars, TrendLine } from "@/components/charts";
import Favourites from "@/components/Favourites";
import { useShop } from "@/components/ShopProvider";
import { api } from "@/lib/api";
import { useBudgetExperiment } from "@/lib/experiment";

// ---------------------------------------------------------------- types
export type Detection = {
  id: number; action: string; status: string; detected_name: string; detected_price: string | null; currency: string | null;
  site: string | null; merchant: string | null; quantity: number; order_reference: string | null; source: string;
  detection_confidence: number | null; extraction_confidence: number | null; created_at: string;
};
type CartRow = { key: string; detection_id: number; name: string; merchant: string | null; unit_price: string | null; currency: string | null;
  quantity: number; status: string; added_at: string; updated_at: string };
type Tx = { id: number; detection_id: number | null; kind: string; merchant: string; description: string; category: string | null;
  quantity: number; amount: string; currency: string; status: string; confirmation_source: string | null; order_reference: string | null; occurred_at: string };
type Recurring = { id: number; merchant: string; expense_name: string; amount: string; currency: string; billing_interval: string;
  estimated_next_payment: string | null; last_payment_date: string; occurrence_count: number; confidence: number;
  confidence_label: string | null; detection_status: string; user_decision: string | null; evidence: { reason: string; payments: { date: string; amount: string }[]; may_have_stopped: boolean } };
type Month = { total_spending: string; confirmed_count: number; confirmed_purchases: number; average_transaction: string | null; top_category: string | null;
  top_merchant: string | null; by_category: { name: string; total: string }[]; by_merchant: { name: string; total: string }[];
  daily: { date: string; total: string }[]; weekly: { week_start: string; total: string }[]; history: { month: string; total: string }[];
  previous_month_total: string; change_vs_previous_pct: number | null; refunded_this_month: string; pending_confirmation: { count: number; total: string };
  recurring_monthly_commitment: string; recurring_count: number; upcoming_payments: { merchant: string; name: string; amount: string; date: string }[];
  upcoming_total: string; cart_value: string; wishlist_value: string };
type Expenses = { month: string; primary_currency: string; currencies: Record<string, Month>; recurring: Recurring[] };
type Overview = { month: string; currency: string; this_month: Month; pending_confirmations: Detection[]; recurring_to_review: Recurring[];
  recent: Detection[]; latest_detection_id: number | null };

// ---------------------------------------------------------------- helpers
export function money(v: string | number | null | undefined, currency = "INR") {
  if (v === null || v === undefined || v === "") return "—";
  try { return new Intl.NumberFormat("en-IN", { style: "currency", currency, maximumFractionDigits: Number(v) % 1 ? 2 : 0 }).format(Number(v)); }
  catch { return `${currency} ${v}`; }
}
const DID: Record<string, string> = { viewed: "Viewed", added_to_cart: "Added to cart", removed_from_cart: "Removed from cart",
  wishlisted: "Wishlisted", checkout_started: "Checkout started", bought: "Purchase", subscription: "Subscription", payment: "Payment" };
const STATUS: Record<string, string> = { pending_confirmation: "Awaiting confirmation", confirmed: "Confirmed", rejected: "Not purchased", recorded: "Recorded" };
const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

/** GET with a 10 s refresh while the tab is visible. */
function usePolled<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    if (!path) return;
    api<T>(path).then((d) => { setData(d); setError(null); }).catch((e) => setError(e.message));
  }, [path]);
  useEffect(() => {
    load();
    const t = setInterval(() => { if (document.visibilityState === "visible") load(); }, 10000);
    return () => clearInterval(t);
  }, [load]);
  return { data, error, reload: load };
}

function State({ error, loading, empty, children }: { error: string | null; loading: boolean; empty?: boolean; children: React.ReactNode }) {
  if (error) return <p className="mt-6 text-sm text-bad">Couldn’t load this: {error}. Is the backend running?</p>;
  if (loading) return <p className="mt-6 text-sm text-muted" role="status">Loading…</p>;
  if (empty) return <p className="mt-6 text-sm text-muted">Nothing here yet. Start recording in the desktop app or in My ShopWise → Shopping activity.</p>;
  return <>{children}</>;
}

// ---------------------------------------------------------------- layout pieces
const SECTIONS = [["", "Overview"], ["activity", "Activity"], ["cart", "Cart"], ["purchases", "Purchases"], ["recurring", "Recurring"], ["expenses", "Expenses"], ["budget", "Budget"]];

// Spending views, shown only in experiment 2's variant B (Shopping + Budget Intelligence).
const BUDGET_SECTIONS = new Set(["expenses", "budget"]);

export function DashboardNav() {
  const path = usePathname();
  const { customer } = useShop();
  const { showBudget } = useBudgetExperiment(customer?.id);
  return (
    <nav aria-label="Screen activity" className="flex gap-1 overflow-x-auto border-b border-line">
      {SECTIONS.filter(([slug]) => showBudget === true || !BUDGET_SECTIONS.has(slug)).map(([slug, label]) => {
        const href = `/dashboard${slug ? `/${slug}` : ""}`;
        const active = path === href;
        return (
          <Link key={href} href={href} aria-current={active ? "page" : undefined}
            className={`shrink-0 border-b-2 px-3 py-2.5 text-sm transition-colors ${active ? "border-ink font-semibold" : "border-transparent text-muted hover:text-ink"}`}>
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

function Metric({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="border-t border-line pt-3">
      <p className="text-xs uppercase tracking-[0.14em] text-muted">{label}</p>
      <p className="num mt-1 text-2xl font-semibold">{value}</p>
      {note && <p className="mt-0.5 text-xs text-muted">{note}</p>}
    </div>
  );
}

// ---------------------------------------------------------------- confirmation cards
export function PendingCard({ d, onDone }: { d: Detection; onDone: () => void }) {
  const [price, setPrice] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function resolve(decision: string) {
    if (decision === "confirm_purchase" && !d.detected_price && !price) { setErr("Enter the amount you paid first."); return; }
    setBusy(true);
    try {
      await api(`/screen-detections/${d.id}/resolve`, { method: "POST", json: { decision, ...(price ? { price } : {}) } });
      onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <div className="card p-5">
      <p className="text-xs uppercase tracking-[0.14em] text-muted">Did you purchase this item?</p>
      <p className="mt-2 font-semibold">{d.detected_name}</p>
      <p className="mt-1 text-sm text-muted">
        {[d.detected_price && money(d.detected_price, d.currency ?? "INR"), d.merchant ?? d.site, `Detected: ${DID[d.action]} confirmation`, when(d.created_at)].filter(Boolean).join(" · ")}
      </p>
      {!d.detected_price && (
        <label className="mt-3 block text-xs text-muted">Amount paid
          <input className="field mt-1 block w-40" inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value.replace(/[^\d.]/g, ""))} />
        </label>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        <button className="btn btn-primary !py-2 text-xs" disabled={busy} onClick={() => resolve("confirm_purchase")}>Confirm purchase</button>
        <button className="btn btn-ghost !py-2 text-xs" disabled={busy} onClick={() => resolve("added_to_cart")}>Added to cart</button>
        <button className="btn btn-ghost !py-2 text-xs" disabled={busy} onClick={() => resolve("not_purchased")}>Not purchased</button>
        <button className="btn btn-ghost !py-2 text-xs" disabled={busy} onClick={() => resolve("ignore")}>Ignore</button>
      </div>
      <p className="mt-2 text-xs text-muted">Not counted as spending until you confirm it.</p>
      {err && <p className="mt-2 text-xs text-bad">{err}</p>}
    </div>
  );
}

function RecurringCard({ r, onDone, review = true }: { r: Recurring; onDone: () => void; review?: boolean }) {
  async function decide(decision: string) {
    await api(`/screen/recurring/${r.id}`, { method: "POST", json: { decision } });
    onDone();
  }
  return (
    <div className="card p-5">
      <p className="text-xs uppercase tracking-[0.14em] text-muted">
        {r.user_decision === "confirmed" ? "Confirmed recurring payment" : r.detection_status === "likely" ? "Likely recurring payment" : "Possible recurring payment detected"}
      </p>
      <p className="mt-2 font-semibold">{r.merchant} — {money(r.amount, r.currency)}/{r.billing_interval.replace("_", "-")}</p>
      <p className="mt-1 text-sm text-muted">
        Based on {r.occurrence_count} similar payment{r.occurrence_count === 1 ? "" : "s"} · {r.confidence_label} confidence ({Math.round(r.confidence * 100)}%)
        {r.estimated_next_payment ? ` · next expected ${r.estimated_next_payment}` : r.evidence.may_have_stopped ? " · may have stopped" : ""}
      </p>
      <p className="mt-1 text-xs text-muted">{r.evidence.reason}. Payments: {r.evidence.payments.map((p) => `${p.date} (${money(p.amount, r.currency)})`).join(", ")}</p>
      {r.user_decision === null && (
        <div className="mt-4 flex flex-wrap gap-2">
          <button className="btn btn-primary !py-2 text-xs" onClick={() => decide("confirmed")}>Confirm recurring</button>
          <button className="btn btn-ghost !py-2 text-xs" onClick={() => decide("dismissed")}>Not recurring</button>
          {review && <Link href="/dashboard/purchases" className="btn btn-ghost !py-2 text-xs">Review history</Link>}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- sections
export function OverviewSection() {
  const { data: o, error, reload } = usePolled<Overview>("/screen/overview");
  const { customer } = useShop();
  const { showBudget } = useBudgetExperiment(customer?.id);
  const [insights, setInsights] = useState<{ insights: { fact_id: string; text: string }[]; source: string } | null>(null);
  useEffect(() => { api<typeof insights>("/screen/insights").then(setInsights).catch(() => {}); }, [o?.latest_detection_id]);
  return (
    <State error={error} loading={!o}>
      {o && (
        <div className="mt-8 space-y-10">
          {/* Spending figures: variant B only. The confirmation queue below is the shared recording workflow. */}
          <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {showBudget && <Metric label="Spent this month" value={money(o.this_month.total_spending, o.currency)} note={`${o.this_month.confirmed_count} confirmed`} />}
            <Metric label="Waiting for you" value={String(o.this_month.pending_confirmation.count)} note={`${money(o.this_month.pending_confirmation.total, o.currency)} not counted yet`} />
            {showBudget && <Metric label="Recurring / month" value={money(o.this_month.recurring_monthly_commitment, o.currency)} note={`${o.this_month.recurring_count} recurring`} />}
            {showBudget && <Metric label="Upcoming (30 days)" value={money(o.this_month.upcoming_total, o.currency)} note={`${o.this_month.upcoming_payments.length} payment(s)`} />}
          </div>
          {!!o.pending_confirmations.length && (
            <section>
              <h2 className="text-lg font-semibold">Waiting for your confirmation</h2>
              <div className="mt-3 grid gap-3 md:grid-cols-2">{o.pending_confirmations.map((d) => <PendingCard key={d.id} d={d} onDone={reload} />)}</div>
            </section>
          )}
          {!!o.recurring_to_review.length && (
            <section>
              <h2 className="text-lg font-semibold">Recurring payments to review</h2>
              <div className="mt-3 grid gap-3 md:grid-cols-2">{o.recurring_to_review.map((r) => <RecurringCard key={r.id} r={r} onDone={reload} />)}</div>
            </section>
          )}
          <Favourites />
          {showBudget && !!insights?.insights.length && (
            <section>
              <h2 className="text-lg font-semibold">Insights</h2>
              <ul className="mt-3 space-y-2 text-sm">{insights.insights.map((i) => <li key={i.fact_id}>{i.text}</li>)}</ul>
              <p className="mt-2 text-xs text-muted">{insights.source === "template" ? "Calculated by ShopWise." : "Calculated by ShopWise, worded by Gemini (numbers checked)."}</p>
            </section>
          )}
          <section>
            <h2 className="text-lg font-semibold">Recent activity</h2>
            <Timeline rows={o.recent} />
          </section>
        </div>
      )}
    </State>
  );
}

function Timeline({ rows, onDelete }: { rows: Detection[]; onDelete?: (id: number) => void }) {
  if (!rows.length) return <p className="mt-3 text-sm text-muted">No shopping activity recorded yet.</p>;
  return (
    <ol className="mt-3 divide-y divide-line">
      {rows.map((r) => (
        <li key={r.id} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 py-3 text-sm">
          <span className="num w-36 shrink-0 text-xs text-muted">{when(r.created_at)}</span>
          <span className="min-w-0 flex-1"><span className="font-medium">{DID[r.action] ?? r.action}</span> — {r.detected_name}
            <span className="text-muted">{r.merchant || r.site ? ` · ${r.merchant ?? r.site}` : ""}</span></span>
          <span className="num">{r.detected_price ? money(r.detected_price, r.currency ?? "INR") : ""}</span>
          <span className={`text-xs ${r.status === "pending_confirmation" ? "font-semibold" : "text-muted"}`}>{STATUS[r.status]}</span>
          {onDelete && <button className="text-xs text-muted underline-offset-2 hover:underline" onClick={() => onDelete(r.id)}>Delete</button>}
        </li>
      ))}
    </ol>
  );
}

export function ActivitySection() {
  const [action, setAction] = useState("");
  const [rows, setRows] = useState<Detection[] | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fetchPage = useCallback((before?: number) => {
    const q = new URLSearchParams({ limit: "25", ...(action ? { action } : {}), ...(before ? { before_id: String(before) } : {}) });
    return api<Detection[]>(`/screen-detections?${q}`);
  }, [action]);
  useEffect(() => {
    let live = true;
    fetchPage().then((page) => { if (live) { setRows(page); setMore(page.length === 25); setError(null); } })
      .catch((e) => live && setError(e.message));
    return () => { live = false; };
  }, [fetchPage]);
  const load = (before: number) => fetchPage(before)
    .then((page) => { setRows((prev) => [...(prev ?? []), ...page]); setMore(page.length === 25); })
    .catch((e) => setError(e.message));
  async function remove(id: number) {
    await api(`/screen-detections/${id}`, { method: "DELETE" });
    setRows((r) => r?.filter((x) => x.id !== id) ?? null);
  }
  return (
    <div className="mt-8">
      <label className="text-xs text-muted">Show{" "}
        <select className="field ml-1" value={action} onChange={(e) => setAction(e.target.value)}>
          <option value="">All activity</option>
          {Object.entries(DID).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </label>
      <State error={error} loading={!rows}>
        {rows && <Timeline rows={rows} onDelete={remove} />}
        {more && rows && <button className="btn btn-ghost mt-4 !py-2 text-xs" onClick={() => load(rows[rows.length - 1].id)}>Load more</button>}
      </State>
    </div>
  );
}

export function CartSection() {
  const { data, error } = usePolled<CartRow[]>("/screen/cart");
  return (
    <State error={error} loading={!data} empty={data?.length === 0}>
      <table className="mt-6 w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-[0.12em] text-muted"><tr><th className="py-2">Product</th><th>Merchant</th><th className="num">Qty</th><th className="num">Price</th><th>Added</th><th>Status</th></tr></thead>
        <tbody className="divide-y divide-line">
          {data?.map((c) => (
            <tr key={c.key}><td className="py-3 pr-3 font-medium">{c.name}</td><td>{c.merchant ?? "—"}</td><td className="num">{c.quantity}</td>
              <td className="num">{money(c.unit_price, c.currency ?? "INR")}</td><td className="text-xs text-muted">{when(c.added_at)}</td>
              <td className="text-xs font-semibold">{c.status}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 text-xs text-muted">Carts are never counted as spending. Items expire after 30 days without a purchase.</p>
    </State>
  );
}

export function PurchasesSection() {
  const { data, error, reload } = usePolled<Tx[]>("/screen/transactions?limit=100");
  async function setStatus(id: number, status: string) {
    await api(`/screen/transactions/${id}/status`, { method: "POST", json: { status } });
    reload();
  }
  return (
    <State error={error} loading={!data} empty={data?.length === 0}>
      <table className="mt-6 w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-[0.12em] text-muted"><tr><th className="py-2">Date</th><th>What</th><th>Merchant</th><th className="num">Amount</th><th>Order ref</th><th>Status</th><th /></tr></thead>
        <tbody className="divide-y divide-line">
          {data?.map((t) => (
            <tr key={t.id}>
              <td className="num py-3 pr-3 text-xs text-muted">{when(t.occurred_at)}</td>
              <td className="pr-3"><span className="font-medium">{t.description}</span><span className="text-xs text-muted"> · {t.kind}{t.quantity > 1 ? ` × ${t.quantity}` : ""}</span></td>
              <td>{t.merchant}</td><td className="num">{money(t.amount, t.currency)}</td><td className="text-xs">{t.order_reference ?? "—"}</td>
              <td className="text-xs font-semibold">{t.status.replace("_", " ")}{t.confirmation_source ? <span className="font-normal text-muted"> · {t.confirmation_source.replaceAll("_", " ")}</span> : null}</td>
              <td className="whitespace-nowrap text-right text-xs">
                {t.status === "confirmed" && <><button className="underline-offset-2 hover:underline" onClick={() => setStatus(t.id, "refunded")}>Refunded</button>{" · "}
                  <button className="underline-offset-2 hover:underline" onClick={() => setStatus(t.id, "cancelled")}>Cancelled</button></>}
                {t.status === "pending_confirmation" && <button className="underline-offset-2 hover:underline" onClick={() => setStatus(t.id, "confirmed")}>Confirm</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 text-xs text-muted">Only confirmed rows count as spending. Refunded and cancelled ones are kept for your records but excluded.</p>
    </State>
  );
}

export function RecurringSection() {
  const { data, error, reload } = usePolled<Recurring[]>("/screen/recurring");
  return (
    <State error={error} loading={!data} empty={data?.length === 0}>
      <div className="mt-6 grid gap-3 md:grid-cols-2">{data?.map((r) => <RecurringCard key={r.id} r={r} onDone={reload} review={false} />)}</div>
      <p className="mt-4 text-xs text-muted">Found in your confirmed payments: one payment is never recurring, two a standard interval apart are only “possible”,
        three or more at a steady interval are “likely”. Next dates come from your last payment plus the interval.</p>
    </State>
  );
}

export function ExpensesSection() {
  const [month, setMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const { data, error } = usePolled<Expenses>(`/screen/expenses?month=${month}`);
  const [cur, setCur] = useState<string | null>(null);
  const c = data ? (cur && data.currencies[cur] ? cur : data.primary_currency) : null;
  const m = data && c ? data.currencies[c] : null;
  return (
    <div className="mt-8">
      <div className="flex flex-wrap items-center gap-3">
        <label className="text-xs text-muted">Month <input type="month" className="field ml-1" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)} /></label>
        {data && Object.keys(data.currencies).length > 1 && (
          <label className="text-xs text-muted">Currency{" "}
            <select className="field ml-1" value={c ?? ""} onChange={(e) => setCur(e.target.value)}>{Object.keys(data.currencies).map((k) => <option key={k}>{k}</option>)}</select>
          </label>
        )}
      </div>
      <State error={error} loading={!m}>
        {m && c && (
          <div className="mt-8 space-y-10">
            <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-5">
              <Metric label="Total spending" value={money(m.total_spending, c)}
                note={m.change_vs_previous_pct === null ? "No spending last month to compare" : `${m.change_vs_previous_pct > 0 ? "+" : ""}${m.change_vs_previous_pct}% vs last month`} />
              <Metric label="Confirmed purchases" value={String(m.confirmed_purchases)} note={`${m.confirmed_count} confirmed payments in all`} />
              <Metric label="Average" value={money(m.average_transaction, c)} />
              <Metric label="Top category" value={m.top_category ?? "—"} />
              <Metric label="Top merchant" value={m.top_merchant ?? "—"} />
              <Metric label="Recurring / month" value={money(m.recurring_monthly_commitment, c)} note="forecast, not spending" />
              <Metric label="Upcoming (30 days)" value={money(m.upcoming_total, c)} note="forecast, not spending" />
              <Metric label="Active carts" value={money(m.cart_value, c)} note="not spending" />
              <Metric label="Wishlist" value={money(m.wishlist_value, c)} note="not spending" />
              <Metric label="Refunded" value={money(m.refunded_this_month, c)} note={`${m.pending_confirmation.count} waiting for you`} />
            </div>
            <div className="grid gap-10 lg:grid-cols-2">
              <section><h2 className="text-lg font-semibold">By category</h2><div className="mt-4">
                {m.by_category.length ? <LabelledBars rows={m.by_category.map((r) => ({ label: r.name, value: Number(r.total) }))} format={(v) => money(v, c)} /> : <p className="text-sm text-muted">No confirmed spending this month.</p>}
              </div></section>
              <section><h2 className="text-lg font-semibold">By merchant</h2><div className="mt-4">
                {m.by_merchant.length ? <LabelledBars rows={m.by_merchant.map((r) => ({ label: r.name, value: Number(r.total) }))} format={(v) => money(v, c)} /> : <p className="text-sm text-muted">No confirmed spending this month.</p>}
              </div></section>
            </div>
            <section><h2 className="text-lg font-semibold">Last six months</h2>
              <TrendLine data={m.history.map((h) => ({ month: h.month, total: Number(h.total) }))} x="month" y="total" name="Spending" money={c === "INR"} />
            </section>
            {!!m.daily.length && (
              <section><h2 className="text-lg font-semibold">Daily and weekly</h2>
                <div className="mt-3 grid gap-6 md:grid-cols-2 text-sm">
                  <ul className="divide-y divide-line">{m.daily.map((d) => <li key={d.date} className="flex justify-between py-2"><span>{d.date}</span><span className="num">{money(d.total, c)}</span></li>)}</ul>
                  <ul className="divide-y divide-line">{m.weekly.map((w) => <li key={w.week_start} className="flex justify-between py-2"><span>Week of {w.week_start}</span><span className="num">{money(w.total, c)}</span></li>)}</ul>
                </div>
              </section>
            )}
            {!!m.upcoming_payments.length && (
              <section><h2 className="text-lg font-semibold">Upcoming payments</h2>
                <ul className="mt-3 divide-y divide-line text-sm">{m.upcoming_payments.map((u) => <li key={u.name + u.date} className="flex justify-between py-2"><span>{u.date} · {u.name}</span><span className="num">{money(u.amount, c)}</span></li>)}</ul>
              </section>
            )}
            <p className="text-xs text-muted">Only confirmed payments count. Pending, cancelled and refunded payments, carts and wishlists are shown separately; currencies are never added together.</p>
          </div>
        )}
      </State>
    </div>
  );
}
