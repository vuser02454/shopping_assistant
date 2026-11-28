"use client";

import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { api, groupColor, inr, Prediction, PredictionItem, RecurringItem } from "@/lib/api";
import { LabelledBars } from "./charts";
import Planner from "./Planner";
import { ClassBadge, ConfidenceBar, Counter, Empty, ProductArt, Reveal, StaggerText } from "./ui";

type Props = {
  customerName: string;
  recurring: RecurringItem[] | null;
  prediction: Prediction | null;
  setPrediction: (p: Prediction) => void;
  onRecurringRefresh: () => void;
};

export default function NewExperience({ recurring, prediction, setPrediction, onRecurringRefresh, showBudget = true }: Props & { showBudget?: boolean }) {
  // Experiment 2: variant A (shopping intelligence) shows the patterns only; the budget prediction, monthly budget and
  // shopping plan are variant B. Nothing is removed from the backend.
  return (
    <main className="pb-32 lg:pl-48">
      <Assistant showBudget={showBudget} />
      <Patterns recurring={recurring} />
      {showBudget && <PredictSection prediction={prediction} setPrediction={(p) => { setPrediction(p); if (p.status === "completed") onRecurringRefresh(); }} />}
      {showBudget && prediction?.status === "completed" && (
        <>
          <Budget prediction={prediction} />
          <Insights prediction={prediction} />
          <Planner prediction={prediction} />
        </>
      )}
    </main>
  );
}

function Assistant({ showBudget }: { showBudget: boolean }) {
  const steps = showBudget ? ["Purchase History", "Pattern Detection", "Future Prediction", "Monthly Budget"] : ["Purchase History", "Pattern Detection"];
  return (
    <section id="assistant" className="mx-auto flex min-h-[85vh] max-w-6xl scroll-mt-32 flex-col justify-center px-4 py-20 sm:px-6">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-violet">Chapter 2 · Your AI shopping assistant</p>
      <h1 className="display mt-4 max-w-4xl text-6xl leading-none sm:text-8xl"><StaggerText text="Meet your smarter shopping companion." /></h1>
      <div className={`mt-14 grid gap-3 ${showBudget ? "sm:grid-cols-4" : "sm:grid-cols-2"}`}>
        {steps.map((s, i) => (
          <Reveal key={s} delay={0.15 * i} className="card relative p-5">
            <p className="num text-xs text-night-muted">0{i + 1}</p>
            <p className="mt-6 text-lg font-medium">{s}</p>
            {i < steps.length - 1 && (
              <motion.span aria-hidden className="absolute -right-3 top-1/2 z-10 hidden h-px w-6 bg-violet sm:block"
                initial={{ scaleX: 0 }} whileInView={{ scaleX: 1 }} viewport={{ once: true }} transition={{ delay: 0.15 * i + 0.4 }} style={{ originX: 0 }} />
            )}
          </Reveal>
        ))}
      </div>
      <p className="mt-6 max-w-2xl text-sm text-night-muted">
        Only completed purchases are used. Browsing, wishlists and carts never count as purchases. Numbers are calculated by ShopWise; AI only explains them.
      </p>
    </section>
  );
}

function Ring({ progress, color, label }: { progress: number; color: string; label: string }) {
  const r = 26, c = 2 * Math.PI * r;
  return (
    <svg width="64" height="64" viewBox="0 0 64 64" role="img" aria-label={label}>
      <circle cx="32" cy="32" r={r} fill="none" stroke="var(--chapter-fill)" strokeWidth="5" />
      <motion.circle cx="32" cy="32" r={r} fill="none" stroke={color} strokeWidth="5" strokeLinecap="round" transform="rotate(-90 32 32)"
        strokeDasharray={c} initial={{ strokeDashoffset: c }} whileInView={{ strokeDashoffset: c * (1 - Math.min(progress, 1)) }}
        viewport={{ once: true }} transition={{ duration: 1.2, ease: [0.16, 1, 0.3, 1] }} />
    </svg>
  );
}

