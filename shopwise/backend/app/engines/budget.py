"""Monthly budget forecast.

Predicted monthly expense = sum(expected quantity x estimated unit price) over
the included items. Expected purchase dates step forward from the predicted
next purchase by the median interval; the expected quantity for the month is
(occurrences in the month) x (median quantity per purchase).

Price: the last price the customer paid (`last_paid`); otherwise the current
catalogue price (`catalog`). Items whose price could only be guessed are
marked `estimate`.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from app.engines.recurring import Pattern

TWO = Decimal("0.01")


def money(value: Decimal | float) -> Decimal:
    return Decimal(str(value)).quantize(TWO, rounding=ROUND_HALF_UP)


def next_month(today: date) -> date:
    return date(today.year + (today.month == 12), today.month % 12 + 1, 1)


def month_end(first: date) -> date:
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


@dataclass(frozen=True)
class ProductInfo:
    id: int
    name: str
    group: str
    category_slug: str
    unit: str
    price: Decimal
    rating: float
    tags: tuple[str, ...]


@dataclass
class ForecastItem:
    product: ProductInfo
    pattern: Pattern
    expected_dates: list[date]
    expected_quantity: float
    unit_price: Decimal
    price_source: str
    estimated_cost: Decimal
    included: bool
    savings: dict | None = None
    evidence: dict = field(default_factory=dict)


def expected_dates(pattern: Pattern, start: date, end: date, today: date) -> list[date]:
    if pattern.next_expected_at is None or not pattern.median_interval_days:
        return []
    step = timedelta(days=pattern.median_interval_days)
    t = pattern.next_expected_at
    today_dt = datetime.combine(today, time(), tzinfo=t.tzinfo or timezone.utc)
    if t < today_dt:  # overdue: expected as soon as possible
        t = today_dt
    out = []
    while t.date() <= end:
        if t.date() >= start:
            out.append(t.date())
        t += step
    return out


def cheaper_alternative(product: ProductInfo, catalog: list[ProductInfo]) -> ProductInfo | None:
    candidates = [
        c for c in catalog
        if c.id != product.id and c.category_slug == product.category_slug and c.unit == product.unit
        and c.price < product.price and c.rating >= product.rating - 0.4
        and c.tags[:1] == product.tags[:1]
    ]
    return min(candidates, key=lambda c: c.price, default=None)


def forecast(
    patterns: list[tuple[ProductInfo, Pattern]], catalog: list[ProductInfo], today: date
) -> tuple[date, list[ForecastItem]]:
    start = next_month(today)
    end = month_end(start)
    items = []
    for product, pattern in patterns:
        if pattern.classification == "one_time":
            continue
        dates = expected_dates(pattern, start, end, today)
        if pattern.last_unit_price is not None and pattern.last_unit_price > 0:
            unit_price, source = money(pattern.last_unit_price), "last_paid"
        elif product.price > 0:
            unit_price, source = money(product.price), "catalog"
        else:
            unit_price, source = Decimal("0.00"), "estimate"
        quantity = len(dates) * pattern.median_quantity
        cost = money(unit_price * Decimal(str(quantity)))
        savings = None
        alt = cheaper_alternative(product, catalog)
        if alt and quantity:
            saved = money((unit_price - alt.price) * Decimal(str(quantity)))
            if saved > 0:
                savings = {"product_id": alt.id, "name": alt.name, "unit_price": str(money(alt.price)),
                           "monthly_saving": str(saved)}
        items.append(
            ForecastItem(
                product=product,
                pattern=pattern,
                expected_dates=dates,
                expected_quantity=quantity,
                unit_price=unit_price,
                price_source=source,
                estimated_cost=cost,
                included=bool(dates) and pattern.classification in ("confirmed", "likely"),
                savings=savings,
                evidence={
                    "purchase_dates": pattern.purchase_dates,
                    "intervals_days": pattern.intervals_days,
                    "median_interval_days": pattern.median_interval_days,
                    "median_quantity": pattern.median_quantity,
                    "lapsed": pattern.lapsed,
                    "catalog_price": str(money(product.price)),
                },
            )
        )
    items.sort(key=lambda i: (not i.included, i.expected_dates[0] if i.expected_dates else date.max))
    return start, items


def category_totals(items: list[ForecastItem]) -> dict[str, str]:
    totals: dict[str, Decimal] = {}
    for item in items:
        if item.included:
            totals[item.product.group] = totals.get(item.product.group, Decimal(0)) + item.estimated_cost
    return {k: str(money(v)) for k, v in sorted(totals.items(), key=lambda kv: kv[1], reverse=True)}


def budget_status(total: Decimal, budget: Decimal | None) -> str:
    if not budget:
        return "no_budget"
    if total > budget:
        return "over_budget"
    if total >= budget * Decimal("0.9"):
        return "approaching_limit"
    return "within_budget"
