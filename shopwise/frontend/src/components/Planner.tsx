"use client";

import { motion } from "framer-motion";
import { useEffect, useMemo, useState } from "react";
import { api, inr, Plan, PlanItem, Prediction, Product } from "@/lib/api";
import { StaggerText } from "./ui";

const STATUS: Record<string, { label: string; color: string; icon: string }> = {
  within_budget: { label: "Within budget", color: "var(--ok)", icon: "✓" },
  approaching_limit: { label: "Approaching budget limit", color: "var(--warn)", icon: "!" },
  over_budget: { label: "Over budget", color: "var(--bad)", icon: "✕" },
  no_budget: { label: "Set a budget to track it", color: "var(--night-muted)", icon: "·" },
};

function statusOf(total: number, budget: number | null) {
  if (!budget) return "no_budget";
  if (total > budget) return "over_budget";
  if (total >= budget * 0.9) return "approaching_limit";
  return "within_budget";
}

function fromPrediction(p: Prediction): PlanItem[] {
  return p.items.filter((i) => i.included).map((i) => ({
    product_id: i.product.id, name: i.product.name, category_group: i.product.category.group,
    quantity: i.expected_quantity, unit_price: i.unit_price, price_is_estimate: i.price_source === "estimate", source: "predicted",
  }));
}

