"use client";

// Budget dashboard over GET /budget/intelligence. Every figure comes from the backend (deterministic, Decimal); this
// file only lays it out. Actual (confirmed), planned (yours) and predicted (estimates) are always labelled and drawn
// differently: actual = solid, predicted = outlined / dashed, planned = a line or an input.
import { useCallback, useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useShop } from "@/components/ShopProvider";
import { api, inr, type BudgetIntelligence, type BudgetTip, type BudgetUpcoming, type ScenarioResult } from "@/lib/api";
import { trackBudgetEvent } from "@/lib/experiment";

const NA = "Not available";
const METHOD: Record<string, string> = {
  mean_3: "3-month average", weighted_moving_average: "weighted moving average", exponential_smoothing: "exponential smoothing",
  last_month: "last month",
};
const COVERAGE: Record<string, string> = { full: "", partial: "partial month", in_progress: "so far", not_tracked: "not tracked" };

function useMoney(cur: string) {
  return useCallback((v: string | number | null | undefined) => {
    if (v == null || v === "") return NA;
    return cur === "INR" ? inr(v, Number(v) % 1 ? 2 : 0) : `${cur} ${v}`;
  }, [cur]);
}

function Section({ title, kicker, children, aside }: { title: string; kicker?: string; children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <section className="border-t border-line pt-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          {kicker && <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">{kicker}</p>}
          <h2 className="display mt-1 text-3xl">{title}</h2>
        </div>
        {aside}
      </div>
      <div className="mt-5">{children}</div>
    </section>
  );
}

function Stat({ label, value, note, kind }: { label: string; value: string; note?: string; kind: "actual" | "planned" | "predicted" }) {
  return (
    <div className="border-t border-line pt-3">
      <p className="text-[11px] uppercase tracking-[0.14em] text-muted">{label} <span className="normal-case tracking-normal">· {kind}</span></p>
      <p className={`num mt-1 text-3xl font-semibold ${kind === "predicted" ? "italic" : ""}`}>{value}</p>
      {note && <p className="mt-0.5 text-xs text-muted">{note}</p>}
    </div>
  );
}

export default function BudgetDashboard() {
  const { customer } = useShop();
  const [d, setD] = useState<BudgetIntelligence | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => api<BudgetIntelligence>("/budget/intelligence").then((x) => { setD(x); setError(null); }).catch((e) => setError(e.message)), []);
  useEffect(() => { if (customer) load(); }, [customer, load]);
  useEffect(() => { if (customer) trackBudgetEvent("budget_dashboard_view"); }, [customer]);
  if (error) return <p className="mt-8 text-sm" role="alert">Couldn’t load your budget: {error}</p>;
  if (!d) return <p className="mt-8 text-sm text-muted">Loading your budget…</p>;
  return <Dashboard d={d} onChange={setD} reload={load} />;
}

function Dashboard({ d, onChange, reload }: { d: BudgetIntelligence; onChange: (d: BudgetIntelligence) => void; reload: () => void }) {
  const m = useMoney(d.currency);
  const t = d.monitor.total;
  const pr = d.predicted;
  return (
    <div className="mt-8 space-y-12">
      {/* A. overview: the five questions */}
      <section aria-label="This month">
        <div className="grid grid-cols-2 gap-x-6 gap-y-2 md:grid-cols-5">
          <Stat kind="actual" label="Spent this month" value={m(d.actual.this_month)} note="confirmed transactions only" />
          <Stat kind="planned" label="Monthly budget" value={m(d.planned.monthly_budget)} note={d.planned.savings_target && Number(d.planned.savings_target) ? `savings target ${m(d.planned.savings_target)}` : "set it below"} />
          <Stat kind="planned" label="Remaining" value={t ? m(t.remaining) : NA} note={t ? `${t.utilization_pct}% used` : undefined} />
          <Stat kind="predicted" label="Month-end estimate" value={m(pr.projected_month_end)} note={`day ${d.monitor.elapsed_days} of ${d.monitor.days_in_month}`} />
          <Stat kind="predicted" label="Next month forecast" value={m(pr.next_month)}
            note={pr.method ? `${METHOD[pr.method]} · ${Math.round(pr.confidence * 100)}% confidence` : "not enough history"} />
        </div>
        <p className="mt-4 max-w-3xl text-xs text-muted">
          {d.history.coverage.note ?? `Based on ${d.history.coverage.full_months} complete months since ${d.history.coverage.tracking_start ?? "—"}.`} {pr.reason}
          {pr.one_off_excluded ? ` ${pr.one_off_excluded} large one-off purchase${pr.one_off_excluded === 1 ? " is" : "s are"} counted as spending but left out of the forecast.` : ""}
          {d.other_currencies.length ? ` Figures are in ${d.currency}; ${d.other_currencies.join(", ")} spending is kept separate.` : ""}
        </p>
      </section>

      <Tips d={d} m={m} />
      <Health d={d} m={m} reload={reload} />
      <Trend d={d} m={m} />
      <YearToDate d={d} m={m} />
      <Breakdown d={d} m={m} />
      <div id="plan" className="scroll-mt-24"><Plan d={d} m={m} onChange={onChange} /></div>
      <Upcoming d={d} m={m} reload={reload} />
      <Simulator d={d} m={m} reload={reload} />
      <Analysis d={d} m={m} />
      <Transactions d={d} m={m} onChange={onChange} />
    </div>
  );
}

