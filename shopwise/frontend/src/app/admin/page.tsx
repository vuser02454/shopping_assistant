"use client";

import { CrossHeading, Split, SplitCell } from "@/components/Split";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { LabelledBars, TrendLine } from "@/components/charts";
import { Empty } from "@/components/ui";
import { api, inr } from "@/lib/api";

type Overview = {
  include_simulated: boolean;
  customers: { active_30d: number; simulated: number };
  most_explored: { group: string; events: number }[];
  popular_products: { name: string; units: number }[];
  purchase_trend: { week: string; orders: number; revenue: number }[];
  emerging_interests: { group: string; customers: number }[];
  recommendations: {
    generated: Record<string, number>;
    customers_served: Record<string, number>;
    local_engagement: Record<string, Record<string, { customers: number; events: number; value: number }>>;
    successful_categories: { group: string; engagements: number }[];
  };
  budget: { forecasts: number; average_predicted: number | null; recurring_categories: { group: string; forecasts: number }[]; accuracy: { evaluated: number; mean_accuracy: number | null; note: string | null } };
};

type VariantStats = { n: number; sum: number; sum_squares: number };
type Inference = { lift: number; ci_low: number; ci_high: number; chance_to_win: number } | null;
type Experiment = {
  configured: boolean;
  message?: string;
  error?: string;
  experiment?: { id: number; name: string; status: string; hypothesis: string; started_at: string | null };
  metrics?: { id: number; name: string; event: string; aggregation: string }[];
  results?: { payload?: { srm_p_value: number | null; metrics: { metric_id: number; variants: Record<string, VariantStats>; inference: Record<string, Inference> }[] }; computed_at?: string; updated_at?: string } | null;
  winner?: { decided: boolean; variant?: string; reason?: string; chance_to_win?: number; lift?: number };
  refresh_note?: string | null;
};

const VARIANT_NAME: Record<string, string> = { control: "A · Traditional", traditional: "A · Traditional", personalized: "B · AI-personalized" };

