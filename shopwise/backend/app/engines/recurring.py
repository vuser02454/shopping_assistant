"""Recurring purchase detection over completed purchases only.

Purchases of one product on the same day count as one purchase occasion.
Classification (n = purchase occasions, cv = interval std / mean):

* one_time   n == 1 (never recurring after a single purchase)
* uncertain  n == 2, or irregular intervals (cv > 0.45), or lapsed
* likely     n >= 3 and cv <= 0.45
* confirmed  n >= 4 and cv <= 0.3

A pattern is *lapsed* when the time since the last purchase exceeds 2.5x the
median interval; a lapsed pattern drops one level and its confidence halves.
The median interval (not the mean) drives the prediction so one skipped or
early purchase does not distort it.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

LEVELS = ("one_time", "uncertain", "likely", "confirmed")


@dataclass(frozen=True)
class PurchaseLine:
    purchased_at: datetime
    quantity: int
    unit_price: Decimal


@dataclass(frozen=True)
class Pattern:
    classification: str
    purchase_count: int
    median_interval_days: float | None
    interval_cv: float | None
    median_quantity: float
    last_purchased_at: datetime
    next_expected_at: datetime | None
    confidence: float
    last_unit_price: Decimal
    lapsed: bool
    intervals_days: list[float]
    purchase_dates: list[str]


def detect(lines: list[PurchaseLine], now: datetime) -> Pattern:
    if not lines:
        raise ValueError("detect() needs at least one purchase")
    occasions: dict[str, list[PurchaseLine]] = {}
    for line in sorted(lines, key=lambda l: l.purchased_at):
        occasions.setdefault(line.purchased_at.date().isoformat(), []).append(line)
    days = sorted(occasions)
    firsts = [occasions[d][0].purchased_at for d in days]
    quantities = [sum(l.quantity for l in occasions[d]) for d in days]
    last_line = max(lines, key=lambda l: l.purchased_at)
    n = len(days)
    intervals = [(b - a).total_seconds() / 86400 for a, b in zip(firsts, firsts[1:])]

    if n == 1:
        return Pattern("one_time", 1, None, None, float(quantities[0]), firsts[-1], None, 0.0,
                       last_line.unit_price, False, [], days)

    median = statistics.median(intervals)
    mean = statistics.fmean(intervals)
    cv = statistics.pstdev(intervals) / mean if mean > 0 and len(intervals) > 1 else (0.0 if n == 2 else 1.0)
    if n == 2:
        level = "uncertain"
    elif n >= 4 and cv <= 0.3:
        level = "confirmed"
    elif cv <= 0.45:
        level = "likely"
    else:
        level = "uncertain"

    since_last = (now - firsts[-1]).total_seconds() / 86400
    lapsed = median > 0 and since_last > 2.5 * median
    regularity = max(0.0, 1 - min(cv, 1.0))
    count_factor = min(1.0, (n - 1) / 5)
    confidence = 0.5 * count_factor + 0.5 * regularity
    if n == 2:
        confidence = min(confidence, 0.35)  # a single interval is weak evidence
    if lapsed:
        level = LEVELS[max(1, LEVELS.index(level) - 1)]
        confidence *= 0.5

    return Pattern(
        classification=level,
        purchase_count=n,
        median_interval_days=round(median, 2),
        interval_cv=round(cv, 3),
        median_quantity=float(statistics.median(quantities)),
        last_purchased_at=firsts[-1],
        next_expected_at=firsts[-1] + timedelta(days=median),
        confidence=round(confidence, 3),
        last_unit_price=last_line.unit_price,
        lapsed=lapsed,
        intervals_days=[round(i, 1) for i in intervals],
        purchase_dates=days,
    )