type M = (v: string | number | null | undefined) => string;

// ---------------------------------------------------------------- D. health
function Health({ d, m, reload }: { d: BudgetIntelligence; m: M; reload: () => void }) {
  const alerts = d.monitor.alerts;
  async function dismiss(keys: string[]) {
    await api("/budget/alerts/ack", { method: "POST", json: { keys } });
    reload();
  }
  return (
    <Section kicker="Budget health" title="Where you stand"
      aside={alerts.length > 1 ? <button className="btn btn-ghost !py-1.5 text-xs" onClick={() => dismiss(alerts.map((a) => a.key))}>Dismiss all</button> : undefined}>
      {!d.planned.monthly_budget && <p className="text-sm text-muted">Set a monthly budget in “Your plan” to see utilisation and alerts.</p>}
      {d.monitor.total && (
        <div className="max-w-2xl">
          <div className="flex justify-between text-xs"><span>{m(d.monitor.total.actual)} spent</span><span>{m(d.monitor.total.budget)} budget</span></div>
          <div className="mt-1.5 h-2.5 overflow-hidden rounded-full bg-track" role="meter" aria-valuemin={0} aria-valuemax={100}
            aria-valuenow={Math.min(100, d.monitor.total.utilization_pct)} aria-label="Budget used">
            <div className="h-full rounded-full bg-ink" style={{ width: `${Math.min(100, d.monitor.total.utilization_pct)}%` }} />
          </div>
          {Number(d.monitor.total.overspent) > 0 && <p className="mt-2 text-sm font-semibold">Over budget by {m(d.monitor.total.overspent)}.</p>}
        </div>
      )}
      <ul className="mt-5 space-y-2">
        {alerts.length === 0 && d.planned.monthly_budget && <li className="text-sm text-muted">No alerts right now.</li>}
        {alerts.map((a) => (
          <li key={a.key} className="card flex items-center justify-between gap-3 px-4 py-3 text-sm">
            <span><span aria-hidden>{a.level === "danger" ? "▲ " : a.level === "warning" ? "● " : "○ "}</span>{a.text}</span>
            <button className="shrink-0 text-xs underline" onClick={() => dismiss([a.key])}>Dismiss</button>
          </li>
        ))}
      </ul>
    </Section>
  );
}

// ---------------------------------------------------------------- C. trend
function Trend({ d, m }: { d: BudgetIntelligence; m: M }) {
  const rows = useMemo(() => {
    const out = d.history.series.filter((s) => s.coverage !== "not_tracked").map((s) => ({
      label: new Date(s.month + "-01").toLocaleDateString("en-IN", { month: "short" }) + (COVERAGE[s.coverage] ? "*" : ""),
      actual: Number(s.total ?? 0), forecast: 0 as number,
    }));
    if (d.predicted.next_month) {
      const next = new Date(d.today); next.setDate(1); next.setMonth(next.getMonth() + 1);
      out.push({ label: next.toLocaleDateString("en-IN", { month: "short" }), actual: 0, forecast: Number(d.predicted.next_month) });
    }
    return out;
  }, [d]);
  const budget = d.planned.monthly_budget ? Number(d.planned.monthly_budget) : null;
  return (
    <Section kicker="Spending trend" title="Month by month">
      {rows.length === 0 ? <p className="text-sm text-muted">No confirmed spending yet.</p> : (
        <div className="card p-4">
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid vertical={false} strokeOpacity={0.12} />
              <XAxis dataKey="label" tick={{ fontSize: 11, fill: "currentColor" }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fontSize: 11, fill: "currentColor" }} axisLine={false} tickLine={false} width={64} tickFormatter={(v) => m(v)} />
              <Tooltip cursor={{ fillOpacity: 0.06 }} formatter={(v, n) => [m(Number(v)), n === "actual" ? "Actual (confirmed)" : "Forecast (estimate)"]}
                contentStyle={{ background: "var(--surface-raised)", border: "1px solid var(--line)", borderRadius: 12, color: "var(--ink)" }} />
              {budget && <ReferenceLine y={budget} stroke="currentColor" strokeDasharray="2 4" label={{ value: "budget", fill: "currentColor", fontSize: 11, position: "insideTopRight" }} />}
              <Bar dataKey="actual" name="actual" fill="var(--ink)" radius={[4, 4, 0, 0]} maxBarSize={30} />
              <Bar dataKey="forecast" name="forecast" fill="transparent" stroke="var(--ink)" strokeDasharray="4 3" radius={[4, 4, 0, 0]} maxBarSize={30} />
            </BarChart>
          </ResponsiveContainer>
          <p className="mt-2 text-xs text-muted">Solid: confirmed spending · dashed outline: forecast · * partial or current month · dotted line: your budget.</p>
        </div>
      )}
      <dl className="mt-5 grid grid-cols-2 gap-x-6 sm:grid-cols-4">
        {(["1", "3", "6", "12"] as const).map((n) => {
          const w = d.history.windows[n];
          return (
            <div key={n} className="border-t border-line py-3">
              <dt className="text-[11px] uppercase tracking-wider text-muted">Last {n} month{n === "1" ? "" : "s"}</dt>
              <dd className="num mt-1 text-lg">{w?.available ? m(w.average) : NA}</dd>
              <dd className="text-xs text-muted">{w?.available ? (n === "1" ? "spent" : `average · median ${m(w.median)}`) : `${w?.full_months ?? 0} complete months so far`}</dd>
            </div>
          );
        })}
      </dl>
    </Section>
  );
}

