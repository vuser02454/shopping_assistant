"use client";

// Spending views exist only in experiment 2's variant B. In variant A the page says so plainly instead of
// rendering (the backend features are unchanged; only their presentation is part of the experiment).
import Link from "next/link";
import { useShop } from "@/components/ShopProvider";
import { useBudgetExperiment } from "@/lib/experiment";

export default function BudgetGate({ children }: { children: React.ReactNode }) {
  const { customer } = useShop();
  const { showBudget } = useBudgetExperiment(customer?.id);
  if (showBudget === null) return <p className="mt-8 text-sm text-muted">Loading…</p>;
  if (!showBudget) {
    return (
      <div className="card mt-8 max-w-2xl p-6">
        <p className="text-sm">Spending and budget views aren’t part of your ShopWise experience right now.</p>
        <p className="mt-1 text-sm text-muted">Everything the screen assistant records is still in Activity, Cart and Purchases.</p>
        <Link href="/dashboard/activity" className="btn btn-primary mt-4">Go to Activity</Link>
      </div>
    );
  }
  return <>{children}</>;
}
