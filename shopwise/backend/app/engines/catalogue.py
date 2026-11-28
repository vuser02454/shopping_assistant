"""Purchase-driven personal catalogue (pure functions, no database).

The catalogue is built ONLY from confirmed purchase evidence (see services.purchase_evidence): ShopWise checkouts,
purchases confirmed in the screen assistant, verified order references. Views, searches, wishlists, carts, checkout
screens, unconfirmed detections and predictions never make a category eligible. No evidence: an empty catalogue.

Relevance, strongest first (every tier is backed by catalogue data, nothing is invented):
  1. purchased         the exact catalogue products the customer bought
  2. same_category     other products in a category they bought from
  3. related_category  products in a category the catalogue itself lists as related to a bought category
                       (ProductCategory.related, e.g. headphones -> audio accessories)
Anything else is left out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Evidence:
    """One confirmed purchase line."""
    category_slug: str | None
    name: str
    purchased_at: datetime
    source: str  # checkout | seed_demo | simulated | screen | screen_ledger
    product_id: int | None = None
    brand: str | None = None
    merchant: str | None = None


@dataclass(frozen=True)
class Item:
    id: int
    name: str
    brand: str
    category_slug: str
    category_name: str
    group: str
    tags: tuple[str, ...] = ()
    rating: float = 0.0
    rating_count: int = 0


@dataclass
class CategoryInfo:
    slug: str
    name: str
    group: str
    kind: str  # purchased | related
    purchases: int = 0
    last_purchased_at: datetime | None = None
    because_of: list[str] = field(default_factory=list)  # bought category slugs that make a related one eligible


TIER = {"purchased": 3, "same_category": 2, "related_category": 1}


def build(evidence: list[Evidence], items: list[Item], related: dict[str, list[str]]) -> dict:
    """-> {"categories": [CategoryInfo as dict], "products": [{id, relevance, reason, ...}]} (both empty without evidence)."""
    if not evidence:
        return {"categories": [], "products": []}
    by_slug = {i.category_slug: i for i in items}
    bought_ids: dict[int, list[Evidence]] = {}
    bought_cats: dict[str, CategoryInfo] = {}
    for e in evidence:
        if e.product_id is not None:
            bought_ids.setdefault(e.product_id, []).append(e)
        if not e.category_slug or e.category_slug not in by_slug:
            continue
        ref = by_slug[e.category_slug]
        c = bought_cats.setdefault(e.category_slug, CategoryInfo(e.category_slug, ref.category_name, ref.group, "purchased"))
        c.purchases += 1
        if c.last_purchased_at is None or e.purchased_at > c.last_purchased_at:
            c.last_purchased_at = e.purchased_at

    related_cats: dict[str, CategoryInfo] = {}
    for slug in bought_cats:
        for r in related.get(slug, []):
            if r in bought_cats or r not in by_slug:
                continue
            ref = by_slug[r]
            c = related_cats.setdefault(r, CategoryInfo(r, ref.category_name, ref.group, "related"))
            if slug not in c.because_of:
                c.because_of.append(slug)

    # What the customer bought in each category: tags and brands make a same-category product closer.
    bought_items = {pid: next((i for i in items if i.id == pid), None) for pid in bought_ids}
    tags_by_cat: dict[str, set[str]] = {}
    brands_by_cat: dict[str, set[str]] = {}
    example_by_cat: dict[str, str] = {}
    for e in evidence:
        if e.category_slug:
            example_by_cat.setdefault(e.category_slug, e.name)
            if e.brand:
                brands_by_cat.setdefault(e.category_slug, set()).add(e.brand.lower())
    for it in bought_items.values():
        if it is not None:
            tags_by_cat.setdefault(it.category_slug, set()).update(it.tags)

    out = []
    for it in items:
        if it.id in bought_ids:
            lines = bought_ids[it.id]
            tier, reason = "purchased", f"You bought this ({len(lines)} confirmed purchase{'s' if len(lines) > 1 else ''})"
            closeness = 1.0
        elif it.category_slug in bought_cats:
            shared = len(set(it.tags) & tags_by_cat.get(it.category_slug, set()))
            same_brand = it.brand.lower() in brands_by_cat.get(it.category_slug, set())
            closeness = min(1.0, 0.5 + 0.12 * shared + (0.15 if same_brand else 0))
            tier, reason = "same_category", f"Same category as your {example_by_cat.get(it.category_slug, bought_cats[it.category_slug].name)}"
        elif it.category_slug in related_cats:
            src = related_cats[it.category_slug].because_of[0]
            closeness = 0.4
            tier, reason = "related_category", f"Goes with the {bought_cats[src].name.lower()} you bought"
        else:
            continue
        out.append({"id": it.id, "relevance": tier, "reason": reason,
                    "score": round(TIER[tier] + closeness + min(it.rating, 5) / 100, 4)})
    out.sort(key=lambda r: (-r["score"], r["id"]))

    cats = sorted(bought_cats.values(), key=lambda c: (-(c.purchases), c.name)) + sorted(related_cats.values(), key=lambda c: c.name)
    return {
        "categories": [{"slug": c.slug, "name": c.name, "group": c.group, "kind": c.kind, "purchases": c.purchases,
                        "last_purchased_at": c.last_purchased_at.isoformat() if c.last_purchased_at else None,
                        "because_of": c.because_of} for c in cats],
        "products": out,
    }
