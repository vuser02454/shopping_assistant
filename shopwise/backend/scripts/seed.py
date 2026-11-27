"""Seed the catalogue and the demo accounts.

Demo data is labelled: customers have is_demo=True and their purchases have
source='seed_demo'. Dates are relative to today so the forecast is always for
next month.

  Asha (demo)  ~6 months of grocery / personal-care history with real
               recurring patterns, a few irregular and one-time purchases.
  Rohan (demo) a new customer with no history (cold start).

Usage: .venv/bin/python -m scripts.seed [--reset-demo]
"""

from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, select

from app import db as dbmod
from app.catalog_data import CATEGORIES, PRODUCTS
from app.models import ActivityEvent, Customer, Product, ProductCategory, Purchase, new_id

ASHA, ROHAN = "demo_asha", "demo_rohan"

# sku, interval days, jitter days, quantity, purchases back, price history (oldest -> newest)
RECURRING = [
    ("MLK-1L", 7, 1, 2, 26, [56, 58, 60]),
    ("EGG-12", 10, 1, 1, 18, [76, 80]),
    ("RCE-5KG", 30, 2, 1, 6, [340, 350]),
    ("OIL-1L", 30, 2, 1, 6, [170, 180]),
    ("NUT-WHEY", 30, 3, 1, 5, [1150, 1200]),
    ("SHP-340", 60, 3, 1, 3, [210, 220]),
]
IRREGULAR = [("CFE-200", [5, 18, 80, 150]), ("TPS-150", [20, 95])]  # days ago
ONE_TIME = [("RUN-STRIDE", 120), ("HP-WL", 85), ("FIT-MAT", 64)]


def seed_catalog(db) -> None:
    cats = {c.slug: c for c in db.scalars(select(ProductCategory))}
    for slug, name, group, related in CATEGORIES:
        cat = cats.get(slug) or ProductCategory(slug=slug)
        cat.name, cat.group, cat.related = name, group, related
        db.add(cat)
    db.flush()
    cats = {c.slug: c for c in db.scalars(select(ProductCategory))}
    existing = {p.sku: p for p in db.scalars(select(Product))}
    for sku, name, brand, cat, price, unit, tags, rating, count, sold, image, consumable in PRODUCTS:
        p = existing.get(sku) or Product(sku=sku, units_sold=sold)
        p.name, p.brand, p.category_id, p.price, p.unit = name, brand, cats[cat].id, Decimal(price), unit
        p.tags, p.rating, p.rating_count, p.image, p.is_consumable = tags, rating, count, image, consumable
        db.add(p)
    db.commit()


def seed_demo(db, reset: bool) -> None:
    if reset:
        db.execute(delete(Customer).where(Customer.id.in_([ASHA, ROHAN])))
        db.commit()
    if db.get(Customer, ASHA):
        print("Demo customers already exist (use --reset-demo to rebuild).")
        return
    rng = random.Random(42)
    products = {p.sku: p for p in db.scalars(select(Product))}
    db.add_all([
        Customer(id=ASHA, kind="registered", display_name="Asha (demo)", is_demo=True),
        Customer(id=ROHAN, kind="registered", display_name="Rohan (demo, new customer)", is_demo=True),
    ])
    db.flush()
    now = datetime.now(timezone.utc).replace(hour=10, minute=0, second=0, microsecond=0)
    purchases: list[tuple[datetime, str, int, Decimal]] = []

    for sku, interval, jitter, qty, count, prices in RECURRING:
        t = now - timedelta(days=rng.randint(1, max(2, interval // 2)))  # most recent purchase
        for i in range(count):
            price = prices[min(len(prices) - 1, (count - 1 - i) * len(prices) // count)]
            purchases.append((t, sku, qty, Decimal(price)))
            t -= timedelta(days=interval + (0, jitter, 0, -jitter)[i % 4])
    for sku, days_ago in IRREGULAR:
        for d in days_ago:
            purchases.append((now - timedelta(days=d), sku, 1, products[sku].price))
    for sku, days_ago in ONE_TIME:
        purchases.append((now - timedelta(days=days_ago), sku, 1, products[sku].price))

    # Group purchases on the same day into one order.
    orders: dict[str, str] = {}
    for at, sku, qty, price in sorted(purchases):
        day = at.date().isoformat()
        order_id = orders.setdefault(day, new_id()[:12])
        db.add(Purchase(customer_id=ASHA, order_id=order_id, product_id=products[sku].id, quantity=qty,
                        unit_price=price, purchased_at=at, source="seed_demo"))
        db.add(ActivityEvent(customer_id=ASHA, event_type="purchase", product_id=products[sku].id,
                             category_id=products[sku].category_id, source="seed_demo", created_at=at,
                             attributes={"seeded": True}))
    db.commit()
    print(f"Seeded {len(purchases)} demo purchases for Asha across {len(orders)} orders.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset-demo", action="store_true")
    args = parser.parse_args()
    db = dbmod.session()
    try:
        seed_catalog(db)
        print(f"Catalogue: {len(PRODUCTS)} products in {len(CATEGORIES)} categories.")
        seed_demo(db, args.reset_demo)
    finally:
        db.close()


if __name__ == "__main__":
    main()
