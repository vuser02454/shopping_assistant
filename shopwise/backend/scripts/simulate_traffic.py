"""Simulated shoppers for the Flagsmith experiment. CLEARLY SIMULATED, NOT REAL CUSTOMERS.

Each shopper makes real HTTP requests to the running ShopWise API, which
evaluates the Flagsmith flag and sends exposures and events. Shoppers are
stored with is_simulated=True and shown as simulated in the admin dashboard.

The shopper model does not know its variant. It has a hidden interest
(one category group), browses a few products in that group, then looks at the
recommendations it is served: a recommendation matching its interest is
clicked with P_CLICK_MATCH, any other with P_CLICK_OTHER. The same
probabilities apply to every shopper, so any difference between variations
comes from what each variation recommended.

Usage: .venv/bin/python -m scripts.simulate_traffic --users 300 [--api http://localhost:8300]
"""

from __future__ import annotations

import argparse
import random
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.config import get_settings

GROUPS = ["Fitness", "Gaming", "Electronics", "Groceries", "Personal Care"]
P_CLICK_MATCH, P_CLICK_OTHER = 0.30, 0.04
P_CART, P_CHECKOUT = 0.40, 0.50


def shopper(api: str, key: str, products: dict[str, list[dict]], index: int, seed: int) -> dict[str, int]:
    rng = random.Random(seed * 100_003 + index)
    headers = {"X-Session-Id": f"sim-{uuid.uuid4().hex}", "X-Simulation-Key": key}
    intent = rng.choice(GROUPS)
    stats = {"browsed": 0, "clicks": 0, "carts": 0, "checkouts": 0, "personalized": 0, "traditional": 0}
    with httpx.Client(base_url=api, headers=headers, timeout=15) as http:
        for p in rng.sample(products[intent], k=min(len(products[intent]), rng.randint(3, 5))):
            http.post("/events", json={"event_type": "view", "product_id": p["id"], "source": "catalog"})
            http.post("/events", json={"event_type": "click", "product_id": p["id"], "source": "catalog"})
            stats["browsed"] += 1
        recs = http.get("/recommendations").json()
        variant = recs["variant"]
        stats[variant] += 1
        carted = False
        for item in recs["items"]:
            match = item["product"]["category"]["group"] == intent
            if rng.random() < (P_CLICK_MATCH if match else P_CLICK_OTHER):
                body = {"product_id": item["product_id"], "source": "recommendation", "variant": variant}
                http.post("/events", json={"event_type": "click", **body})
                stats["clicks"] += 1
                if rng.random() < P_CART:
                    http.post("/cart", json=body)
                    stats["carts"] += 1
                    carted = True
        if carted and rng.random() < P_CHECKOUT:
            http.post("/checkout", json={"confirm": True, "variant": variant})
            stats["checkouts"] += 1
    return stats


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8300")
    parser.add_argument("--users", type=int, default=300)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--concurrency", type=int, default=12)
    args = parser.parse_args()
    key = get_settings().admin_token
    if not key:
        raise SystemExit("ADMIN_TOKEN missing from backend/.env.local")
    catalog = httpx.get(f"{args.api}/products", timeout=15).json()
    products: dict[str, list[dict]] = {}
    for p in catalog:
        products.setdefault(p["category"]["group"], []).append(p)
    seed = args.seed if args.seed is not None else random.randrange(1_000_000)
    totals: dict[str, int] = {}
    with ThreadPoolExecutor(args.concurrency) as pool:
        for stats in pool.map(lambda i: shopper(args.api, key, products, i, seed), range(args.users)):
            for k, v in stats.items():
                totals[k] = totals.get(k, 0) + v
    print(f"SIMULATED {args.users} shoppers (seed {seed}): {totals}")
    print("The API flushes Flagsmith events every 10 seconds; refresh results in the admin dashboard after ~1 minute.")


if __name__ == "__main__":
    main()
