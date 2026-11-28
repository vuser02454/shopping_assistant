"use client";

// Experiment 2: Shopping Intelligence (A, "shopping") vs Shopping + Budget Intelligence (B, "shopping_budget").
// The variant is decided by the server from the customer id (GET /experiments/budget-intelligence); nothing here can
// choose it. Screen recording, detection and confirmation are the same in both variants: this only decides whether
// the budget views are shown. While the answer is loading, budget views stay hidden so A never flashes them.
import { useEffect, useState } from "react";
import { api } from "./api";

export type BudgetVariant = { variant: "shopping" | "shopping_budget"; enrolled: boolean; source: string; version: string };
export const BUDGET_EVENTS = ["budget_dashboard_view", "budget_tip_view", "budget_tip_action", "budget_simulation",
  "favourite_click", "related_click", "product_intelligence_view"] as const;
export type BudgetEvent = (typeof BUDGET_EVENTS)[number];

let cache: { key: string; p: Promise<BudgetVariant> } | null = null;

/** showBudget: true (B), false (A) or null while loading. */
export function useBudgetExperiment(customerId: string | null | undefined) {
  const [v, setV] = useState<BudgetVariant | null>(null);
  useEffect(() => {
    if (!customerId) return;
    if (!cache || cache.key !== customerId) cache = { key: customerId, p: api<BudgetVariant>("/experiments/budget-intelligence") };
    let live = true;
    cache.p.then((x) => { if (live) setV(x); })
      // Unreachable: the experience as it was before the experiment (budget shown), never a guess at A.
      .catch(() => { if (live) setV({ variant: "shopping_budget", enrolled: false, source: "error", version: "" }); });
    return () => { live = false; };
  }, [customerId]);
  return { variant: v?.variant ?? null, enrolled: v?.enrolled ?? false, showBudget: v ? v.variant === "shopping_budget" : null };
}

/** Records an experiment event; the server ignores it unless the customer is enrolled. Never blocks the UI. */
export function trackBudgetEvent(event: BudgetEvent, extra: { value?: number; product_id?: number } = {}) {
  api("/experiments/budget-intelligence/events", { method: "POST", json: { event, ...extra } }).catch(() => {});
}