function daysUntil(iso: string | null, now: number) {
  if (!iso) return null;
  return Math.round((new Date(iso).getTime() - now) / 86_400_000);
}

function Patterns({ recurring }: { recurring: RecurringItem[] | null }) {
  const list = (recurring ?? []).filter((r) => r.classification !== "one_time");
  const oneTime = (recurring ?? []).filter((r) => r.classification === "one_time");
  const [now] = useState(() => Date.now());
  return (
    <section id="patterns" className="mx-auto max-w-6xl scroll-mt-32 px-4 py-24 sm:px-6">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-violet">02 · Recurring purchase detection</p>
      <h2 className="display mt-3 max-w-3xl text-5xl leading-tight">The things you quietly run out of.</h2>
      <p className="mt-3 max-w-2xl text-night-muted">
        Confirmed: 4+ purchases at regular intervals. Likely: 3+ fairly regular. Uncertain: 2 purchases or irregular gaps. A single purchase is never treated as recurring.
      </p>
      <div className="mt-12 space-y-4">
        {recurring === null && <p className="text-night-muted">Loading…</p>}
        {recurring && list.length === 0 && <Empty>No repeat purchases yet. ShopWise needs at least two purchases of a product to spot a pattern.</Empty>}
        {list.map((r, i) => {
          const until = daysUntil(r.next_expected_at, now);
          const sinceLast = (now - new Date(r.last_purchased_at).getTime()) / 86_400_000;
          const cycle = r.median_interval_days ? sinceLast / r.median_interval_days : 0;
          return (
            <motion.article key={r.product.id} initial={{ opacity: 0, y: 30 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: "-10% 0px" }}
              transition={{ duration: 0.6, delay: (i % 3) * 0.05 }} className="card grid items-center gap-4 p-5 sm:grid-cols-[auto_1fr_auto_auto]">
              <div className="relative h-16 w-16">
                <Ring progress={cycle} color={groupColor(r.product.category.group)} label={`${Math.round(cycle * 100)}% through restock cycle`} />
                <span className="absolute inset-0 flex items-center justify-center text-2xl">{r.product.image}</span>
              </div>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-lg font-medium">{r.product.name}</h3>
                  <ClassBadge value={r.classification} />
                  {r.evidence.lapsed && <span className="chip">Lapsed</span>}
                </div>
                <p className="mt-1 text-sm text-night-muted">
                  Every <b className="num text-night-ink">{Math.round(r.median_interval_days ?? 0)} days</b> · {r.purchase_count} purchases · usually {r.median_quantity} × {r.product.unit}
                </p>
                <div className="mt-2 flex flex-wrap gap-1" aria-label="Purchase dates">
                  {r.evidence.purchase_dates.slice(-12).map((d) => (
                    <span key={d} className="num rounded bg-chapter-fill px-1.5 py-0.5 text-[10px] text-night-muted" title={d}>
                      {new Date(d).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}
                    </span>
                  ))}
                </div>
              </div>
              <div className="text-sm sm:text-right">
                <p className="text-xs text-night-muted">Next purchase expected</p>
                <p className="num font-medium">
                  {r.next_expected_at ? new Date(r.next_expected_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "—"}
                  {until !== null && <span className="ml-1 text-xs text-night-muted">({until < 0 ? `${-until}d overdue` : until === 0 ? "today" : `in ${until}d`})</span>}
                </p>
              </div>
              <ConfidenceBar value={r.confidence} dark />
            </motion.article>
          );
        })}
        {oneTime.length > 0 && (
          <p className="pt-2 text-sm text-night-muted">
            One-time purchases, not forecast: {oneTime.map((o) => o.product.name).join(", ")}.
          </p>
        )}
      </div>
    </section>
  );
}

function PredictSection({ prediction, setPrediction }: { prediction: Prediction | null; setPrediction: (p: Prediction) => void }) {
  const [running, setRunning] = useState<Prediction | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  async function predict() {
    setError(null);
    try {
      let p = await api<Prediction>("/predictions", { method: "POST" });
      setRunning(p);
      // Poll the real backend job; each step reflects work the server has done.
      const poll = async () => {
        p = await api<Prediction>(`/predictions/${p.id}`);
        setRunning(p);
        if (p.status === "running") timer.current = setTimeout(poll, 300);
        else if (p.status === "completed") {
          setPrediction(p);
          setTimeout(() => document.getElementById("budget")?.scrollIntoView({ behavior: "smooth" }), 700);
        } else setError(p.error ?? "Prediction failed");
      };
      timer.current = setTimeout(poll, 150);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const shown = running ?? prediction;
  const busy = running?.status === "running";
  return (
    <section id="prediction" className="relative mx-auto flex min-h-[90vh] max-w-5xl scroll-mt-32 flex-col items-center justify-center px-4 py-24 text-center sm:px-6">
      <div aria-hidden className="pointer-events-none absolute inset-0 -z-0 opacity-60"
        style={{ background: "radial-gradient(50% 40% at 50% 45%, color-mix(in srgb, var(--night-ink) 14%, transparent), transparent 70%)" }} />
      <p className="relative text-xs font-semibold uppercase tracking-[0.2em] text-violet">03 · AI prediction</p>
      <h2 className="display relative mt-4 text-6xl leading-none sm:text-7xl"><StaggerText text="What will you need next month?" /></h2>
      <p className="relative mt-5 max-w-xl text-lg text-night-muted">Let AI understand your shopping patterns and help you prepare your monthly budget.</p>
      <motion.button whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.98 }} onClick={predict} disabled={busy}
        className="btn btn-primary relative mt-10 !px-8 !py-4 text-sm tracking-wider shadow-[var(--shadow)]">
        {busy ? "PREDICTING…" : prediction ? "PREDICT AGAIN WITH LATEST HISTORY" : "PREDICT MY UPCOMING MONTH’S BUDGET"}
      </motion.button>
      {error && <p className="relative mt-4 text-sm text-bad">{error}</p>}
      {shown && (
        <ol className="relative mt-10 w-full max-w-lg space-y-2 text-left" aria-live="polite">
          {shown.steps.map((s) => (
            <motion.li key={s.key} layout className="card flex items-start gap-3 px-4 py-3 text-sm">
              <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px]"
                style={{ background: s.status === "done" ? "var(--ok)" : s.status === "running" ? "var(--violet)" : "var(--chapter-fill)" }}>
                {s.status === "done" ? "✓" : s.status === "running" ? <motion.span animate={{ rotate: 360 }} transition={{ repeat: Infinity, duration: 1, ease: "linear" }}>◌</motion.span> : ""}
              </span>
              <span className="flex-1">
                <span className={s.status === "pending" ? "text-night-muted" : ""}>{s.label}</span>
                <AnimatePresence>{s.detail && <motion.span initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="block text-xs text-night-muted">{s.detail}</motion.span>}</AnimatePresence>
              </span>
            </motion.li>
          ))}
        </ol>
      )}
      {shown?.status === "completed" && (
        <p className="relative mt-3 text-xs text-night-muted">
          Prediction saved {new Date(shown.created_at).toLocaleString("en-IN")}.
        </p>
      )}
    </section>
  );
}

