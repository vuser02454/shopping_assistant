"""Backtest of the monthly spending forecast over every customer with enough confirmed history.

Rolling origin: each complete month from the 4th on is forecast from the months before it only, with each model.
Writes datasets/reports/budget_forecast_backtest.json. Usage: .venv/bin/python -m scripts.eval_budget_forecast
"""
import json
import math
import statistics
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app import db as dbmod
from app.engines import budget_intelligence as bi
from app.models import Customer, now
from app import services


def main() -> None:
    s = dbmod.session()
    today = now().date()
    per_model: dict[str, list[float]] = defaultdict(list)
    actual_all: list[float] = []
    per_cat: dict[str, list[float]] = defaultdict(list)
    customers = []
    for c in s.scalars(select(Customer)):
        txns = [t for t in services.actual_transactions(s, c) if t.currency == "INR"]
        if not txns:
            continue
        start = services._tracking_start(s, c, txns)
        full = [m for m in bi.monthly_series(txns, "INR", start, today, 24) if m["coverage"] == "full"]
        if len(full) < 5:
            continue
        one_off = bi.one_off_keys(txns)
        y = []
        for m in full:
            m1 = bi.add_months(m["month"], 1)
            y.append(float(sum((t.amount for t in txns if m["month"] <= t.day < m1 and t.key not in one_off), Decimal(0))))
        bt = bi.backtest(y)
        for name, r in bt.items():
            for p in r.get("detail", []):
                per_model[name].append(p["predicted"] - p["actual"])
        actual_all += [p["actual"] for p in bt["mean_3"].get("detail", [])]
        months = [m["month"] for m in full]
        for i in range(3, len(months)):  # category mean of the 3 months before vs that month
            prior = bi.category_forecast(txns, "INR", months[:i], one_off)
            m0, m1 = months[i], bi.add_months(months[i], 1)
            act = defaultdict(Decimal)
            for t in txns:
                if m0 <= t.day < m1 and t.key not in one_off:
                    act[t.category] += t.amount
            for cat in set(prior) | set(act):
                per_cat[cat].append(float(prior.get(cat, 0) - act.get(cat, 0)))
        customers.append({"customer": c.display_name if c.is_demo else ("simulated" if c.is_simulated else "customer"),
                          "complete_months": len(full), "chosen": min((r["mae"], bi.MODEL_ORDER.index(k), k) for k, r in bt.items()
                                                                      if r.get("points", 0) >= 2)[2] if any(r.get("points", 0) >= 2 for r in bt.values()) else None})
    summary = {}
    for name in bi.MODEL_ORDER:
        e = per_model[name]
        if not e:
            continue
        summary[name] = {"points": len(e), "mae": round(statistics.fmean(abs(x) for x in e), 2),
                         "rmse": round(math.sqrt(statistics.fmean(x * x for x in e)), 2),
                         "wape_pct": round(sum(abs(x) for x in e) / sum(actual_all) * 100, 1) if sum(actual_all) else None,
                         "bias": round(statistics.fmean(e), 2)}
    report = {
        "generated_at": now().isoformat(), "customers_evaluated": len(customers), "customers": customers,
        "models": summary,
        "category_mean3": {k: {"points": len(v), "mae": round(statistics.fmean(abs(x) for x in v), 2)} for k, v in sorted(per_cat.items())},
        "note": "Seeded demo / simulated history only; no real customer has 5+ complete months yet. Treat as a smoke test of the method, not as accuracy evidence.",
    }
    out = Path(__file__).resolve().parents[2] / "datasets" / "reports" / "budget_forecast_backtest.json"
    out.write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "customers"}, indent=1))
    s.close()


if __name__ == "__main__":
    main()
