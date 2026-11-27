"""Monthly expense figures from the customer's screen transactions. Pure, deterministic, unit-tested.

* Actual spending = CONFIRMED transactions only. Pending, cancelled and refunded rows never count; cart and wishlist
  values are reported separately and never added to spending.
* Each currency is calculated on its own; different currencies are never added together.
* Recurring commitments and upcoming payments are forecasts and kept apart from actual spending.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.engines.recurring_expenses import monthly_equivalent

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Tx:
    id: int
    kind: str
    status: str
    merchant: str
    category: str | None
    amount: Decimal
    currency: str
    day: date


def month_start(d: date) -> date:
    return d.replace(day=1)


def add_months(first: date, n: int) -> date:
    y, m = divmod(first.month - 1 + n, 12)
    return date(first.year + y, m + 1, 1)


def _money(v: Decimal) -> str:
    return str(v.quantize(CENT))


def _ranked(totals: dict[str, Decimal]) -> list[dict]:
    return [{"name": k, "total": _money(v)} for k, v in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))]


def summarize(txs: list[Tx], month: date, today: date, *, cart: dict[str, Decimal], wishlist: dict[str, Decimal],
              recurring: list[dict], history_months: int = 6) -> dict:
    first = month_start(month)
    nxt = add_months(first, 1)
    prev = add_months(first, -1)
    currencies = sorted({t.currency for t in txs} | set(cart) | set(wishlist) | {r["currency"] for r in recurring}) or ["INR"]
    out = {}
    for cur in currencies:
        mine = [t for t in txs if t.currency == cur]
        confirmed = [t for t in mine if t.status == "confirmed"]
        this = [t for t in confirmed if first <= t.day < nxt]
        last = [t for t in confirmed if prev <= t.day < first]
        total = sum((t.amount for t in this), Decimal(0))
        prev_total = sum((t.amount for t in last), Decimal(0))
        by_cat: dict[str, Decimal] = defaultdict(Decimal)
        by_merchant: dict[str, Decimal] = defaultdict(Decimal)
        daily: dict[date, Decimal] = defaultdict(Decimal)
        weekly: dict[date, Decimal] = defaultdict(Decimal)
        for t in this:
            by_cat[t.category or "Uncategorised"] += t.amount
            by_merchant[t.merchant] += t.amount
            daily[t.day] += t.amount
            weekly[t.day - timedelta(days=t.day.weekday())] += t.amount  # weeks start on Monday
        history = []
        for i in range(history_months - 1, -1, -1):
            m0 = add_months(first, -i)
            m1 = add_months(m0, 1)
            history.append({"month": m0.isoformat()[:7],
                            "total": _money(sum((t.amount for t in confirmed if m0 <= t.day < m1), Decimal(0)))})
        refunded = [t for t in mine if t.status == "refunded" and first <= t.day < nxt]
        pending = [t for t in mine if t.status == "pending_confirmation"]

        active_recurring = [r for r in recurring if r["currency"] == cur and r.get("user_decision") != "dismissed"
                            and (r["detection_status"] == "likely" or r.get("user_decision") == "confirmed")]
        commitment = sum((monthly_equivalent(Decimal(str(r["amount"])), r["interval_days"]) for r in active_recurring), Decimal(0))
        horizon = today + timedelta(days=30)
        upcoming = sorted(
            ({"merchant": r["merchant"], "name": r["expense_name"], "amount": _money(Decimal(str(r["amount"]))),
              "date": r["estimated_next_payment"].isoformat()}
             for r in active_recurring
             if r.get("estimated_next_payment") and today <= r["estimated_next_payment"] <= horizon),
            key=lambda u: u["date"])

        purchases = [t for t in this if t.kind == "purchase"]
        out[cur] = {
            "total_spending": _money(total),
            "confirmed_count": len(this),
            "confirmed_purchases": len(purchases),
            "average_transaction": _money(total / len(this)) if this else None,
            "top_category": _ranked(by_cat)[0]["name"] if by_cat else None,
            "top_merchant": _ranked(by_merchant)[0]["name"] if by_merchant else None,
            "by_category": _ranked(by_cat),
            "by_merchant": _ranked(by_merchant),
            "daily": [{"date": d.isoformat(), "total": _money(v)} for d, v in sorted(daily.items())],
            "weekly": [{"week_start": d.isoformat(), "total": _money(v)} for d, v in sorted(weekly.items())],
            "history": history,
            "previous_month_total": _money(prev_total),
            "change_vs_previous_pct": round(float((total - prev_total) / prev_total * 100), 1) if prev_total > 0 else None,
            "refunded_this_month": _money(sum((t.amount for t in refunded), Decimal(0))),
            "pending_confirmation": {"count": len(pending), "total": _money(sum((t.amount for t in pending), Decimal(0)))},
            "recurring_monthly_commitment": _money(commitment),
            "recurring_count": len(active_recurring),
            "upcoming_payments": upcoming,
            "upcoming_total": _money(sum((Decimal(u["amount"]) for u in upcoming), Decimal(0))),
            "cart_value": _money(cart.get(cur, Decimal(0))),
            "wishlist_value": _money(wishlist.get(cur, Decimal(0))),
        }
    primary = max(out, key=lambda c: (Decimal(out[c]["total_spending"]), c == "INR"))
    return {"month": first.isoformat()[:7], "primary_currency": primary, "currencies": out}


def insight_facts(summary: dict, recurring: list[dict]) -> list[dict]:
    """Facts (with template sentences) for the insights engine; Gemini may only reword them."""
    from app.engines.chat import inr  # ₹1,23,456 formatting, shared with the chat

    cur = summary["primary_currency"]
    s = summary["currencies"][cur]
    fmt = (lambda v: inr(v)) if cur == "INR" else (lambda v: f"{cur} {Decimal(v).normalize():f}")
    facts = []

    def add(kind: str, text: str, **numbers):
        facts.append({"id": f"exp-{len(facts) + 1}", "kind": kind, "text": text, "numbers": numbers})

    change = s["change_vs_previous_pct"]
    if change is not None and change != 0:
        add("spending_change", f"You spent {abs(change)}% {'more' if change > 0 else 'less'} this month than last month "
            f"({fmt(s['total_spending'])} vs {fmt(s['previous_month_total'])}).", change=abs(change),
            total=s["total_spending"], previous=s["previous_month_total"])
    if s["top_category"]:
        add("top_category", f"Your biggest spending category this month is {s['top_category']}.")
    active = [r for r in recurring if r["currency"] == cur and r.get("user_decision") != "dismissed"
              and (r["detection_status"] == "likely" or r.get("user_decision") == "confirmed")]
    if active:
        add("recurring", f"You have {len(active)} likely recurring payment{'s' if len(active) != 1 else ''}, about "
            f"{fmt(s['recurring_monthly_commitment'])} a month.", count=len(active), amount=s["recurring_monthly_commitment"])
    if s["upcoming_payments"]:
        u = s["upcoming_payments"][0]
        add("upcoming", f"Your next expected payment is {u['name']} ({fmt(u['amount'])}) on {u['date']}.",
            amount=u["amount"], date=u["date"])
    if Decimal(s["cart_value"]) > 0:
        add("cart", f"You have {fmt(s['cart_value'])} worth of products in carts you've been shopping.", amount=s["cart_value"])
    if s["pending_confirmation"]["count"]:
        n = s["pending_confirmation"]["count"]
        add("pending", f"{n} purchase{'s' if n != 1 else ''} spotted on screen {'are' if n != 1 else 'is'} waiting for your "
            "confirmation and not counted yet.", count=n)
    return facts