export default function AdminPage() {
  const [token, setToken] = useState("");
  const [data, setData] = useState<Overview | null>(null);
  const [exp, setExp] = useState<Experiment | null>(null);
  const [includeSim, setIncludeSim] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    // Restore the token from browser storage after mount (not available during prerender).
    // eslint-disable-next-line react-hooks/set-state-in-effect
    try { setToken(sessionStorage.getItem("sw.admin") ?? ""); } catch {}
  }, []);

  const load = useCallback(async () => {
    if (!token) return;
    try {
      setData(await api<Overview>(`/admin/overview?include_simulated=${includeSim}`, { admin: token }));
      setExp(await api<Experiment>("/experiment"));
      setError(null);
      try { sessionStorage.setItem("sw.admin", token); } catch {}
    } catch (e) {
      setError((e as Error).message);
      setData(null);
    }
  }, [token, includeSim]);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- fetches from the API, state is set after the response
  useEffect(() => { load(); }, [load]);

  async function refresh() {
    setRefreshing(true);
    try { setExp(await api<Experiment>("/admin/experiment/refresh", { method: "POST", admin: token })); } finally { setRefreshing(false); }
  }

  if (!data) {
    return (
      <main>
        <Split left="white" right="black" at={50} className="lg:min-h-[calc(100vh-4rem)] lg:content-center lg:py-20">
          <CrossHeading tone="white" className="px-4 pt-16 sm:px-10 lg:px-20 lg:pt-0">
            <h1 className="text-xs font-semibold uppercase tracking-[0.22em]">Admin analytics</h1>
            <p className="display mt-4 text-[clamp(2.9rem,6.6vw,7.5rem)] leading-[0.95]">Every figure measured. <em>Nothing estimated.</em></p>
          </CrossHeading>
          <SplitCell side="left" tone="white" className="px-4 pb-16 pt-8 sm:px-10 lg:px-20 lg:pb-0 lg:pt-12">
            <div className="w-full max-w-md">
              <p className="text-sm text-muted">Enter the ADMIN_TOKEN from backend/.env.local.</p>
              <form className="mt-4 flex gap-2" onSubmit={(e) => { e.preventDefault(); load(); }}>
                <input type="password" className="field flex-1" value={token} onChange={(e) => setToken(e.target.value)} aria-label="Admin token" />
                <button className="btn btn-primary">Open</button>
              </form>
              {error && <p className="mt-3 text-sm text-bad">{error}</p>}
            </div>
          </SplitCell>
          <SplitCell side="right" tone="black" className="hidden px-10 lg:block lg:px-20 lg:pt-12">
            <p className="max-w-sm text-sm leading-relaxed text-night-muted">Customer, recommendation and budget figures come from the ShopWise database; experiment results come from Flagsmith.</p>
          </SplitCell>
        </Split>
      </main>
    );
  }

  const gen = data.recommendations.generated;
  return (
    <>
    <Split left="white" right="black" at={60} className="lg:py-20">
      <CrossHeading tone="white" className="px-4 pt-14 sm:px-10 lg:pl-[max(2.5rem,calc((100vw-80rem)/2+1.5rem))] lg:pr-16 lg:pt-0">
        <h1 className="display text-[clamp(3.1rem,8vw,9rem)] leading-[0.92]">Admin <em>analytics.</em></h1>
      </CrossHeading>
      <SplitCell side="left" tone="white" className="px-4 pb-10 pt-6 sm:px-10 lg:pb-0 lg:pl-[max(2.5rem,calc((100vw-80rem)/2+1.5rem))] lg:pr-16 lg:pt-8">
        <p className="text-sm text-muted">All figures come from the ShopWise database and Flagsmith.</p>
      </SplitCell>
      <SplitCell side="right" tone="black" className="flex flex-col gap-6 px-4 py-10 sm:px-10 lg:py-0 lg:pl-12 lg:pr-[max(2.5rem,calc((100vw-80rem)/2+1.5rem))] lg:pt-8">
        <p className="display text-3xl leading-[1.05]">Every figure measured. <em>Nothing estimated.</em></p>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={includeSim} onChange={(e) => setIncludeSim(e.target.checked)} />
            Include simulated shoppers ({data.customers.simulated})
          </label>
          <button className="btn btn-ghost !py-2" onClick={load}>Reload</button>
          <Link href="/admin/labels" className="btn btn-ghost !py-2">Label recordings</Link>
        </div>
      </SplitCell>
    </Split>
    <main className="mx-auto max-w-7xl px-4 pb-24 pt-10 sm:px-6">
      {includeSim && data.customers.simulated > 0 && (
        <p className="mb-6 rounded-2xl bg-surface-2 px-4 py-3 text-sm text-ink">
          Includes {data.customers.simulated} simulated shoppers from scripts/simulate_traffic.py. They are not real customers.
        </p>
      )}

      <ExperimentPanel exp={exp} onRefresh={refresh} refreshing={refreshing} />
      <div className="mt-10"><BudgetExperimentPanel token={token} includeSim={includeSim} /></div>

      <h2 className="mt-14 text-xl font-semibold">Customer analytics</h2>
      <div className="mt-4 grid gap-4 md:grid-cols-4">
        <Stat label="Active customers (30 days)" value={data.customers.active_30d.toLocaleString("en-IN")} />
        <Stat label="Recommendations generated" value={Object.values(gen).reduce((a, b) => a + b, 0).toLocaleString("en-IN")} />
        <Stat label="Budget forecasts" value={String(data.budget.forecasts)} />
        <Stat label="Average predicted budget" value={data.budget.average_predicted != null ? inr(data.budget.average_predicted) : "—"} />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Panel title="Most explored categories">{data.most_explored.length ? <LabelledBars rows={data.most_explored.map((r) => ({ label: r.group, value: r.events }))} format={(v) => `${v.toLocaleString("en-IN")} events`} /> : <Empty>No data</Empty>}</Panel>
        <Panel title="Popular products (units sold on ShopWise)">{data.popular_products.length ? <LabelledBars rows={data.popular_products.map((r) => ({ label: r.name, value: r.units, color: "var(--accent)" }))} /> : <Empty>No purchases</Empty>}</Panel>
        <Panel title="Emerging interests (customers)">{data.emerging_interests.length ? <LabelledBars rows={data.emerging_interests.map((r) => ({ label: r.group, value: r.customers }))} /> : <Empty>None detected yet</Empty>}</Panel>
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Panel title="Customer purchase trend: orders per week">{data.purchase_trend.length ? <TrendLine data={data.purchase_trend} x="week" y="orders" name="Orders" /> : <Empty>No purchases</Empty>}</Panel>
        <Panel title="Revenue per week">{data.purchase_trend.length ? <TrendLine data={data.purchase_trend} x="week" y="revenue" name="Revenue" money /> : <Empty>No purchases</Empty>}</Panel>
      </div>

      <h2 className="mt-14 text-xl font-semibold">Recommendation analytics</h2>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Panel title="Recommendation engagement by variation (ShopWise copy of events sent to Flagsmith)">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted"><tr><th className="py-2">Variation</th><th className="text-right">Rec. lists</th><th className="text-right">Customers</th><th className="text-right">Clicked</th><th className="text-right">CTR</th><th className="text-right">Orders</th><th className="text-right">Avg order value</th></tr></thead>
            <tbody>
              {Object.keys(data.recommendations.customers_served).map((v) => {
                const served = data.recommendations.customers_served[v];
                const clicked = data.recommendations.local_engagement[v]?.recommendation_click?.customers ?? 0;
                const orders = data.recommendations.local_engagement[v]?.order_value;
                return (
                  <tr key={v} className="border-t border-line">
                    <td className="py-2">{VARIANT_NAME[v] ?? v}</td><td className="num text-right">{gen[v] ?? 0}</td><td className="num text-right">{served}</td>
                    <td className="num text-right">{clicked}</td><td className="num text-right">{served ? `${((clicked / served) * 100).toFixed(1)}%` : "—"}</td>
                    <td className="num text-right">{orders?.events ?? 0}</td><td className="num text-right">{orders?.events ? inr(orders.value / orders.events) : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-3 text-xs text-muted">Average order value = order revenue ÷ orders, from the same events sent to Flagsmith. CTR here = customers who clicked a recommendation ÷ customers served one. Opted-out customers appear under Traditional but are never enrolled in the experiment. Flagsmith’s results above are authoritative.</p>
        </Panel>
        <Panel title="Most successful recommended categories">{data.recommendations.successful_categories.length ? <LabelledBars rows={data.recommendations.successful_categories.map((r) => ({ label: r.group, value: r.engagements }))} format={(v) => `${v} clicks + carts`} /> : <Empty>No engagement yet</Empty>}</Panel>
      </div>

      <h2 className="mt-14 text-xl font-semibold">Budget prediction analytics</h2>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Panel title="Most frequently predicted recurring categories">{data.budget.recurring_categories.length ? <LabelledBars rows={data.budget.recurring_categories.map((r) => ({ label: r.group, value: r.forecasts }))} format={(v) => `${v} forecasts`} /> : <Empty>No forecasts</Empty>}</Panel>
        <Panel title="Prediction accuracy">
          {data.budget.accuracy.mean_accuracy != null ? (
            <p className="display text-5xl">{Math.round(data.budget.accuracy.mean_accuracy * 100)}% <span className="text-base text-muted">over {data.budget.accuracy.evaluated} finished months</span></p>
          ) : <p className="text-sm text-muted">{data.budget.accuracy.note}</p>}
        </Panel>
      </div>
    </main>
    </>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return <div className="card p-5"><p className="text-xs text-muted">{label}</p><p className="display num mt-1 text-4xl">{value}</p></div>;
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="card p-5"><h3 className="mb-4 text-sm font-semibold">{title}</h3>{children}</section>;
}

function pct(v: number) { return `${(v * 100).toFixed(1)}%`; }

function ExperimentPanel({ exp, onRefresh, refreshing }: { exp: Experiment | null; onRefresh: () => void; refreshing: boolean }) {
  if (!exp) return null;
  if (!exp.configured) return <Panel title="Flagsmith experiment"><p className="text-sm text-muted">{exp.message}</p></Panel>;
  if (exp.error) return <Panel title="Flagsmith experiment"><p className="text-sm text-bad">{exp.error}</p></Panel>;
  const payload = exp.results?.payload;
  const metrics = exp.metrics ?? [];
  const variants = payload ? Object.keys(payload.metrics[0]?.variants ?? {}) : [];
  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-line p-6">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted">Flagsmith Experimentation · active experiment</p>
          <h2 className="mt-1 text-2xl font-semibold">{exp.experiment?.name}</h2>
          <p className="mt-1 max-w-2xl text-sm text-ink-2">{exp.experiment?.hypothesis}</p>
        </div>
        <div className="text-right">
          <span className="chip" style={{ color: exp.experiment?.status === "running" ? "var(--ok)" : "var(--muted)" }}>● {exp.experiment?.status}</span>
          <div className="mt-2"><button className="btn btn-primary !py-2 text-xs" onClick={onRefresh} disabled={refreshing}>{refreshing ? "Asking Flagsmith…" : "Refresh results from Flagsmith"}</button></div>
          {exp.refresh_note && <p className="mt-1 text-xs text-warn">{exp.refresh_note}</p>}
        </div>
      </div>
      {!payload ? (
        <p className="p-6 text-sm text-muted">Flagsmith has not computed results yet. Generate traffic, wait for the SDK to flush (~10 s), then refresh.</p>
      ) : (
        <div className="p-6">
          <div className="mb-5 flex flex-wrap gap-6 text-sm">
            {variants.map((v) => <p key={v}><span className="text-muted">{VARIANT_NAME[v] ?? v} enrolled:</span> <b className="num">{payload.metrics[0].variants[v].n}</b></p>)}
            <p><span className="text-muted">Sample ratio check (SRM p):</span> <b className="num">{payload.srm_p_value?.toFixed(3) ?? "—"}</b></p>
            {exp.results?.updated_at && <p className="text-muted">Computed {new Date(exp.results.updated_at).toLocaleString("en-IN")}</p>}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead className="text-left text-xs text-muted">
                <tr><th className="py-2">Metric</th>{variants.map((v) => <th key={v} className="text-right">{VARIANT_NAME[v] ?? v}</th>)}<th className="text-right">Lift (B vs A)</th><th className="text-right">95% interval</th><th className="text-right">Chance to win</th></tr>
              </thead>
              <tbody>
                {payload.metrics.map((m, idx) => {
                  const meta = metrics.find((x) => x.id === m.metric_id);
                  const inf = Object.values(m.inference ?? {}).find(Boolean) ?? null;
                  return (
                    <tr key={m.metric_id} className="border-t border-line">
                      <td className="py-2.5">
                        {meta?.aggregation === "mean" ? "Order value per enrolled customer" : meta?.name?.replace("ShopWise · ", "") ?? m.metric_id}
                        {idx === 0 && <span className="chip ml-2">primary</span>}
                        {meta?.aggregation === "mean" && <span className="block text-[11px] text-muted">Flagsmith mean of order_value; customers without an order count as ₹0</span>}
                      </td>
                      {variants.map((v) => {
                        const s = m.variants[v];
                        const val = s && s.n ? s.sum / s.n : 0;
                        return <td key={v} className="num text-right">{meta?.aggregation === "occurrence" ? pct(val) : inr(val)}</td>;
                      })}
                      <td className="num text-right">{inf ? `${inf.lift >= 0 ? "+" : ""}${(inf.lift * 100).toFixed(1)}%` : "—"}</td>
                      <td className="num text-right">{inf ? `${(inf.ci_low * 100).toFixed(1)}% to ${(inf.ci_high * 100).toFixed(1)}%` : "—"}</td>
                      <td className="num text-right">{inf ? pct(inf.chance_to_win) : "not enough data"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="mt-5 rounded-2xl bg-surface-2 p-4 text-sm">
            {exp.winner?.decided ? (
              <p><b>Winning variation: {VARIANT_NAME[exp.winner.variant!] ?? exp.winner.variant}</b> · {pct(exp.winner.chance_to_win!)} chance to win, lift {(exp.winner.lift! * 100).toFixed(1)}% on product engagement (Flagsmith’s Bayesian inference).</p>
            ) : (
              <p className="text-muted">No winner declared: {exp.winner?.reason} A winner needs ≥95% chance to win with a 95% interval that excludes zero.</p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- experiment 2: Shopping vs Shopping + Budget Intelligence
type BudgetVariantStats = { participants: number; customers_recording: number; screen_detections: number; confirmed_screen_purchases: number;
  events: Record<string, number>; budget_adherence: { months: number; adhered: number; rate: number | null; ci95: number[] | null };
  correction_rate: number | null; purchase_false_positive_rate: number | null };
type BudgetExperiment = {
  experiment: string; primary_metric: string; note: string;
  populations: Record<string, Record<string, BudgetVariantStats>>;
  primary_decision_real_customers: { decided: boolean; reason?: string; difference?: number; p_value?: number };
  flagsmith: { configured: boolean; message?: string; error?: string; experiment?: { id: number; name: string; status: string; hypothesis: string };
    winner?: { decided: boolean; reason?: string; variant?: string } };
};
const B_VARIANT: Record<string, string> = { shopping: "A · Shopping", shopping_budget: "B · Shopping + Budget" };
const pctOrDash = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);

function BudgetExperimentPanel({ token, includeSim }: { token: string; includeSim: boolean }) {
  const [d, setD] = useState<BudgetExperiment | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!token) return;
    api<BudgetExperiment>(`/admin/budget-experiment?include_simulated=${includeSim}`, { admin: token }).then(setD).catch((e) => setErr(e.message));
  }, [token, includeSim]);
  if (err) return <Panel title="Shopping vs Budget Intelligence"><p className="text-sm">{err}</p></Panel>;
  if (!d) return null;
  const fs = d.flagsmith;
  const rows: [string, (v: BudgetVariantStats) => string][] = [
    ["Participants", (v) => String(v.participants)],
    ["Customers recording", (v) => String(v.customers_recording)],
    ["Screen detections", (v) => String(v.screen_detections)],
    ["Confirmed screen purchases", (v) => String(v.confirmed_screen_purchases)],
    ["Budget dashboard visits", (v) => String(v.events.budget_dashboard_view ?? 0)],
    ["Budget tips viewed / acted on", (v) => `${v.events.budget_tip_view ?? 0} / ${v.events.budget_tip_action ?? 0}`],
    ["Favourite / related clicks", (v) => `${v.events.favourite_click ?? 0} / ${v.events.related_click ?? 0}`],
    ["Budget adherence (primary)", (v) => v.budget_adherence.months ? `${pctOrDash(v.budget_adherence.rate)} of ${v.budget_adherence.months} customer-months${v.budget_adherence.ci95 ? ` (95% CI ${pctOrDash(v.budget_adherence.ci95[0])}–${pctOrDash(v.budget_adherence.ci95[1])})` : ""}` : "no closed months yet"],
    ["Customer correction rate", (v) => pctOrDash(v.correction_rate)],
    ["Purchase false-positive rate", (v) => pctOrDash(v.purchase_false_positive_rate)],
  ];
  return (
    <Panel title="Shopping vs Budget Intelligence (experiment 2)">
      <p className="text-sm">
        Flagsmith: {fs.configured ? (fs.error ?? `“${fs.experiment?.name}” · status ${fs.experiment?.status}`) : fs.message}
      </p>
      {fs.experiment?.status && fs.experiment.status !== "running" && (
        <p className="mt-1 text-xs text-muted">Not started: nobody is enrolled and every customer sees the full experience until it is reviewed and started.</p>
      )}
      <p className="mt-1 text-xs text-muted">Screen recording, detection and purchase confirmation are identical in both variants. Primary metric: {d.primary_metric}.</p>
      {Object.keys(d.populations).length === 0 ? <p className="mt-4 text-sm text-muted">No enrolled customers yet.</p> : Object.entries(d.populations).map(([pop, variants]) => (
        <div key={pop} className="mt-5 overflow-x-auto">
          <h3 className="text-sm font-semibold capitalize">{pop} customers</h3>
          <table className="mt-2 w-full min-w-[560px] text-sm">
            <thead><tr className="text-left text-[11px] uppercase tracking-wider text-muted"><th className="pb-2 font-medium">Metric</th>
              {Object.keys(variants).sort().map((v) => <th key={v} className="pb-2 text-right font-medium">{B_VARIANT[v] ?? v}</th>)}</tr></thead>
            <tbody>{rows.map(([label, f]) => (
              <tr key={label} className="border-t border-line"><td className="py-1.5">{label}</td>
                {Object.keys(variants).sort().map((v) => <td key={v} className="num py-1.5 text-right">{f(variants[v])}</td>)}</tr>
            ))}</tbody>
          </table>
        </div>
      ))}
      <p className="mt-4 text-sm">
        {d.primary_decision_real_customers.decided
          ? `Budget adherence differs between variants (difference ${pctOrDash(d.primary_decision_real_customers.difference)}, p = ${d.primary_decision_real_customers.p_value}).`
          : `No decision: ${d.primary_decision_real_customers.reason}`}
        {fs.winner && !fs.winner.decided ? ` Flagsmith: ${fs.winner.reason}` : ""}
      </p>
      <p className="mt-1 text-xs text-muted">{d.note}</p>
    </Panel>
  );
}
