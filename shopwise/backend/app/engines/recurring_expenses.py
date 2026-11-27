"""Recurring payments (subscriptions, regular bills) found in the customer's CONFIRMED screen transactions.

Deterministic interval and amount analysis with a documented confidence score. There is no labelled data to train a
model on, so this is not presented as a trained classifier. Every result carries its evidence.

Rules
* One payment is never recurring. Two payments one standard billing interval apart with the same amount are only
  "possible". Three or more payments at a consistent interval are "likely".
* Irregular gaps are not recurring. Two payments 15 days apart are not a pattern.
* Subscriptions/payments are grouped by merchant; ordinary purchases by merchant AND product, so a merchant you shop
  at often is not mistaken for a subscription.
* Variable amounts are allowed for subscriptions/payments when the timing is strongly regular (4+ payments).
* The next payment date is computed from the last observed date plus the interval, never invented. If it is already
  well past, the pattern is flagged as possibly stopped instead of being rolled forward.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

# name, nominal days, tolerance days, months to add (0 = add days)
INTERVALS = [
    ("weekly", 7.0, 2.0, 0),
    ("monthly", 30.44, 4.0, 1),
    ("quarterly", 91.3, 8.0, 3),
    ("half_yearly", 182.6, 12.0, 6),
    ("yearly", 365.25, 20.0, 12),
]
AMOUNT_TOLERANCE = Decimal("0.10")  # max 10% spread counts as "the same amount"
_STOP = {"payment", "payments", "pvt", "ltd", "inc", "llc", "india", "online", "com", "in", "www", "subscription", "the"}


@dataclass(frozen=True)
class Txn:
    id: int
    kind: str          # purchase | subscription | payment
    merchant: str
    description: str
    amount: Decimal
    currency: str
    day: date
    category: str | None = None


def _norm(text: str) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP]
    return " ".join(words)


def group_key(t: Txn) -> str:
    if t.kind == "purchase":
        return f"purchase:{_norm(t.merchant)}:{_norm(t.description)}"
    return f"bill:{_norm(t.merchant)}"


def classify_interval(days: float) -> tuple[str, float, float, int] | None:
    for name, nominal, tol, months in INTERVALS:
        if abs(days - nominal) <= tol:
            return name, nominal, tol, months
    return None


def add_interval(last: date, months: int, days: float) -> date:
    if not months:
        return last + timedelta(days=round(days))
    y, m = divmod(last.month - 1 + months, 12)
    year, month = last.year + y, m + 1
    for day in (last.day, 30, 29, 28):  # clamp to month end
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise AssertionError("unreachable")


def _consistent(amounts: list[Decimal]) -> bool:
    lo, hi = min(amounts), max(amounts)
    return lo > 0 and (hi - lo) / lo <= AMOUNT_TOLERANCE


def detect(transactions: list[Txn], today: date) -> list[dict]:
    groups: dict[tuple[str, str], list[Txn]] = defaultdict(list)
    for t in transactions:
        groups[(group_key(t), t.currency)].append(t)

    found = []
    for (key, currency), txns in groups.items():
        txns.sort(key=lambda t: (t.day, t.id))
        # Several payments on the same day are one occurrence for timing purposes.
        days = sorted({t.day for t in txns})
        if len(days) < 2:
            continue
        gaps = [(b - a).days for a, b in zip(days, days[1:])]
        amounts = [t.amount for t in txns]
        same_amount = _consistent(amounts)
        median_gap = statistics.median(gaps)
        interval = classify_interval(median_gap)
        bill = not key.startswith("purchase:")
        n = len(days)

        if n == 2:
            if interval is None or not same_amount:
                continue  # two payments at a non-billing gap (or different amounts): could be unrelated
            status, confidence = "possible", 0.4
        else:
            cv = statistics.pstdev(gaps) / median_gap if median_gap else 1.0
            if interval is not None:
                _, nominal, tol, _ = interval
                on_time = sum(abs(g - nominal) <= tol for g in gaps) / len(gaps)
                if on_time < 0.75:
                    continue  # irregular
            elif cv < 0.15 and median_gap >= 5:
                interval = ("custom", median_gap, median_gap * 0.15, 0)
            else:
                continue  # irregular
            if not same_amount and not (bill and n >= 4):
                continue  # varying amounts only count for regular bills with strong timing
            status = "likely"
            confidence = (0.6 + 0.1 * min(n - 3, 2) + (0.1 if same_amount else 0) + (0.05 if bill else 0)
                          - min(0.15, cv))

        name, nominal, tol, months = interval
        last = days[-1]
        interval_days = nominal if name != "custom" else float(median_gap)
        next_payment = add_interval(last, months, interval_days)
        overdue = (today - next_payment).days > max(tol, interval_days * 0.5)
        if overdue:
            confidence -= 0.2
        confidence = round(max(0.2, min(0.97, confidence)), 2)
        amount = statistics.median(amounts) if same_amount else amounts[-1]
        category = Counter(t.category for t in txns if t.category).most_common(1)
        reason = (f"{n} payments about every {round(interval_days)} days"
                  + ("" if same_amount else ", amount varies")
                  + (" — the expected payment hasn't been seen, it may have stopped" if overdue else ""))
        found.append({
            "group_key": key,
            "merchant": txns[-1].merchant,
            "expense_name": txns[-1].description if not bill else txns[-1].merchant,
            "category": category[0][0] if category else None,
            "amount": Decimal(amount).quantize(Decimal("0.01")),
            "currency": currency,
            "billing_interval": name,
            "interval_days": round(interval_days, 2),
            "last_payment_date": last,
            "estimated_next_payment": None if overdue else next_payment,
            "occurrence_count": n,
            "confidence": confidence,
            "confidence_label": "high" if confidence >= 0.8 else "medium" if confidence >= 0.6 else "low",
            "detection_status": status,
            "evidence": {
                "payments": [{"date": t.day.isoformat(), "amount": str(t.amount), "transaction_id": t.id} for t in txns],
                "gaps_days": gaps,
                "same_amount": same_amount,
                "kind": "bill" if bill else "repeat_purchase",
                "may_have_stopped": overdue,
                "reason": reason,
            },
        })
    return sorted(found, key=lambda r: (-r["confidence"], r["merchant"]))


# Monthly equivalent of a recurring amount, for commitments (kept separate from actual spending).
def monthly_equivalent(amount: Decimal, interval_days: float) -> Decimal:
    return (amount * Decimal(str(30.44 / interval_days))).quantize(Decimal("0.01"))