export default function Planner({ prediction }: { prediction: Prediction }) {
  const [items, setItems] = useState<PlanItem[]>(() => fromPrediction(prediction));
  const [budget, setBudget] = useState<string>("");
  const [limits, setLimits] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState<Plan | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [catalog, setCatalog] = useState<Product[]>([]);
  const [adding, setAdding] = useState("");
  const [manual, setManual] = useState({ name: "", price: "", qty: "1" });

  useEffect(() => {
    api<Product[]>("/products").then(setCatalog).catch(() => {});
    api<{ monthly_budget: string | null; category_limits: Record<string, string> }>("/budget/preferences").then((p) => {
      if (p.monthly_budget) setBudget(String(Number(p.monthly_budget)));
      setLimits(p.category_limits ?? {});
    });
    api<Plan | null>(`/plans/${prediction.month}`).then((plan) => {
      if (plan && plan.prediction_id === prediction.id) {
        setSaved(plan);
        setItems(plan.items);
        if (plan.budget) setBudget(String(Number(plan.budget)));
      } else {
        setItems(fromPrediction(prediction));
      }
    });
  }, [prediction]);

  const edit = (idx: number, patch: Partial<PlanItem>) => { setItems((xs) => xs.map((x, i) => (i === idx ? { ...x, ...patch } : x))); setDirty(true); };
  const remove = (idx: number) => { setItems((xs) => xs.filter((_, i) => i !== idx)); setDirty(true); };

  const total = items.reduce((a, i) => a + Number(i.unit_price || 0) * Number(i.quantity || 0), 0);
  const byGroup = useMemo(() => {
    const m: Record<string, number> = {};
    items.forEach((i) => (m[i.category_group] = (m[i.category_group] ?? 0) + Number(i.unit_price || 0) * Number(i.quantity || 0)));
    return m;
  }, [items]);
  const status = STATUS[statusOf(total, budget ? Number(budget) : null)];
  const budgetNum = budget ? Number(budget) : null;

  function addCatalog() {
    const p = catalog.find((c) => String(c.id) === adding);
    if (!p) return;
    setItems((xs) => [...xs, { product_id: p.id, name: p.name, category_group: p.category.group, quantity: 1, unit_price: p.price, price_is_estimate: false, source: "manual" }]);
    setAdding("");
    setDirty(true);
  }
  function addManual() {
    if (!manual.name.trim() || !manual.price) return;
    setItems((xs) => [...xs, { product_id: null, name: manual.name.trim(), category_group: "Other", quantity: Number(manual.qty) || 1, unit_price: manual.price, price_is_estimate: true, source: "manual" }]);
    setManual({ name: "", price: "", qty: "1" });
    setDirty(true);
  }
  async function save() {
    setBusy(true);
    try {
      await api("/budget/preferences", { method: "PUT", json: { monthly_budget: budget || null, category_limits: Object.fromEntries(Object.entries(limits).filter(([, v]) => v)) } });
      const plan = await api<Plan>("/plans", {
        method: "PUT",
        json: {
          month: prediction.month, prediction_id: prediction.id, budget: budget || null,
          items: items.map((i) => ({ product_id: i.product_id, name: i.name, category_group: i.category_group, quantity: Number(i.quantity), unit_price: String(i.unit_price), price_is_estimate: i.price_is_estimate, source: i.source })),
        },
      });
      setSaved(plan);
      setItems(plan.items);
      setDirty(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section id="plan" className="mx-auto max-w-6xl scroll-mt-32 px-4 py-24 sm:px-6">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-violet">05 · Your monthly shopping plan</p>
      <h2 className="display mt-3 text-6xl leading-none"><StaggerText text="Your next month, planned smarter." /></h2>
      <p className="mt-4 max-w-2xl text-night-muted">Edit quantities and prices, remove what you don’t need, add anything else. ShopWise never places an order for you.</p>

      <div className="mt-10 grid gap-6 lg:grid-cols-[1.5fr_1fr]">
        <div className="card overflow-x-auto">
          <table className="w-full min-w-[560px] text-sm">
            <thead className="text-left text-xs text-night-muted">
              <tr className="border-b border-chapter-border"><th className="px-5 py-3 font-medium">Item</th><th className="px-2 font-medium">Qty</th><th className="px-2 font-medium">Unit price (₹)</th><th className="px-2 text-right font-medium">Subtotal</th><th /></tr>
            </thead>
            <tbody>
              {items.map((it, idx) => (
                <motion.tr layout key={`${it.product_id ?? it.name}-${idx}`} className="border-b border-chapter-border/50">
                  <td className="px-5 py-2.5">
                    <p className="font-medium">{it.name}</p>
                    <p className="text-[11px] text-night-muted">{it.category_group} · {it.source === "predicted" ? "Predicted" : "Added by you"}{it.price_is_estimate ? " · price is an estimate" : ""}</p>
                  </td>
                  <td className="px-2"><input aria-label={`Quantity of ${it.name}`} type="number" min={0.5} step={0.5} className="field num w-20 !py-1" value={it.quantity}
                    onChange={(e) => edit(idx, { quantity: Number(e.target.value) })} /></td>
                  <td className="px-2"><input aria-label={`Unit price of ${it.name}`} type="number" min={0} step={1} className="field num w-24 !py-1" value={Number(it.unit_price)}
                    onChange={(e) => edit(idx, { unit_price: e.target.value, price_is_estimate: it.product_id ? it.price_is_estimate : true })} /></td>
                  <td className="num px-2 text-right">{inr(Number(it.unit_price || 0) * Number(it.quantity || 0))}</td>
                  <td className="px-3 text-right"><button className="text-xs text-night-muted underline" onClick={() => remove(idx)} aria-label={`Remove ${it.name}`}>Remove</button></td>
                </motion.tr>
              ))}
              {items.length === 0 && <tr><td colSpan={5} className="px-5 py-6 text-center text-night-muted">Your plan is empty.</td></tr>}
            </tbody>
          </table>
          <div className="grid gap-3 border-t border-chapter-border p-5 sm:grid-cols-2">
            <div className="flex gap-2">
              <select aria-label="Add a catalogue product" className="field min-w-0 flex-1" value={adding} onChange={(e) => setAdding(e.target.value)}>
                <option value="">Add a product…</option>
                {catalog.map((c) => <option key={c.id} value={c.id}>{c.name} · {inr(c.price)}</option>)}
              </select>
              <button className="btn btn-ghost !py-2" onClick={addCatalog} disabled={!adding}>Add</button>
            </div>
            <div className="flex gap-2">
              <input aria-label="Custom item name" className="field min-w-0 flex-1" placeholder="Other item" value={manual.name} onChange={(e) => setManual({ ...manual, name: e.target.value })} />
              <input aria-label="Custom item price" className="field num w-20" placeholder="₹" type="number" min={0} value={manual.price} onChange={(e) => setManual({ ...manual, price: e.target.value })} />
              <button className="btn btn-ghost !py-2" onClick={addManual}>Add</button>
            </div>
          </div>
        </div>

        <div className="space-y-4">
          <div className="card p-6">
            <label className="text-xs text-night-muted" htmlFor="budget">Monthly shopping budget (₹)</label>
            <input id="budget" type="number" min={0} className="field num mt-2 w-full !text-2xl" placeholder="e.g. 3000" value={budget}
              onChange={(e) => { setBudget(e.target.value); setDirty(true); }} />
            <div className="mt-5 flex items-end justify-between">
              <div>
                <p className="text-xs text-night-muted">Planned total</p>
                <p className="display num text-5xl">{inr(total)}</p>
              </div>
              <span className="chip !py-1.5" style={{ color: status.color, borderColor: status.color }} role="status">
                <span aria-hidden>{status.icon}</span> {status.label}
              </span>
            </div>
            {budgetNum ? (
              <div className="mt-4 h-2 overflow-hidden rounded-full bg-chapter-fill" aria-hidden>
                <motion.div className="h-full rounded-full" style={{ background: status.color }} animate={{ width: `${Math.min(100, (total / budgetNum) * 100)}%` }} />
              </div>
            ) : null}
          </div>
          <div className="card p-6">
            <p className="font-semibold">Category limits</p>
            <ul className="mt-3 space-y-3">
              {Object.entries(byGroup).map(([g, v]) => {
                const lim = limits[g] ? Number(limits[g]) : null;
                const s = STATUS[statusOf(v, lim)];
                return (
                  <li key={g} className="flex items-center gap-3 text-sm">
                    <span className="flex-1">{g}<span className="num block text-xs text-night-muted">{inr(v)} planned</span></span>
                    {lim ? <span className="text-xs" style={{ color: s.color }}>{s.icon} {s.label}</span> : null}
                    <input aria-label={`${g} limit`} type="number" min={0} placeholder="Limit" className="field num w-24 !py-1"
                      value={limits[g] ?? ""} onChange={(e) => { setLimits({ ...limits, [g]: e.target.value }); setDirty(true); }} />
                  </li>
                );
              })}
            </ul>
          </div>
          <button className="btn btn-primary w-full !py-3" onClick={save} disabled={busy || (!dirty && !!saved)}>
            {busy ? "Saving…" : saved && !dirty ? "Plan saved ✓" : "Save my monthly shopping plan"}
          </button>
          {saved && <p className="text-center text-xs text-night-muted">Saved {new Date(saved.saved_at).toLocaleString("en-IN")} · {inr(saved.total, 2)}</p>}
        </div>
      </div>
    </section>
  );
}