// ---------------------------------------------------------------- B. category breakdown (CBS)
function Breakdown({ d, m }: { d: BudgetIntelligence; m: M }) {
  const cats = d.monitor.categories.length ? d.monitor.categories : [];
  return (
    <Section kicker="Cost breakdown" title="Where your money goes">
      <div className="grid gap-8 lg:grid-cols-2">
        <div>
          <h3 className="text-sm font-semibold">This month · actual vs allocation</h3>
          {cats.length === 0 && <p className="mt-2 text-sm text-muted">No spending or allocations this month yet.</p>}
          <ul className="mt-3 space-y-3">
            {cats.map((c) => (
              <li key={c.category}>
                <div className="flex justify-between text-sm"><span>{c.category}</span>
                  <span className="num">{m(c.actual)}{c.allocated ? ` of ${m(c.allocated)}` : ""}</span></div>
                <div className="mt-1 h-2 overflow-hidden rounded-full bg-track">
                  <div className="h-full rounded-full bg-ink" style={{ width: `${c.utilization_pct == null ? 0 : Math.min(100, c.utilization_pct)}%` }} />
                </div>
                <p className="mt-0.5 text-[11px] text-muted">{c.utilization_pct == null ? "no allocation" : `${c.utilization_pct}% used · ${Number(c.remaining) >= 0 ? `${m(c.remaining)} left` : `${m(Math.abs(Number(c.remaining)))} over`}`}</p>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3 className="text-sm font-semibold">Complete months · share of spending</h3>
          {d.history.categories.length === 0 ? <p className="mt-2 text-sm text-muted">{NA}</p> : (
            <table className="mt-3 w-full text-sm">
              <thead><tr className="text-left text-[11px] uppercase tracking-wider text-muted"><th className="pb-2 font-medium">Category</th><th className="pb-2 font-medium">Need</th><th className="pb-2 text-right font-medium">Spent</th><th className="pb-2 text-right font-medium">Share</th></tr></thead>
              <tbody>{d.history.categories.map((c) => (
                <tr key={c.category} className="border-t border-line"><td className="py-2">{c.category}</td><td className="py-2 text-muted">{c.need}</td>
                  <td className="num py-2 text-right">{m(c.total)}</td><td className="num py-2 text-right">{c.share_pct ?? "—"}%</td></tr>
              ))}</tbody>
            </table>
          )}
          <p className="mt-2 text-[11px] text-muted">Share = category spending ÷ total spending × 100, over complete months only.</p>
        </div>
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------- G. plan: budget, savings, allocations
function Plan({ d, m, onChange }: { d: BudgetIntelligence; m: M; onChange: (d: BudgetIntelligence) => void }) {
  const [budget, setBudget] = useState(d.planned.monthly_budget ?? "");
  const [savings, setSavings] = useState(d.planned.savings_target ?? "");
  const [thresholds, setThresholds] = useState(d.planned.alert_thresholds.join(", "));
  const [alloc, setAlloc] = useState<Record<string, string>>(d.planned.allocations);
  const [msg, setMsg] = useState<string | null>(null);
  async function save(body: Record<string, unknown>, done: string) {
    try {
      const next = await api<BudgetIntelligence>("/budget/settings", { method: "PUT", json: body });
      onChange(next); setAlloc(next.planned.allocations); setMsg(done);
    } catch (e) { setMsg((e as Error).message); }
  }
  const sug = d.allocation_suggestion;
  const allocTotal = Object.values(alloc).reduce((a, v) => a + (Number(v) || 0), 0);
  return (
    <Section kicker="Your plan" title="How to split your budget">
      <form className="grid max-w-3xl gap-4 sm:grid-cols-3" onSubmit={(e) => {
        e.preventDefault();
        save({ monthly_budget: budget || null, savings_target: savings || null,
               alert_thresholds: thresholds.split(",").map((x) => Number(x.trim())).filter((x) => x > 0) }, "Saved.");
      }}>
        <label className="text-sm">Monthly budget ({d.currency})<input className="field mt-1 w-full" inputMode="decimal" value={budget} onChange={(e) => setBudget(e.target.value.replace(/[^\d.]/g, ""))} /></label>
        <label className="text-sm">Savings target<input className="field mt-1 w-full" inputMode="decimal" value={savings} onChange={(e) => setSavings(e.target.value.replace(/[^\d.]/g, ""))} /></label>
        <label className="text-sm">Alert at (% used)<input className="field mt-1 w-full" value={thresholds} onChange={(e) => setThresholds(e.target.value)} /></label>
        <div className="sm:col-span-3"><button className="btn btn-primary">Save plan</button>{msg && <span className="ml-3 text-xs" role="status">{msg}</span>}</div>
      </form>

      {sug && (
        <div className="mt-8">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <h3 className="text-sm font-semibold">Suggested allocation <span className="font-normal text-muted">· from your forecast, editable</span></h3>
            <button className="btn btn-ghost !py-1.5 text-xs" onClick={() => save({ allocations: Object.fromEntries(sug.allocations.map((a) => [a.category, a.suggested])) }, "Suggestions accepted as your allocations.")}>
              Accept all suggestions
            </button>
          </div>
          {sug.insufficient && <p className="mt-2 text-sm font-semibold" role="alert">The budget is short by {m(sug.shortfall)} for your usual spending.</p>}
          {sug.notes.map((n) => <p key={n} className="mt-1 text-xs text-muted">{n}</p>)}
          <table className="mt-3 w-full max-w-4xl text-sm">
            <thead><tr className="text-left text-[11px] uppercase tracking-wider text-muted"><th className="pb-2 font-medium">Category</th><th className="pb-2 font-medium">Why</th><th className="pb-2 text-right font-medium">Suggested</th><th className="pb-2 pl-4 font-medium">Your allocation</th></tr></thead>
            <tbody>
              {sug.allocations.map((a) => (
                <tr key={a.category} className="border-t border-line align-top">
                  <td className="py-2">{a.category}<p className="text-[11px] text-muted">{a.need}</p></td>
                  <td className="py-2 text-xs text-muted">{a.suggested === a.forecast
                    ? `Your forecast ${a.category.toLowerCase()} spending is ${m(a.forecast)} a month`
                    : `Forecast ${m(a.forecast)}, reduced to fit the budget`}</td>
                  <td className="num py-2 text-right">{m(a.suggested)}</td>
                  <td className="py-2 pl-4"><input aria-label={`${a.category} allocation`} className="field w-28 !py-1" inputMode="decimal" value={alloc[a.category] ?? ""}
                    onChange={(e) => setAlloc({ ...alloc, [a.category]: e.target.value.replace(/[^\d.]/g, "") })} /></td>
                </tr>
              ))}
              <tr className="border-t border-line text-xs text-muted"><td className="py-2">Savings</td><td /><td className="num py-2 text-right">{m(sug.savings)}</td><td /></tr>
              <tr className="text-xs text-muted"><td className="py-1">Unallocated</td><td /><td className="num py-1 text-right">{m(sug.unallocated)}</td><td /></tr>
            </tbody>
          </table>
          <div className="mt-3 flex items-center gap-3">
            <button className="btn btn-primary !py-2" onClick={() => save({ allocations: Object.fromEntries(Object.entries(alloc).filter(([, v]) => v !== "")) }, "Allocations saved.")}>Save my allocations</button>
            <span className={`text-xs ${budget && allocTotal + (Number(savings) || 0) > Number(budget) ? "font-semibold" : "text-muted"}`}>
              Allocated {m(allocTotal)} + savings {m(Number(savings) || 0)} of {m(budget || null)}
              {budget && allocTotal + (Number(savings) || 0) > Number(budget) ? " · more than the budget" : ""}
            </span>
          </div>
        </div>
      )}
    </Section>
  );
}

// ---------------------------------------------------------------- E. upcoming estimated expenses
function Upcoming({ d, m, reload }: { d: BudgetIntelligence; m: M; reload: () => void }) {
  const [edit, setEdit] = useState<Record<string, string>>({});
  async function decide(u: BudgetUpcoming, decision: "accepted" | "dismissed" | "reset") {
    await api("/budget/estimates", { method: "POST", json: { key: u.key, decision, amount: decision === "accepted" ? (edit[u.key] || u.amount) : null } });
    reload();
  }
  const shown = d.upcoming.filter((u) => u.decision?.decision !== "dismissed");
  const planned = d.upcoming.filter((u) => u.decision?.decision === "accepted").reduce((a, u) => a + Number(u.decision?.amount ?? u.amount), 0);
  return (
    <Section kicker="Predicted · not spent" title="Upcoming estimated expenses" aside={planned ? <span className="text-xs text-muted">Accepted into your plan: {m(planned)}</span> : undefined}>
      {shown.length === 0 ? <p className="text-sm text-muted">No upcoming expenses can be estimated from your history yet.</p> : (
        <ul className="space-y-2">
          {shown.map((u) => (
            <li key={u.key} className="card flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div className="min-w-0">
                <p className="text-sm font-semibold">{u.name}</p>
                <p className="text-xs text-muted">{new Date(u.date).toLocaleDateString()} · {u.status} · {Math.round(u.confidence * 100)}% confidence
                  {u.kind === "replenishment" && u.quantity ? ` · qty ${u.quantity}` : ""}{u.monthly_equivalent ? ` · ${m(u.monthly_equivalent)}/month` : ""}</p>
              </div>
              <div className="flex items-center gap-2">
                <span className="num text-sm italic">{m(u.decision?.amount ?? u.amount)}</span>
                {u.decision?.decision === "accepted" ? (
                  <><span className="chip">In your plan</span><button className="text-xs underline" onClick={() => decide(u, "reset")}>Undo</button></>
                ) : (
                  <>
                    <input aria-label={`Amount for ${u.name}`} className="field w-24 !py-1 text-xs" placeholder={u.amount} value={edit[u.key] ?? ""}
                      onChange={(e) => setEdit({ ...edit, [u.key]: e.target.value.replace(/[^\d.]/g, "") })} />
                    <button className="btn btn-ghost !px-3 !py-1 text-xs" onClick={() => decide(u, "accepted")}>Accept</button>
                    <button className="text-xs underline" onClick={() => decide(u, "dismissed")}>Dismiss</button>
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-2 text-xs text-muted">Estimates from your repeat purchases and recurring payments. They are never added to actual spending.</p>
    </Section>
  );
}

// ---------------------------------------------------------------- what-if simulator
function Simulator({ d, m, reload }: { d: BudgetIntelligence; m: M; reload: () => void }) {
  const cats = Object.keys(d.predicted.by_category);
  const [budget, setBudget] = useState("");
  const [savings, setSavings] = useState("");
  const [change, setChange] = useState<Record<string, string>>({});
  const [price, setPrice] = useState("");
  const [res, setRes] = useState<ScenarioResult | null>(null);
  const [name, setName] = useState("");
  const body = () => ({
    monthly_budget: budget || null, savings_target: savings || null,
    category_change_pct: Object.fromEntries(Object.entries(change).filter(([, v]) => v !== "" && v !== "-").map(([k, v]) => [k, Number(v)])),
    price_change_pct: price ? { "*": Number(price) } : {},
  });
  async function run(save = false) {
    trackBudgetEvent("budget_simulation");
    setRes(await api<ScenarioResult>("/budget/scenario", { method: "POST", json: { ...body(), save_as: save ? name || "Scenario" : null } }));
    if (save) reload();
  }
  if (!cats.length) return null;
  return (
    <Section kicker="What if" title="Try a scenario">
      <div className="grid gap-6 lg:grid-cols-[1fr_1.2fr]">
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <label className="text-sm">Budget<input className="field mt-1 w-full" inputMode="decimal" placeholder={d.planned.monthly_budget ?? "—"} value={budget} onChange={(e) => setBudget(e.target.value.replace(/[^\d.]/g, ""))} /></label>
            <label className="text-sm">Savings target<input className="field mt-1 w-full" inputMode="decimal" placeholder={d.planned.savings_target ?? "0"} value={savings} onChange={(e) => setSavings(e.target.value.replace(/[^\d.]/g, ""))} /></label>
          </div>
          <label className="block text-sm">All prices change by (%)<input className="field mt-1 w-full" inputMode="numeric" placeholder="e.g. 5" value={price} onChange={(e) => setPrice(e.target.value.replace(/[^\d.-]/g, ""))} /></label>
          <p className="text-xs text-muted">Spend more or less per category (%, e.g. −15):</p>
          <div className="grid grid-cols-2 gap-2">
            {cats.map((c) => (
              <label key={c} className="text-xs">{c}<input className="field mt-1 w-full !py-1" inputMode="numeric" placeholder="0" value={change[c] ?? ""}
                onChange={(e) => setChange({ ...change, [c]: e.target.value.replace(/[^\d.-]/g, "") })} /></label>
            ))}
          </div>
          <button className="btn btn-primary" onClick={() => run()}>Calculate</button>
        </div>
        <div>
          {!res ? <p className="text-sm text-muted">Results appear here. Nothing changes in your records.</p> : (
            <div className="card card-major p-5">
              <dl className="grid grid-cols-3 gap-4">
                <div><dt className="text-[11px] uppercase tracking-wider text-muted">Now</dt><dd className="num text-xl">{m(res.current.projected_spending)}</dd></div>
                <div><dt className="text-[11px] uppercase tracking-wider text-muted">Scenario</dt><dd className="num text-xl italic">{m(res.scenario.projected_spending)}</dd></div>
                <div><dt className="text-[11px] uppercase tracking-wider text-muted">Change</dt><dd className="num text-xl">{Number(res.expected_change) <= 0 ? "−" : "+"}{m(Math.abs(Number(res.expected_change)))}</dd></div>
              </dl>
              {res.fits_budget != null && <p className="mt-3 text-sm">{res.fits_budget ? `Fits the budget with ${m(res.headroom)} to spare.` : `Doesn’t fit: ${m(Math.abs(Number(res.headroom)))} over after savings.`}</p>}
              <table className="mt-3 w-full text-xs"><tbody>
                {res.categories.map((c) => <tr key={c.category} className="border-t border-line"><td className="py-1.5">{c.category}</td><td className="num py-1.5 text-right">{m(c.current)}</td><td className="num py-1.5 text-right italic">{m(c.scenario)}</td></tr>)}
              </tbody></table>
              <div className="mt-4 flex gap-2">
                <input className="field flex-1 !py-1.5 text-sm" placeholder="Name this scenario" value={name} onChange={(e) => setName(e.target.value)} aria-label="Scenario name" />
                <button className="btn btn-ghost !py-1.5 text-xs" onClick={() => run(true)}>Save scenario</button>
              </div>
            </div>
          )}
          {d.saved_scenarios.length > 0 && <p className="mt-3 text-xs text-muted">Saved: {d.saved_scenarios.map((s) => s.name).join(", ")}</p>}
        </div>
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------- F. insights, prices, needs vs wants, forecast accuracy
function Analysis({ d, m }: { d: BudgetIntelligence; m: M }) {
  const [ins, setIns] = useState<{ insights: { text: string }[]; source: string; note?: string } | null>(null);
  useEffect(() => { api<{ insights: { text: string }[]; source: string; note?: string }>("/budget/insights").then(setIns).catch(() => setIns(null)); }, [d]);
  const nw = d.needs_vs_wants as Record<string, { total: string; share_pct: number | null } | string | null>;
  const split = ["essential", "discretionary", "uncertain"].filter((k) => nw[k] && typeof nw[k] === "object") as ("essential" | "discretionary" | "uncertain")[];
  const prices = d.price_intelligence.filter((p) => p.change_pct != null);
  return (
    <Section kicker="Insights" title="What the numbers say">
      <div className="grid gap-8 lg:grid-cols-2">
        <div>
          <h3 className="text-sm font-semibold">Explained <span className="font-normal text-muted">· {ins?.source === "gemini" ? "worded by Gemini, numbers checked against the calculation" : "from the calculation"}</span></h3>
          <ul className="mt-3 space-y-2 text-sm">
            {!ins && <li className="text-muted">Loading…</li>}
            {ins?.insights.length === 0 && <li className="text-muted">{ins.note ?? NA}</li>}
            {ins?.insights.map((i, k) => <li key={k} className="border-l-2 border-line-strong pl-3">{i.text}</li>)}
          </ul>
          <h3 className="mt-8 text-sm font-semibold">Needs vs wants {nw.month ? <span className="font-normal text-muted">· {String(nw.month)}</span> : null}</h3>
          {split.length === 0 ? <p className="mt-2 text-sm text-muted">{NA}</p> : (
            <dl className="mt-2 grid grid-cols-3 gap-4">
              {split.map((k) => { const v = nw[k] as { total: string; share_pct: number | null }; return (
                <div key={k} className="border-t border-line pt-2"><dt className="text-[11px] uppercase tracking-wider text-muted">{k}</dt>
                  <dd className="num text-xl">{v.share_pct ?? "—"}%</dd><dd className="text-xs text-muted">{m(v.total)}</dd></div>); })}
            </dl>
          )}
          <p className="mt-2 text-[11px] text-muted">“Uncertain” covers categories that can be either (clothing, wellness, subscriptions); correct any purchase below.</p>
        </div>
        <div>
          <h3 className="text-sm font-semibold">Price changes <span className="font-normal text-muted">· what you paid, same product only</span></h3>
          {prices.length === 0 ? <p className="mt-2 text-sm text-muted">Needs at least two purchases of the same product.</p> : (
            <table className="mt-3 w-full text-sm"><tbody>
              {prices.slice(0, 6).map((p) => (
                <tr key={p.product_id} className="border-t border-line">
                  <td className="py-2">{p.name}<p className="text-[11px] text-muted">{p.purchases} purchases · avg {m(p.average_price)}{p.observed_price ? ` · seen on screen ${m(p.observed_price.price)}` : ""}</p></td>
                  <td className="num py-2 text-right">{m(p.previous_price)} → {m(p.latest_price)}</td>
                  <td className="num py-2 pl-3 text-right">{(p.change_pct ?? 0) > 0 ? "+" : ""}{p.change_pct}%{p.significant ? " ·" : ""}</td>
                </tr>
              ))}
            </tbody></table>
          )}
          <h3 className="mt-8 text-sm font-semibold">Forecast accuracy <span className="font-normal text-muted">· backtest on your complete months</span></h3>
          <table className="mt-3 w-full text-xs">
            <thead><tr className="text-left text-[11px] uppercase tracking-wider text-muted"><th className="pb-1 font-medium">Method</th><th className="pb-1 text-right font-medium">Months</th><th className="pb-1 text-right font-medium">MAE</th><th className="pb-1 text-right font-medium">RMSE</th><th className="pb-1 text-right font-medium">WAPE</th></tr></thead>
            <tbody>{Object.entries(d.performance.models).map(([k, v]) => (
              <tr key={k} className={`border-t border-line ${k === d.performance.method ? "font-semibold" : ""}`}>
                <td className="py-1.5">{METHOD[k]}{k === d.performance.method ? " (used)" : ""}</td><td className="num py-1.5 text-right">{v.points}</td>
                <td className="num py-1.5 text-right">{v.mae != null ? m(v.mae) : "—"}</td><td className="num py-1.5 text-right">{v.rmse != null ? m(v.rmse) : "—"}</td>
                <td className="num py-1.5 text-right">{v.wape_pct != null ? `${v.wape_pct}%` : "—"}</td>
              </tr>))}</tbody>
          </table>
          <p className="mt-2 text-[11px] text-muted">{d.performance.note}</p>
        </div>
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------- transactions with category correction
function Transactions({ d, m, onChange }: { d: BudgetIntelligence; m: M; onChange: (d: BudgetIntelligence) => void }) {
  async function setCat(key: string, category: string) {
    onChange(await api<BudgetIntelligence>("/budget/categories", { method: "PUT", json: { key, category } }));
  }
  return (
    <Section kicker="Actual · confirmed" title="Recent spending">
      {d.transactions.length === 0 ? <p className="text-sm text-muted">No confirmed transactions yet.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-sm">
            <thead><tr className="text-left text-[11px] uppercase tracking-wider text-muted"><th className="pb-2 font-medium">Date</th><th className="pb-2 font-medium">Item</th><th className="pb-2 font-medium">Category</th><th className="pb-2 text-right font-medium">Amount</th></tr></thead>
            <tbody>{d.transactions.map((t) => (
              <tr key={t.key} className="border-t border-line">
                <td className="py-2 text-xs text-muted">{new Date(t.date).toLocaleDateString()}</td>
                <td className="py-2">{t.name}{t.one_off ? <span className="ml-2 text-[11px] text-muted">one-off</span> : null}{t.recurring ? <span className="ml-2 text-[11px] text-muted">recurring</span> : null}</td>
                <td className="py-2">
                  <select aria-label={`Category for ${t.name}`} className="field !py-1 text-xs" value={t.category} onChange={(e) => setCat(t.key, e.target.value)}>
                    {d.categories.map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                  {t.uncertain && <span className="ml-2 text-[11px] text-muted">unsure, please check</span>}
                </td>
                <td className="num py-2 text-right">{t.currency === d.currency ? m(t.amount) : `${t.currency} ${t.amount}`}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

// ---------------------------------------------------------------- conditional tips (backend rules, shown only when triggered)
const FIGURE_LABEL: Record<string, string> = {
  current: "Spent so far", expected_month_end: "Expected month-end", above_target_by: "Above budget by", days_remaining: "Days left",
  suggested_daily_limit: "Daily limit to stay on budget", allocated: "Allocated", actual: "Spent", exceeded_by: "Over by",
  amount: "Amount", expected_date: "Expected on", remaining_after_payment: "Budget left after it", remaining: "Budget left",
  recommended_max_daily: "Max per day", expected_month_end_position: "Month-end vs budget", under_budget_by: "Under budget by",
  complete_months: "Complete months of data", name: "Payment", category: "Category",
};
const MONEY_FIGURES = new Set(["current", "expected_month_end", "above_target_by", "suggested_daily_limit", "allocated", "actual", "exceeded_by",
  "amount", "remaining_after_payment", "remaining", "recommended_max_daily", "expected_month_end_position", "under_budget_by"]);

function Tips({ d, m }: { d: BudgetIntelligence; m: M }) {
  const tips = d.tips;
  useEffect(() => {
    for (const t of tips) {
      if (t.condition === "insufficient_data") continue;
      try {
        const k = `sw.tipseen.${t.id}`;
        if (sessionStorage.getItem(k)) continue;
        sessionStorage.setItem(k, "1");
      } catch { /* storage unavailable: count it */ }
      trackBudgetEvent("budget_tip_view");
    }
  }, [tips]);
  if (!tips.length) return null;
  return (
    <section aria-label="Budget tips" className="space-y-3">
      {tips.map((t) => <TipCard key={t.id} t={t} m={m} />)}
    </section>
  );
}

function TipCard({ t, m }: { t: BudgetTip; m: M }) {
  const fmt = (k: string, v: string | number) => (MONEY_FIGURES.has(k) ? m(v) : k === "expected_date" ? new Date(String(v)).toLocaleDateString() : String(v));
  return (
    <article className="card card-major p-5">
      <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">{t.condition.replaceAll("_", " ")}</p>
      <h3 className="mt-1 text-lg font-semibold">{t.text ?? t.title}</h3>
      <p className="mt-1 text-sm">{t.why}</p>
      <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-2">
        {Object.entries(t.figures).filter(([k]) => k !== "name" && k !== "category").map(([k, v]) => (
          <div key={k}><dt className="text-[11px] uppercase tracking-wider text-muted">{FIGURE_LABEL[k] ?? k}</dt><dd className="num text-sm">{fmt(k, v)}</dd></div>
        ))}
      </dl>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <p className="text-sm font-medium">{t.action}</p>
        {t.condition !== "insufficient_data" && (
          <a href="#plan" className="btn btn-ghost !px-3 !py-1 text-xs" onClick={() => trackBudgetEvent("budget_tip_action")}>Review my plan</a>
        )}
      </div>
      <p className="mt-2 text-[11px] text-muted">Data: {t.period}. Calculated by ShopWise from confirmed spending.</p>
    </article>
  );
}

// ---------------------------------------------------------------- year to date (actual only; nothing extrapolated)
function YearToDate({ d, m }: { d: BudgetIntelligence; m: M }) {
  const a = d.annual;
  return (
    <Section kicker="Year to date · actual" title={`${new Date(a.from).getFullYear()} so far`}>
      <dl className="grid grid-cols-2 gap-x-6 sm:grid-cols-4">
        <div className="border-t border-line py-3"><dt className="text-[11px] uppercase tracking-wider text-muted">Spent since 1 January</dt><dd className="num mt-1 text-2xl">{m(a.total)}</dd><dd className="text-xs text-muted">{a.transactions} confirmed transactions</dd></div>
        <div className="border-t border-line py-3"><dt className="text-[11px] uppercase tracking-wider text-muted">Average month</dt><dd className="num mt-1 text-2xl">{m(a.average_full_month)}</dd><dd className="text-xs text-muted">{a.full_months} complete of {a.tracked_months} tracked months</dd></div>
        <div className="border-t border-line py-3"><dt className="text-[11px] uppercase tracking-wider text-muted">Highest month</dt><dd className="num mt-1 text-2xl">{a.highest_month ? m(a.highest_month.total) : NA}</dd><dd className="text-xs text-muted">{a.highest_month?.month ?? ""}</dd></div>
        <div className="border-t border-line py-3"><dt className="text-[11px] uppercase tracking-wider text-muted">Lowest month</dt><dd className="num mt-1 text-2xl">{a.lowest_month ? m(a.lowest_month.total) : NA}</dd><dd className="text-xs text-muted">{a.lowest_month?.month ?? ""}</dd></div>
      </dl>
      <div className="mt-4 overflow-x-auto">
        <table className="w-full min-w-[480px] text-sm">
          <thead><tr className="text-left text-[11px] uppercase tracking-wider text-muted"><th className="pb-2 font-medium">Month</th><th className="pb-2 text-right font-medium">Spent</th><th className="pb-2 text-right font-medium">Target</th><th className="pb-2 text-right font-medium">Variance</th></tr></thead>
          <tbody>{a.months.map((x) => (
            <tr key={x.month} className="border-t border-line">
              <td className="py-1.5">{new Date(x.month + "-01").toLocaleDateString("en-IN", { month: "long" })}<span className="ml-2 text-[11px] text-muted">{COVERAGE[x.coverage] ?? ""}</span></td>
              <td className="num py-1.5 text-right">{x.total == null ? "no data" : m(x.total)}</td>
              <td className="num py-1.5 text-right">{x.target ? m(x.target) : "—"}</td>
              <td className="num py-1.5 text-right">{x.variance ? `${Number(x.variance) > 0 ? "+" : ""}${m(x.variance)}` : "—"}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      {a.by_category.length > 0 && (
        <p className="mt-3 text-xs text-muted">By category: {a.by_category.map((c) => `${c.category} ${m(c.total)} (${c.share_pct}%)`).join(" · ")}</p>
      )}
      <p className="mt-2 text-[11px] text-muted">Confirmed spending only. The current month is the amount so far; the rest of the year is not projected. “No data” = before tracking began.</p>
    </Section>
  );
}