const PRICE_LABEL: Record<string, string> = { last_paid: "last price paid", catalog: "catalogue price", estimate: "estimate" };

function Budget({ prediction }: { prediction: Prediction }) {
  const included = prediction.items.filter((i) => i.included);
  const optional = prediction.items.filter((i) => !i.included);
  const month = new Date(prediction.month);
  const monthName = month.toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  const total = Number(prediction.total_predicted ?? 0);
  const actual = Number(prediction.actual_last_month ?? 0);
  return (
    <section id="budget" className="mx-auto max-w-6xl scroll-mt-32 px-4 py-24 sm:px-6">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-violet">04 · Your upcoming month’s budget</p>
      <div className="mt-4 grid gap-8 lg:grid-cols-[1fr_1fr]">
        <Reveal>
          <p className="text-sm text-night-muted">{monthName} shopping forecast <span className="chip ml-2">Predicted</span></p>
          <Counter value={total} prefix="₹" className="display mt-2 block text-7xl sm:text-8xl" />
          <p className="mt-3 text-sm text-night-muted">
            {included.length} recurring products · average confidence {included.length ? Math.round((included.reduce((a, i) => a + i.confidence, 0) / included.length) * 100) : 0}%
          </p>
          <div className="card mt-6 p-5">
            <p className="mb-3 text-xs text-night-muted">Actual vs predicted (recurring consumables)</p>
            <LabelledBars dark format={(v) => inr(v)} rows={[
              { label: "Actual spend last month", value: actual, color: "color-mix(in srgb, var(--night-ink) 55%, transparent)", note: "actual" },
              { label: `Predicted for ${month.toLocaleDateString("en-IN", { month: "long" })}`, value: total, color: "var(--violet)", note: "predicted" },
            ]} />
            <p className="mt-3 text-[11px] text-night-muted">Last month’s actual spend covers every completed order. The prediction covers only confirmed and likely recurring products.</p>
          </div>
        </Reveal>
        <Reveal delay={0.1} className="card p-6">
          <h3 className="font-semibold">Category-wise spending</h3>
          <p className="mb-4 text-xs text-night-muted">Predicted, included items only</p>
          {Object.keys(prediction.category_totals).length ? (
            <LabelledBars dark format={(v) => inr(v)} rows={Object.entries(prediction.category_totals).map(([g, v]) => ({ label: g, value: Number(v) }))} />
          ) : <Empty>No recurring spend predicted.</Empty>}
          <h3 className="mt-8 font-semibold">Restocking timeline</h3>
          <div className="mt-3 grid grid-cols-7 gap-1 sm:grid-cols-[repeat(16,minmax(0,1fr))]" aria-label={`Expected restocks in ${monthName}`}>
            {Array.from({ length: days }, (_, d) => {
              const iso = new Date(Date.UTC(month.getFullYear(), month.getMonth(), d + 1)).toISOString().slice(0, 10);
              const hits = included.filter((i) => i.expected_dates.includes(iso));
              return (
                <div key={d} className="flex min-h-12 flex-col items-center rounded-lg bg-chapter-fill p-1" title={hits.map((h) => h.product.name).join(", ")}>
                  <span className="num text-[10px] text-night-muted">{d + 1}</span>
                  <span className="text-sm leading-tight">{hits.slice(0, 2).map((h) => h.product.image).join("")}</span>
                </div>
              );
            })}
          </div>
        </Reveal>
      </div>

      <div className="card mt-10 overflow-x-auto">
        <table className="w-full min-w-[720px] text-sm">
          <caption className="p-5 text-left font-semibold">Product-wise forecast <span className="font-normal text-night-muted">(Expected quantity × estimated price)</span></caption>
          <thead className="text-left text-xs text-night-muted">
            <tr className="border-y border-chapter-border">
              <th className="px-5 py-3 font-medium">Product</th><th className="px-3 font-medium">Pattern</th><th className="px-3 font-medium">Restock dates</th>
              <th className="px-3 text-right font-medium">Qty</th><th className="px-3 text-right font-medium">Unit price</th><th className="px-3 text-right font-medium">Estimated cost</th><th className="px-5 font-medium">Confidence</th>
            </tr>
          </thead>
          <tbody>
            {[...included, ...optional].map((i) => <ForecastRow key={i.id} item={i} />)}
          </tbody>
          <tfoot>
            <tr className="border-t border-chapter-border font-semibold">
              <td className="px-5 py-3" colSpan={5}>Predicted total</td><td className="num px-3 text-right">{inr(total, 2)}</td><td />
            </tr>
          </tfoot>
        </table>
      </div>
      {included.some((i) => i.savings) && (
        <Reveal className="card mt-6 p-5">
          <h3 className="font-semibold">Potential savings</h3>
          <ul className="mt-3 space-y-2 text-sm">
            {included.filter((i) => i.savings).map((i) => (
              <li key={i.id} className="flex flex-wrap justify-between gap-2">
                <span>{i.product.name} → {i.savings!.name} ({inr(i.savings!.unit_price)} / {i.product.unit})</span>
                <span className="num text-ok">save {inr(i.savings!.monthly_saving)}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-night-muted">Same category, same pack size, similar rating. Compared at current catalogue prices.</p>
        </Reveal>
      )}
    </section>
  );
}

function ForecastRow({ item: i }: { item: PredictionItem }) {
  return (
    <tr className={`border-b border-chapter-border/50 ${i.included ? "" : "opacity-55"}`}>
      <td className="px-5 py-3">
        <div className="flex items-center gap-3">
          <ProductArt product={i.product} size="sm" />
          <div>
            <p className="font-medium">{i.product.name}</p>
            <p className="text-xs text-night-muted">{i.included ? i.product.category.group : i.expected_dates.length ? "Optional: not in total" : "Not due this month"}</p>
          </div>
        </div>
      </td>
      <td className="px-3"><ClassBadge value={i.classification} /><p className="num mt-1 text-xs text-night-muted">every {Math.round(i.evidence.median_interval_days)}d · {i.evidence.purchase_dates.length} buys</p></td>
      <td className="num px-3 text-xs">{i.expected_dates.length ? i.expected_dates.map((d) => new Date(d).getUTCDate()).join(", ") : "—"}</td>
      <td className="num px-3 text-right">{i.expected_quantity}</td>
      <td className="num px-3 text-right">{inr(i.unit_price)}<p className="text-[10px] text-night-muted">{PRICE_LABEL[i.price_source]}</p></td>
      <td className="num px-3 text-right font-medium">{i.included ? inr(i.estimated_cost) : "—"}</td>
      <td className="px-5"><ConfidenceBar value={i.confidence} dark /></td>
    </tr>
  );
}

const KIND_ICON: Record<string, string> = { summary: "◎", pattern: "↻", restock: "⏱", trend: "↗", savings: "₹", uncertain: "?" };

function Insights({ prediction }: { prediction: Prediction }) {
  return (
    <section className="mx-auto max-w-4xl px-4 py-24 sm:px-6">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-violet">AI shopping insights</p>
      <h2 className="display mt-3 text-5xl leading-tight">Why ShopWise predicted this.</h2>
      <p className="mt-3 text-sm text-night-muted">
        {prediction.insight_source === "template"
          ? "Written from ShopWise’s calculated facts (Gemini is not configured, so these are templates)."
          : "Phrased by Google Gemini from ShopWise’s calculated facts. Any sentence with a number Gemini did not get from the facts is replaced by the original fact."}
      </p>
      <div className="mt-12 space-y-5">
        {prediction.insights.map((ins, i) => (
          <motion.div key={ins.fact_id} initial={{ opacity: 0, y: 40 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: "-15% 0px" }}
            transition={{ duration: 0.7, ease: [0.16, 1, 0.3, 1] }} className={`card flex gap-4 p-6 ${i % 2 ? "sm:ml-16" : "sm:mr-16"}`}>
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-violet/20 text-violet">{KIND_ICON[ins.kind] ?? "•"}</span>
            <div>
              <p className="text-lg leading-snug">{ins.text}</p>
              <p className="mt-2 text-[11px] uppercase tracking-wider text-night-muted">{ins.kind} · {ins.source === "gemini" ? "Gemini" : "Template"} · based on your purchase history</p>
            </div>
          </motion.div>
        ))}
      </div>
    </section>
  );
}
