"use client";

import { motion, useScroll, useSpring } from "framer-motion";
import ShoppingActivity from "@/components/ShoppingActivity";
import { useCallback, useEffect, useState } from "react";
import NewExperience from "@/components/NewExperience";
import OldExperience from "@/components/OldExperience";
import { useShop } from "@/components/ShopProvider";
import { api, Choices, Prediction, RecurringItem } from "@/lib/api";
import { useBudgetExperiment } from "@/lib/experiment";

type Mode = "old" | "new";
const NAV: { id: string; n: string; label: string; mode: Mode; budget?: boolean }[] = [
  { id: "choices", n: "01", label: "Shopping Choices", mode: "old" },
  { id: "patterns", n: "02", label: "Purchase Patterns", mode: "new" },
  // Budget chapters: experiment 2's variant B only.
  { id: "prediction", n: "03", label: "AI Prediction", mode: "new", budget: true },
  { id: "budget", n: "04", label: "Monthly Budget", mode: "new", budget: true },
  { id: "plan", n: "05", label: "Shopping Plan", mode: "new", budget: true },
];

export default function MyShopWise() {
  const { customer, activity, reloadCustomer, bump } = useShop();
  const { showBudget } = useBudgetExperiment(customer?.id);
  const nav = NAV.filter((n) => !n.budget || showBudget === true);
  const [mode, setMode] = useState<Mode>("old");
  const [choices, setChoices] = useState<Choices | null>(null);
  const [recurring, setRecurring] = useState<RecurringItem[] | null>(null);
  const [prediction, setPrediction] = useState<Prediction | null>(null);
  const [active, setActive] = useState("choices");
  const { scrollYProgress } = useScroll();
  const progress = useSpring(scrollYProgress, { stiffness: 120, damping: 30 });

  useEffect(() => {
    try {
      const saved = localStorage.getItem("sw.mode");
      // Restore the last experience from browser storage after mount.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      if (saved === "new" || saved === "old") setMode(saved);
    } catch {}
  }, []);

  // Data lives here, so switching experiences never loses it.
  useEffect(() => {
    if (!customer) return;
    api<Choices>("/experience/choices").then(setChoices).catch(() => {});
    api<RecurringItem[]>("/recurring").then(setRecurring).catch(() => {});
    api<Prediction | null>("/predictions/latest").then(setPrediction).catch(() => {});
  }, [customer, activity]);

  const switchTo = useCallback((m: Mode, anchor?: string) => {
    setMode(m);
    try { localStorage.setItem("sw.mode", m); } catch {}
    requestAnimationFrame(() => {
      const el = document.getElementById(anchor ?? (m === "old" ? "choices" : "assistant"));
      el?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    });
  }, []);

  // Track which section is on screen for the navigation indicator.
  useEffect(() => {
    const ids = NAV.map((n) => n.id).concat("assistant");
    const io = new IntersectionObserver(
      (entries) => entries.forEach((e) => e.isIntersecting && setActive(e.target.id === "assistant" ? "patterns" : e.target.id)),
      { rootMargin: "-45% 0px -50% 0px" },
    );
    ids.forEach((id) => { const el = document.getElementById(id); if (el) io.observe(el); });
    return () => io.disconnect();
  }, [mode, choices, prediction]);

  async function togglePersonalization() {
    if (!customer) return;
    await api("/privacy", { method: "PUT", json: { personalization_enabled: !customer.personalization_enabled } });
    await reloadCustomer();
    bump();
  }
  async function clearHistory() {
    if (!confirm("Delete your browsing activity, interest profile and experiment events? Orders are kept.")) return;
    await api("/activity", { method: "DELETE" });
    bump();
  }

  const night = mode === "new";
  useEffect(() => {
    document.body.dataset.theme = night ? "night" : "day";
    return () => { delete document.body.dataset.theme; };
  }, [night]);
  return (
    <div className={`min-h-screen transition-colors duration-700 ${night ? "night bg-night text-night-ink" : ""}`}>
      <motion.div className="fixed left-0 right-0 top-0 z-50 h-0.5 origin-left" style={{ scaleX: progress, background: night ? "var(--violet)" : "var(--accent)" }} />

      <div className={`sticky top-[100px] z-30 sm:top-16 border-b backdrop-blur-xl ${night ? "border-chapter-border bg-night/80" : "border-line bg-bg/80"}`}>
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-4 py-3 sm:px-6">
          <div role="tablist" aria-label="Experience" className={`flex rounded-full p-1 ${night ? "bg-chapter-fill" : "bg-surface-2"}`}>
            {(["old", "new"] as Mode[]).map((m) => (
              <button key={m} role="tab" aria-selected={mode === m} onClick={() => switchTo(m)}
                className={`relative rounded-full px-4 py-1.5 text-xs font-semibold tracking-wider transition ${mode === m ? (night ? "text-on-chapter-btn" : "text-on-primary") : "opacity-70"}`}>
                {mode === m && <motion.span layoutId="exp-pill" className={`absolute inset-0 rounded-full ${night ? "bg-chapter-btn" : "bg-primary"}`} />}
                <span className="relative">{m === "old" ? "OLD EXPERIENCE" : "NEW EXPERIENCE"}</span>
              </button>
            ))}
          </div>
          <span className="hidden text-xs opacity-60 md:inline">{mode === "old" ? "My Shopping Choices" : "AI Budget Prediction"}</span>
          <div className="ml-auto flex items-center gap-2 text-xs">
            <label className="flex cursor-pointer items-center gap-2">
              <input type="checkbox" checked={customer?.personalization_enabled ?? true} onChange={togglePersonalization} />
              Personalisation
            </label>
            <button className="btn btn-ghost !px-3 !py-1 text-xs" onClick={clearHistory}>Clear activity</button>
          </div>
        </div>
      </div>

      <nav aria-label="Sections" className="fixed bottom-4 left-1/2 z-30 flex -translate-x-1/2 gap-1 rounded-full border p-1 shadow-xl backdrop-blur-xl lg:bottom-auto lg:left-6 lg:top-1/2 lg:-translate-y-1/2 lg:translate-x-0 lg:flex-col lg:rounded-2xl lg:p-2"
        style={{ background: night ? "color-mix(in srgb, var(--night) 85%, transparent)" : "color-mix(in srgb, var(--surface) 85%, transparent)", borderColor: night ? "var(--chapter-border)" : "var(--line)" }}>
        {nav.map((n) => (
          <button key={n.id} onClick={() => switchTo(n.mode, n.id)} aria-current={active === n.id}
            className={`group flex items-center gap-2 rounded-full px-2.5 py-1.5 text-left text-xs transition lg:rounded-xl ${active === n.id ? (night ? "bg-chapter-fill" : "bg-primary text-on-primary") : "opacity-60 hover:opacity-100"}`}>
            <span className="num font-semibold">{n.n}</span>
            <span className="hidden lg:inline">{n.label}</span>
          </button>
        ))}
      </nav>

      {customer && <ShoppingActivity />}

      {!customer ? null : mode === "old" ? (
        <OldExperience data={choices} onNext={() => switchTo("new")} showBudget={showBudget === true} />
      ) : (
        <NewExperience showBudget={showBudget === true} customerName={customer.display_name} recurring={recurring} prediction={prediction} setPrediction={setPrediction}
          onRecurringRefresh={() => api<RecurringItem[]>("/recurring").then(setRecurring)} />
      )}
    </div>
  );
}
