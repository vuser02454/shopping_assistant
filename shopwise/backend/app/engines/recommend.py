"""Deterministic recommendation engine.

Two strategies, chosen by the Flagsmith experiment:

* traditional: popularity and rating only, spread across category groups.
  Ignores the customer's browsing.
* personalized: current interest scores, related categories, attribute (tag)
  similarity to recently engaged products, wishlist, repeat purchases,
  rating and popularity.

No LLM is involved in ranking. Every recommendation carries a deterministic
reason string built from the signal that contributed most.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

COLD_START_MIN_WEIGHT = 6.0


@dataclass(frozen=True)
class CatalogItem:
    id: int
    name: str
    category_slug: str
    category_name: str
    group: str
    tags: tuple[str, ...]
    rating: float
    rating_count: int
    popularity: int  # completed purchases across all customers
    is_consumable: bool


@dataclass
class CustomerSignals:
    category_scores: dict[str, float] = field(default_factory=dict)  # from the interest profile
    total_weight: float = 0.0
    recent_products: list[int] = field(default_factory=list)  # newest first
    purchased: dict[int, int] = field(default_factory=dict)  # product id -> times purchased
    cart: set[int] = field(default_factory=set)
    wishlist: set[int] = field(default_factory=set)


def _quality(item: CatalogItem) -> float:
    return item.rating / 5 * min(1.0, math.log1p(item.rating_count) / math.log(1000))


def _jaccard(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    sa, sb = set(a), set(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def _diversify(scored: list[tuple[float, CatalogItem, str]], limit: int, per_category: int) -> list:
    picked, counts = [], {}
    for entry in scored:
        slug = entry[1].category_slug
        if counts.get(slug, 0) >= per_category:
            continue
        counts[slug] = counts.get(slug, 0) + 1
        picked.append(entry)
        if len(picked) == limit:
            break
    return picked


def _result(entries, strategy: str) -> dict:
    return {
        "strategy": strategy,
        "items": [{"product_id": item.id, "score": round(score, 4), "reason": reason} for score, item, reason in entries],
    }


def traditional(catalog: list[CatalogItem], limit: int = 8, *, exclude: set[int] | None = None,
                strategy: str = "popular") -> dict:
    exclude = exclude or set()
    max_pop = max((c.popularity for c in catalog), default=0) or 1
    by_group: dict[str, list[tuple[float, CatalogItem, str]]] = {}
    for item in catalog:
        if item.id in exclude:
            continue
        score = 0.7 * item.popularity / max_pop + 0.3 * _quality(item)
        reason = f"Popular in {item.group}" if item.popularity else f"Top rated in {item.category_name}"
        by_group.setdefault(item.group, []).append((score, item, reason))
    for entries in by_group.values():
        entries.sort(key=lambda e: e[0], reverse=True)
    # round-robin across groups, best groups first: "general category-based" popularity
    order = sorted(by_group, key=lambda g: by_group[g][0][0], reverse=True)
    picked: list = []
    while len(picked) < limit and any(by_group[g] for g in order):
        for group in order:
            if by_group[group] and len(picked) < limit:
                picked.append(by_group[group].pop(0))
    return _result(picked, strategy)


def personalized(
    catalog: list[CatalogItem], signals: CustomerSignals, related: dict[str, list[str]], limit: int = 8
) -> dict:
    if signals.total_weight < COLD_START_MIN_WEIGHT:
        return traditional(catalog, limit, exclude=signals.cart, strategy="cold_start")

    by_id = {c.id: c for c in catalog}
    max_cat = max(signals.category_scores.values(), default=0) or 1
    cat_norm = {k: max(v, 0) / max_cat for k, v in signals.category_scores.items()}
    max_pop = max((c.popularity for c in catalog), default=0) or 1
    recent = [by_id[p] for p in signals.recent_products[:8] if p in by_id]

    scored = []
    for item in catalog:
        if item.id in signals.cart:
            continue
        if item.id in signals.purchased and not item.is_consumable:
            continue  # durable goods already owned

        direct = cat_norm.get(item.category_slug, 0.0)
        related_score, related_from = 0.0, None
        for slug, value in cat_norm.items():
            if item.category_slug in related.get(slug, []) and value * 0.6 > related_score:
                related_score, related_from = value * 0.6, slug
        interest = max(direct, related_score)

        similar, similar_to = 0.0, None
        for other in recent:
            if other.id != item.id:
                s = _jaccard(item.tags, other.tags)
                if s > similar:
                    similar, similar_to = s, other
        wishlist = 0.15 if item.id in signals.wishlist else 0.0
        repeat = 0.1 if item.is_consumable and signals.purchased.get(item.id, 0) >= 2 else 0.0
        score = 0.5 * interest + 0.2 * similar + 0.12 * _quality(item) + 0.08 * item.popularity / max_pop
        score += wishlist + repeat
        if interest == 0 and similar == 0 and not wishlist and not repeat:
            score *= 0.3  # unrelated to anything the customer showed interest in

        contributions = {
            "wishlist": wishlist,
            "direct": 0.5 * direct,
            "related": 0.5 * related_score if related_score > direct else 0,
            "similar": 0.2 * similar,
            "repeat": repeat,
        }
        top = max(contributions, key=contributions.get)
        if contributions[top] <= 0:
            reason = f"Highly rated in {item.category_name}"
        elif top == "wishlist":
            reason = "Saved in your wishlist"
        elif top == "direct":
            reason = f"Recommended because you've recently explored {item.category_name.lower()}"
        elif top == "related":
            name = next((c.category_name for c in catalog if c.category_slug == related_from), related_from)
            reason = f"Pairs well with the {str(name).lower()} you've been exploring"
        elif top == "similar":
            reason = f"Similar to {similar_to.name}, which you viewed"
        else:
            reason = f"Recommended because you frequently purchase {item.category_name.lower()}"
        scored.append((score, item, reason))

    scored.sort(key=lambda e: e[0], reverse=True)
    return _result(_diversify(scored, limit, per_category=3), "personalized")
