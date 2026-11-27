"""Match product details read from the customer's screen to the ShopWise catalogue.

Input is only the text the customer confirmed (product name, optional price);
screenshots never reach the backend. Matching is deterministic token overlap:

  score = 0.7 x (shared tokens / detected tokens) + 0.3 x (shared tokens / catalogue-name tokens)

A product matches at score >= MATCH_THRESHOLD. Otherwise the best category is
chosen by how many detected tokens hit its name, group or product tags.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MATCH_THRESHOLD = 0.5
STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "with", "of", "in", "on", "to", "by", "new", "pack", "buy", "now",
    "best", "price", "offer", "sale", "deal", "free", "delivery", "add", "cart", "online", "shop", "shopping",
    "rs", "inr", "mrp", "off", "x", "pcs", "piece", "set", "kg", "g", "ml", "l", "litre", "liter",
}


def tokens(text: str) -> set[str]:
    out = set()
    for t in re.findall(r"[a-z0-9]+", text.lower()):
        if t in STOPWORDS or t.isdigit() or len(t) < 2:
            continue
        out.add(t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t)
    return out


@dataclass(frozen=True)
class CatalogEntry:
    id: int
    name: str
    brand: str
    category_id: int
    category_name: str
    group: str
    tags: tuple[str, ...]


@dataclass(frozen=True)
class MatchResult:
    product_id: int | None
    score: float
    category_id: int | None


def match(detected_name: str, catalog: list[CatalogEntry]) -> MatchResult:
    found = tokens(detected_name)
    if not found:
        return MatchResult(None, 0.0, None)
    best, best_score = None, 0.0
    for entry in catalog:
        name_tokens = tokens(entry.name)
        vocab = name_tokens | tokens(entry.brand) | tokens(entry.category_name) | tokens(" ".join(entry.tags))
        shared = found & vocab
        if not shared:
            continue
        score = 0.7 * len(shared) / len(found) + 0.3 * len(found & name_tokens) / max(len(name_tokens), 1)
        if score > best_score:
            best, best_score = entry, score
    if best and best_score >= MATCH_THRESHOLD:
        return MatchResult(best.id, round(best_score, 3), best.category_id)

    hits: dict[int, int] = {}
    for entry in catalog:
        vocab = tokens(entry.category_name) | tokens(entry.group) | tokens(" ".join(entry.tags))
        n = len(found & vocab)
        if n:
            hits[entry.category_id] = max(hits.get(entry.category_id, 0), n)
    category = max(hits, key=hits.get) if hits else None
    return MatchResult(None, round(best_score, 3), category)
