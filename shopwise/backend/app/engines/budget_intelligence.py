"""Budget intelligence: deterministic historical analysis, cost breakdown, forecasting, allocation, monitoring and
scenarios over the customer's CONFIRMED spending. Pure functions; Decimal money; one currency at a time.

Concepts follow project cost guidance applied to a household: historical expenditure analysis, a cost breakdown
structure (CBS), price adjustment, progressive estimation (month-to-date + forecast), actual vs planned (variance),
continuous monitoring (alerts) and evaluation of past estimates (backtesting).

Three kinds of figures are kept apart and never added together:
  actual     confirmed transactions only (services.actual_transactions builds them; refunds/cancellations excluded)
  planned    what the customer allocates (budget, savings target, category allocations)
  predicted  forecasts and upcoming estimates (never part of actual)
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal(0)
CENT = Decimal("0.01")

# ---------------------------------------------------------------- cost breakdown structure
CBS = ["Groceries", "Food & Dining", "Personal Care", "Household", "Electronics", "Clothing", "Health & Wellness",
       "Transportation", "Subscriptions", "Entertainment", "Other"]
# Catalogue category -> CBS category (exact: the product's own category).
SLUG_CBS = {
    "dairy": "Groceries", "eggs": "Groceries", "staples": "Groceries", "cooking-oil": "Groceries", "beverages": "Groceries",
    "hair-care": "Personal Care", "skin-care": "Personal Care", "oral-care": "Personal Care",
    "running-shoes": "Clothing", "sportswear": "Clothing",
    "fitness-accessories": "Health & Wellness", "nutrition": "Health & Wellness",
    "gaming-keyboards": "Entertainment", "gaming-mice": "Entertainment", "gaming-headsets": "Entertainment",
    "headphones": "Electronics", "speakers": "Electronics", "audio-accessories": "Electronics", "laptops": "Electronics",
    "laptop-accessories": "Electronics",
}
# A ledger row only knows the coarse product group; groups that span several CBS categories stay uncertain.
GROUP_CBS = {"Groceries": "Groceries", "Personal Care": "Personal Care", "Electronics": "Electronics", "Gaming": "Entertainment"}
# Needs vs wants. "uncertain" is said out loud rather than guessed (clothing, wellness and subscriptions can be either).
NEED = {"Groceries": "essential", "Personal Care": "essential", "Household": "essential", "Transportation": "essential",
        "Food & Dining": "discretionary", "Electronics": "discretionary", "Entertainment": "discretionary",
        "Clothing": "uncertain", "Health & Wellness": "uncertain", "Subscriptions": "uncertain", "Other": "uncertain"}


def classify(*, slug: str | None, group: str | None, kind: str, override: str | None = None) -> tuple[str, str]:
    """-> (CBS category, basis). basis: override | product_category | product_group | transaction_kind | unknown."""
    if override:
        return override, "override"
    if slug and slug in SLUG_CBS:
        return SLUG_CBS[slug], "product_category"
    if kind == "subscription":
        return "Subscriptions", "transaction_kind"
    if group and group in GROUP_CBS:
        return GROUP_CBS[group], "product_group"
    return "Other", "unknown"


@dataclass(frozen=True)
class Txn:
    """One confirmed money movement (after de-duplication and refund / cancellation filtering)."""
    key: str                 # stable id: ledger:<id> | purchase:<id>
    day: date
    amount: Decimal
    currency: str
    category: str            # CBS
    basis: str
    kind: str = "purchase"   # purchase | subscription | payment
    name: str = ""
    merchant: str | None = None
    product_id: int | None = None
    quantity: int = 1
    unit_price: Decimal | None = None
    recurring: bool = False  # part of a detected recurring payment


def money(v: Decimal | float | int) -> Decimal:
    return Decimal(str(v)).quantize(CENT, rounding=ROUND_HALF_UP)


def s(v: Decimal | None) -> str | None:
    return None if v is None else str(money(v))


def month_start(d: date) -> date:
    return d.replace(day=1)


def add_months(first: date, n: int) -> date:
    y, m = divmod(first.month - 1 + n, 12)
    return date(first.year + y, m + 1, 1)


def days_in_month(first: date) -> int:
    return (add_months(first, 1) - first).days


# ---------------------------------------------------------------- history and coverage
def coverage(month: date, tracking_start: date | None, today: date) -> str:
    """full | partial (tracking began mid-month) | in_progress (the current month) | not_tracked (before tracking).
    A month that is not tracked has NO data, not zero spending."""
    if tracking_start is None or add_months(month, 1) <= tracking_start:
        return "not_tracked"
    if month == month_start(today):
        return "in_progress"
    if month < tracking_start:
        return "partial"
    return "full"


def monthly_series(txns: list[Txn], currency: str, tracking_start: date | None, today: date, months: int = 12) -> list[dict]:
    cur = month_start(today)
    out = []
    for i in range(months - 1, -1, -1):
        m0 = add_months(cur, -i)
        m1 = add_months(m0, 1)
        rows = [t for t in txns if t.currency == currency and m0 <= t.day < m1]
        out.append({"month": m0, "total": sum((t.amount for t in rows), ZERO), "count": len(rows),
                    "coverage": coverage(m0, tracking_start, today)})
    return out


def one_off_keys(txns: list[Txn]) -> set[str]:
    """Large single purchases that would distort a forecast if extrapolated (a laptop, a one-time gadget): above
    3x the median transaction AND above a quarter of that month's spending, and not part of a recurring payment.
    They stay in actual spending; only the forecast base leaves them out."""
    if len(txns) < 4:
        return set()
    med = statistics.median([t.amount for t in txns])
    by_month: dict[date, Decimal] = defaultdict(Decimal)
    for t in txns:
        by_month[month_start(t.day)] += t.amount
    return {t.key for t in txns if not t.recurring and t.amount > 3 * med and t.amount > by_month[month_start(t.day)] / 4}


def history(txns: list[Txn], currency: str, tracking_start: date | None, today: date) -> dict:
    series = monthly_series(txns, currency, tracking_start, today, 12)
    full = [m for m in series if m["coverage"] == "full"]
    windows = {}
    for n in (1, 3, 6, 12):
        sel = full[-n:]
        if len(sel) < n:
            windows[str(n)] = {"available": False, "full_months": len(sel)}
            continue
        totals = [m["total"] for m in sel]
        windows[str(n)] = {"available": True, "total": s(sum(totals, ZERO)), "average": s(sum(totals, ZERO) / n),
                           "median": s(statistics.median(totals)), "transactions": sum(m["count"] for m in sel)}
    mine = [t for t in txns if t.currency == currency]
    covered = [t for t in mine if coverage(month_start(t.day), tracking_start, today) in ("full", "partial", "in_progress")]
    span = [m for m in series if m["coverage"] in ("full",)]
    in_full = [t for t in covered if coverage(month_start(t.day), tracking_start, today) == "full"]
    total_full = sum((t.amount for t in in_full), ZERO)
    by_cat: dict[str, Decimal] = defaultdict(Decimal)
    by_prod: dict[str, dict] = {}
    for t in in_full:
        by_cat[t.category] += t.amount
        p = by_prod.setdefault(t.name or t.key, {"name": t.name or t.key, "total": ZERO, "count": 0, "category": t.category})
        p["total"] += t.amount
        p["count"] += 1
    categories = [{"category": c, "total": s(v), "share_pct": round(float(v / total_full * 100), 1) if total_full else None,
                   "need": NEED.get(c, "uncertain")} for c, v in sorted(by_cat.items(), key=lambda kv: (-kv[1], kv[0]))]
    growth = []
    for a, b in zip(full, full[1:]):
        growth.append({"month": b["month"].isoformat()[:7],
                       "change_pct": round(float((b["total"] - a["total"]) / a["total"] * 100), 1) if a["total"] > 0 else None})
    unusual = []
    if len(full) >= 6:
        vals = [float(m["total"]) for m in full]
        mu, sd = statistics.fmean(vals), statistics.pstdev(vals)
        if sd > 0:
            unusual = [{"month": m["month"].isoformat()[:7], "total": s(m["total"]), "z": round((float(m["total"]) - mu) / sd, 2)}
                       for m in full if abs(float(m["total"]) - mu) > 2 * sd]
    return {
        "currency": currency,
        "series": [{"month": m["month"].isoformat()[:7], "total": s(m["total"]) if m["coverage"] != "not_tracked" else None,
                    "transactions": m["count"], "coverage": m["coverage"]} for m in series],
        "coverage": {"tracking_start": tracking_start.isoformat() if tracking_start else None, "full_months": len(full),
                     "note": None if len(full) >= 3 else "Fewer than 3 complete months of data: averages and forecasts are tentative."},
        "windows": windows,
        "categories": categories,
        "top_products": [{**p, "total": s(p["total"])} for p in sorted(by_prod.values(), key=lambda p: -p["total"])[:8]],
        "average_transaction": s(total_full / len(in_full)) if in_full else None,
        "purchase_frequency_per_month": round(len(in_full) / len(span), 1) if span else None,
        "growth": growth,
        "unusual_months": unusual,  # only with 6+ complete months
        "_full_series": full,
    }


# ---------------------------------------------------------------- forecasting
def f_last(y: list[float]) -> float:
    return y[-1]


def f_mean3(y: list[float]) -> float:
    return statistics.fmean(y[-3:])


def f_wma(y: list[float]) -> float:
    w = (0.5, 0.3, 0.2)  # most recent first; sums to 1
    last = y[-3:][::-1]
    ws = w[:len(last)]
    return sum(a * b for a, b in zip(ws, last)) / sum(ws)


def f_ses(y: list[float], alpha: float = 0.5) -> float:
    level = y[0]
    for v in y[1:]:
        level = alpha * v + (1 - alpha) * level
    return level


MODELS = {"mean_3": f_mean3, "weighted_moving_average": f_wma, "exponential_smoothing": f_ses, "last_month": f_last}
MODEL_ORDER = ["mean_3", "weighted_moving_average", "exponential_smoothing", "last_month"]  # simplest first on ties


def backtest(y: list[float], min_history: int = 3) -> dict:
    """Rolling-origin evaluation: each month from the 4th on is forecast from the months before it only."""
    out = {}
    for name in MODEL_ORDER:
        f = MODELS[name]
        errs, apes, pts = [], [], []
        for i in range(min_history, len(y)):
            pred = f(y[:i])
            errs.append(pred - y[i])
            if y[i] > 0:
                apes.append(abs(pred - y[i]) / y[i])
            pts.append({"index": i, "predicted": round(pred, 2), "actual": round(y[i], 2)})
        if not errs:
            out[name] = {"points": 0}
            continue
        actual_sum = sum(abs(v) for v in y[min_history:])
        out[name] = {
            "points": len(errs),
            "mae": round(statistics.fmean(abs(e) for e in errs), 2),
            "rmse": round(math.sqrt(statistics.fmean(e * e for e in errs)), 2),
            "mape_pct": round(statistics.fmean(apes) * 100, 1) if apes else None,  # only months with spending
            "wape_pct": round(sum(abs(e) for e in errs) / actual_sum * 100, 1) if actual_sum else None,
            "bias": round(statistics.fmean(errs), 2),  # >0 over-estimates, <0 under-estimates
            "detail": pts,
        }
    return out


def forecast_total(full_totals: list[Decimal]) -> dict:
    """Next month's spending from complete months only. Model chosen by backtest MAE when there are at least two
    backtest points; otherwise the weighted moving average (or the plain mean of what exists), with low confidence."""
    y = [float(v) for v in full_totals]
    if not y:
        return {"method": None, "value": None, "confidence": 0.0, "backtest": {}, "reason": "No complete month of data yet."}
    bt = backtest(y)
    scored = [(bt[m]["mae"], MODEL_ORDER.index(m), m) for m in MODEL_ORDER if bt[m].get("points", 0) >= 2]
    if scored:
        method = min(scored)[2]
        reason = f"Lowest backtest error (MAE) over {bt[method]['points']} past months."
        wape = bt[method]["wape_pct"]
        accuracy = max(0.1, 1 - (wape or 50) / 100)
    else:
        method = "weighted_moving_average" if len(y) >= 2 else "last_month"
        reason = "Too little history to compare models; using the most recent months."
        accuracy = 0.5
    value = MODELS[method](y)
    conf = max(0.05, min(0.95, accuracy * min(1.0, len(y) / 6)))
    return {"method": method, "value": money(value), "confidence": round(conf, 2), "backtest": bt, "reason": reason}


def category_forecast(txns: list[Txn], currency: str, full_months: list[date], exclude: set[str]) -> dict[str, Decimal]:
    """Mean of the last (up to) 3 complete months per CBS category; months without spending count as zero because
    they were tracked."""
    months = full_months[-3:]
    if not months:
        return {}
    out: dict[str, Decimal] = defaultdict(Decimal)
    for t in txns:
        if t.currency == currency and t.key not in exclude and month_start(t.day) in months:
            out[t.category] += t.amount
    return {c: money(v / len(months)) for c, v in out.items()}


def reconcile_to(parts: dict[str, Decimal], total: Decimal) -> dict[str, Decimal]:
    """Scale category parts so they add up exactly to total (largest-remainder rounding to the cent)."""
    base = sum(parts.values(), ZERO)
    if base <= 0 or total <= 0:
        return {k: ZERO for k in parts}
    raw = {k: v * total / base for k, v in parts.items()}
    floor = {k: (v * 100).to_integral_value(rounding="ROUND_FLOOR") / 100 for k, v in raw.items()}
    left = int(((total - sum(floor.values(), ZERO)) * 100).to_integral_value())
    for k in sorted(raw, key=lambda k: raw[k] - floor[k], reverse=True)[:max(0, left)]:
        floor[k] += CENT
    return {k: money(v) for k, v in floor.items()}


# ---------------------------------------------------------------- price intelligence
def price_intelligence(txns: list[Txn], observed: dict[int, dict] | None = None) -> list[dict]:
    """Per catalogue product (same product id = same pack size): previous / latest / average paid unit price and the
    change. An observed screen price is reported separately and labelled, never used as 'paid'."""
    by: dict[int, list[Txn]] = defaultdict(list)
    for t in txns:
        if t.product_id is not None and t.unit_price is not None:
            by[t.product_id].append(t)
    out = []
    for pid, rows in by.items():
        rows.sort(key=lambda t: t.day)
        latest, prev = rows[-1], rows[-2] if len(rows) > 1 else None
        avg = sum((t.unit_price for t in rows), ZERO) / len(rows)
        change = (round(float((latest.unit_price - prev.unit_price) / prev.unit_price * 100), 1)
                  if prev and prev.unit_price else None)
        obs = (observed or {}).get(pid)
        out.append({
            "product_id": pid, "name": latest.name, "category": latest.category, "purchases": len(rows),
            "previous_price": s(prev.unit_price) if prev else None, "latest_price": s(latest.unit_price),
            "average_price": s(avg), "change_pct": change,
            "significant": bool(change is not None and len(rows) >= 3 and abs(change) >= 5),
            "observed_price": obs, "price_kind": "historical (paid)",
        })
    return sorted(out, key=lambda r: (not r["significant"], -abs(r["change_pct"] or 0), r["name"]))


# ---------------------------------------------------------------- allocation
def suggest_allocation(budget: Decimal, savings: Decimal, needs: dict[str, Decimal], committed: Decimal = ZERO) -> dict:
    """Split (budget - savings) across categories from forecast needs. Essentials are kept whole first; discretionary
    and uncertain categories are scaled down if the money doesn't stretch. Every row reconciles to the budget:
    sum(allocations) + savings + unallocated == budget."""
    budget, savings = money(budget), money(max(savings, ZERO))
    spendable = budget - savings
    rows, notes = {}, []
    if spendable < 0:
        return {"budget": s(budget), "savings": s(savings), "allocations": [], "unallocated": s(ZERO), "insufficient": True,
                "shortfall": s(-spendable), "notes": ["The savings target is larger than the budget."]}
    ess = {c: v for c, v in needs.items() if NEED.get(c) == "essential"}
    rest = {c: v for c, v in needs.items() if NEED.get(c) != "essential"}
    ess_total, rest_total = sum(ess.values(), ZERO), sum(rest.values(), ZERO)
    insufficient = False
    if ess_total + rest_total <= spendable:
        rows = {**ess, **rest}
    elif ess_total <= spendable:
        rows = {**ess, **reconcile_to(rest, spendable - ess_total)}
        notes.append("Discretionary and uncertain categories were scaled down to fit the budget.")
    else:
        rows = {**reconcile_to(ess, spendable), **{c: ZERO for c in rest}}
        insufficient = True
        notes.append("Even essential spending is forecast above the budget.")
    rows = {c: money(v) for c, v in rows.items()}
    unallocated = spendable - sum(rows.values(), ZERO)
    shortfall = max(ZERO, ess_total + rest_total - spendable)
    if committed > 0 and committed > spendable:
        insufficient = True
        notes.append("Recurring commitments alone exceed the money available after savings.")
    explain = {}
    for c, v in rows.items():
        need = needs.get(c, ZERO)
        explain[c] = (f"Your average {c.lower()} spending is {s(need)} a month" if v == need else
                      f"Forecast {s(need)}, reduced to {s(v)} to fit the budget")
    return {
        "budget": s(budget), "savings": s(savings),
        "allocations": [{"category": c, "suggested": s(v), "forecast": s(needs.get(c, ZERO)), "need": NEED.get(c, "uncertain"),
                         "why": explain[c]} for c, v in sorted(rows.items(), key=lambda kv: (-kv[1], kv[0]))],
        "unallocated": s(unallocated), "insufficient": insufficient, "shortfall": s(shortfall), "notes": notes,
    }


# ---------------------------------------------------------------- monitoring
DEFAULT_THRESHOLDS = [70, 90, 100]


def monitor(*, month: date, today: date, actual_by_cat: dict[str, Decimal], budget: Decimal | None,
            allocations: dict[str, Decimal], forecast_month: Decimal | None, thresholds: list[int],
            upcoming: list[dict], average_month: Decimal | None, currency: str = "INR") -> dict:
    """Actual vs planned for the current month and alerts with stable keys (so the same event is shown once)."""
    from app.engines.chat import inr

    def fm(v: Decimal) -> str:
        return inr(money(v)) if currency == "INR" else f"{currency} {s(v)}"
    actual = sum(actual_by_cat.values(), ZERO)
    dim = days_in_month(month)
    elapsed = (today - month).days + 1
    remaining_frac = Decimal(max(0, dim - elapsed)) / Decimal(dim)
    # Progressive estimate: what's already confirmed plus the forecast for the part of the month still to come.
    projected = money(actual + (forecast_month or ZERO) * remaining_frac) if forecast_month is not None else None
    alerts = []
    key = month.isoformat()[:7]

    def alert(k: str, level: str, text: str, **data):
        alerts.append({"key": f"{key}:{k}", "level": level, "text": text, **data})

    cats = []
    for c in sorted(set(actual_by_cat) | set(allocations)):
        a, plan = actual_by_cat.get(c, ZERO), allocations.get(c)
        pct = round(float(a / plan * 100), 1) if plan else None
        cats.append({"category": c, "actual": s(a), "allocated": s(plan) if plan is not None else None,
                     "remaining": s(plan - a) if plan is not None else None, "utilization_pct": pct,
                     "variance": s(a - plan) if plan is not None else None})
        if pct is not None:
            hit = [th for th in sorted(thresholds) if pct >= th]
            if hit:
                th = hit[-1]
                alert(f"cat:{c}:{th}", "danger" if th >= 100 else "warning",
                      f"{c}: {pct}% of its allocation used" + (" (over budget)" if pct > 100 else ""), category=c, threshold=th)
    total = None
    if budget:
        util = round(float(actual / budget * 100), 1)
        total = {"budget": s(budget), "actual": s(actual), "remaining": s(budget - actual), "utilization_pct": util,
                 "variance": s(actual - budget), "overspent": s(max(ZERO, actual - budget))}
        hit = [th for th in sorted(thresholds) if util >= th]
        if hit:
            alert(f"total:{hit[-1]}", "danger" if hit[-1] >= 100 else "warning", f"{util}% of this month's budget is used.",
                  threshold=hit[-1])
        if projected is not None and projected > budget:
            alert("projection", "warning", f"At this pace the month may end at {fm(projected)}, above the budget of {fm(budget)}.",
                  projected=s(projected))
    if average_month and projected is not None and projected > average_month * Decimal("1.3") and actual > 0:
        alert("unusual", "info", f"This month is heading {round(float((projected / average_month - 1) * 100))}% above your "
              f"usual {fm(average_month)}.")
    for u in upcoming:
        if u.get("kind") == "recurring" and u.get("date") and 0 <= (date.fromisoformat(u["date"]) - today).days <= 7:
            alert(f"upcoming:{u['name']}:{u['date']}", "info", f"{u['name']} ({u['amount']}) is expected on {u['date']}.")
    return {"month": key, "actual": s(actual), "projected_month_end": s(projected), "elapsed_days": elapsed,
            "days_in_month": dim, "total": total, "categories": cats, "alerts": alerts}


# ---------------------------------------------------------------- scenarios
@dataclass
class Scenario:
    budget: Decimal | None = None
    savings: Decimal | None = None
    category_change_pct: dict[str, float] = field(default_factory=dict)   # -15 = spend 15% less
    price_change_pct: dict[str, float] = field(default_factory=dict)      # +5 = prices 5% higher ("*" = all)
    cancel_recurring: list[dict] = field(default_factory=list)            # [{name, monthly}]


def simulate(base_needs: dict[str, Decimal], base_budget: Decimal | None, base_savings: Decimal, sc: Scenario) -> dict:
    """Deterministic what-if over the forecast. Never touches actual records; nothing is saved here."""
    new = {}
    for c, v in base_needs.items():
        f = Decimal(1) + Decimal(str(sc.category_change_pct.get(c, 0))) / 100
        p = Decimal(1) + Decimal(str(sc.price_change_pct.get(c, sc.price_change_pct.get("*", 0)))) / 100
        new[c] = money(v * f * p)
    for r in sc.cancel_recurring:
        new["Subscriptions"] = money(max(ZERO, new.get("Subscriptions", ZERO) - Decimal(str(r.get("monthly") or 0))))
    base_total, new_total = sum(base_needs.values(), ZERO), sum(new.values(), ZERO)
    budget = sc.budget if sc.budget is not None else base_budget
    savings = sc.savings if sc.savings is not None else base_savings
    return {
        "current": {"budget": s(base_budget), "savings": s(base_savings), "projected_spending": s(base_total)},
        "scenario": {"budget": s(budget), "savings": s(savings), "projected_spending": s(new_total)},
        "expected_change": s(new_total - base_total),  # negative = you'd spend less
        "categories": [{"category": c, "current": s(base_needs.get(c, ZERO)), "scenario": s(new.get(c, ZERO)),
                        "change": s(new.get(c, ZERO) - base_needs.get(c, ZERO))} for c in sorted(set(base_needs) | set(new))],
        "fits_budget": None if not budget else bool(new_total + savings <= budget),
        "headroom": s(budget - savings - new_total) if budget else None,
        "allocation": suggest_allocation(budget, savings, new) if budget else None,
    }


# ---------------------------------------------------------------- year to date
def annual(txns: list[Txn], currency: str, tracking_start: date | None, today: date, targets: dict[date, Decimal]) -> dict:
    """1 January of this year to today, confirmed spending only. Nothing is extrapolated: the current month is the
    amount so far, months before tracking have no data (not zero)."""
    jan = date(today.year, 1, 1)
    series = [m for m in monthly_series(txns, currency, tracking_start, today, today.month) if m["month"] >= jan]
    ytd = [t for t in txns if t.currency == currency and jan <= t.day <= today]
    full = [m for m in series if m["coverage"] == "full"]
    by_cat: dict[str, Decimal] = defaultdict(Decimal)
    for t in ytd:
        by_cat[t.category] += t.amount
    total = sum((t.amount for t in ytd), ZERO)
    hi = max(full, key=lambda m: m["total"], default=None)
    lo = min(full, key=lambda m: m["total"], default=None)
    return {
        "from": jan.isoformat(), "to": today.isoformat(), "currency": currency,
        "total": s(total), "transactions": len(ytd),
        "months": [{"month": m["month"].isoformat()[:7], "total": s(m["total"]) if m["coverage"] != "not_tracked" else None,
                    "coverage": m["coverage"], "target": s(targets.get(m["month"])) if targets.get(m["month"]) is not None else None,
                    "variance": s(m["total"] - targets[m["month"]]) if (targets.get(m["month"]) is not None and m["coverage"] != "not_tracked") else None}
                   for m in series],
        "average_full_month": s(sum((m["total"] for m in full), ZERO) / len(full)) if full else None,
        "full_months": len(full), "tracked_months": len([m for m in series if m["coverage"] != "not_tracked"]),
        "highest_month": {"month": hi["month"].isoformat()[:7], "total": s(hi["total"])} if hi else None,
        "lowest_month": {"month": lo["month"].isoformat()[:7], "total": s(lo["total"])} if lo else None,
        "by_category": [{"category": c, "total": s(v), "share_pct": round(float(v / total * 100), 1) if total else None}
                        for c, v in sorted(by_cat.items(), key=lambda kv: (-kv[1], kv[0]))],
    }


# ---------------------------------------------------------------- conditional budget tips
MIN_FULL_MONTHS_FOR_TIPS = 2


def budget_tips(*, today: date, monitor_out: dict, budget: Decimal | None, allocations: dict[str, Decimal], full_months: int,
                forecast_confidence: float, upcoming: list[dict], currency: str) -> list[dict]:
    """Deterministic, explainable tips. Each appears only when its condition holds on the customer's own data and
    carries: the condition, the figures, why it appeared, a practical action and the data period. No condition, no tip.
    Forecast-based tips (pace, at risk, below target) need MIN_FULL_MONTHS_FOR_TIPS complete months; facts that need no
    forecast (category over its allocation, a recurring payment due) are shown regardless."""
    month = month_start(today)
    from app.engines.chat import inr  # ₹1,23,456 grouping, shared with the chat

    def fm(v: Decimal) -> str:  # money in sentences; figures stay plain decimals for the UI to format
        return inr(money(v)) if currency == "INR" else f"{currency} {s(v)}"
    period = f"{month.isoformat()} to {today.isoformat()}"
    dim = days_in_month(month)
    days_left = max(0, dim - today.day)
    actual = Decimal(monitor_out["actual"])
    projected = Decimal(monitor_out["projected_month_end"]) if monitor_out.get("projected_month_end") else None
    tips: list[dict] = []

    def tip(tid: str, condition: str, title: str, why: str, action: str, **figures):
        tips.append({"id": f"{month.isoformat()[:7]}:{tid}", "condition": condition, "title": title, "why": why, "action": action,
                     "figures": {k: (s(v) if isinstance(v, Decimal) else v) for k, v in figures.items()}, "period": period,
                     "currency": currency})

    enough = full_months >= MIN_FULL_MONTHS_FOR_TIPS and projected is not None
    # 2. category over its allocation (a fact; needs an allocation)
    for c in monitor_out["categories"]:
        if c["allocated"] is not None and Decimal(c["actual"]) > Decimal(c["allocated"]):
            over = Decimal(c["actual"]) - Decimal(c["allocated"])
            tip(f"category:{c['category']}", "category_over_allocation", f"{c['category']} is over its allocation",
                f"You allocated {fm(Decimal(c['allocated']))} to {c['category']} and have spent {fm(Decimal(c['actual']))}.",
                f"Hold further {c['category'].lower()} purchases this month, or move {fm(over)} from a category with room.",
                category=c["category"], allocated=Decimal(c["allocated"]), actual=Decimal(c["actual"]), exceeded_by=over)
    # 3. a recurring payment due before the month ends (confirmed by you, or likely by the existing evidence rules)
    month_end = add_months(month, 1) - timedelta(days=1)
    for u in upcoming:
        if u.get("kind") != "recurring" or not u.get("date"):
            continue
        when = date.fromisoformat(u["date"])
        if not (today <= when <= month_end) or u.get("currency") != currency:
            continue
        amount = Decimal(str(u["amount"]))
        after = (budget - actual - amount) if budget else None
        tip(f"recurring:{u['name']}:{u['date']}", "upcoming_recurring_payment", f"{u['name']} is due on {u['date']}",
            f"It is {u['status']} from your payment history ({round(u['confidence'] * 100)}% confidence).",
            "Keep this amount aside so it doesn't come as a surprise." + (" The remaining budget below already allows for it." if budget else ""),
            name=u["name"], amount=amount, expected_date=u["date"], **({"remaining_after_payment": after} if after is not None else {}))
    if not enough:
        return [{"id": f"{month.isoformat()[:7]}:insufficient", "condition": "insufficient_data", "title": "Not enough data yet",
                 "why": f"Budget recommendations need at least {MIN_FULL_MONTHS_FOR_TIPS} complete months of confirmed spending "
                        f"(you have {full_months}).",
                 "action": "Keep the recorder on while you shop; confirmed purchases build the history.",
                 "text": "Not enough confirmed spending data to generate a reliable budget recommendation yet.",
                 "figures": {"complete_months": full_months}, "period": period, "currency": currency}, *tips]
    if not budget:
        return tips
    remaining = budget - actual
    daily = (max(ZERO, remaining) / days_left) if days_left else None
    if projected > budget:  # 1. pace above target
        tip("pace", "spending_pace_above_target", "At this pace the month ends above your budget",
            f"Spent so far plus the forecast for the remaining {days_left} days comes to {fm(projected)} (forecast confidence "
            f"{round(forecast_confidence * 100)}%).",
            (f"You're already {fm(-remaining)} over the budget: hold non-essential purchases for the rest of the month."
             if remaining <= 0 else
             f"Keeping to about {fm(daily)} a day for the rest of the month would end on budget." if daily is not None
             else "This is the last day of the month."),
            current=actual, expected_month_end=projected, above_target_by=projected - budget, days_remaining=days_left,
            suggested_daily_limit=daily)
    elif projected >= budget * Decimal("0.9"):  # 4. at risk
        tip("at_risk", "budget_target_at_risk", "Your budget is at risk",
            f"The month is forecast to end at {fm(projected)}, within 10% of your {fm(budget)} budget.",
            f"A maximum of about {fm(daily)} a day keeps you within budget." if daily is not None else "This is the last day of the month.",
            remaining=remaining, days_remaining=days_left, recommended_max_daily=daily, expected_month_end_position=budget - projected)
    elif projected <= budget * Decimal("0.75") and today.day >= 10:  # 5. comfortably below
        tip("below", "spending_below_target", "You're comfortably within budget",
            f"The month is forecast to end at {fm(projected)}, {fm(budget - projected)} under your {fm(budget)} budget.",
            "Nothing to change. If it stays this way, the difference can go to your savings target.",
            expected_month_end=projected, under_budget_by=budget - projected)
    return tips
