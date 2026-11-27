"""Dynamic customer interest engine (deterministic).

score(event) = weight(event type) x time_decay(age) x recency_rank(position)

* time_decay: last 24 h = 1.0, last 7 days = 0.6, older halves every 14 days.
* recency_rank: the newest interaction counts fully and each older one a
  little less (floor 0.5), so a shift of interest inside one browsing session
  updates recommendations gradually instead of instantly.

Browsing (view/click/search/dwell) and intent (cart/wishlist/purchase) are
scored separately so browsing interest is never reported as purchase intent.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

INTENT_EVENTS = {"purchase", "add_to_cart", "wishlist", "remove_from_cart"}
RECENT_WINDOW = 12  # interactions used for emerging/declining detection


@dataclass(frozen=True)
class InterestEvent:
    event_type: str
    category_slug: str
    category_name: str
    group: str
    created_at: datetime
    dwell_seconds: float | None = None


def event_weight(event: InterestEvent, weights: dict[str, float]) -> float:
    if event.event_type == "dwell":
        seconds = event.dwell_seconds or 0
        return 1.0 if seconds < 10 else 2.0 if seconds < 30 else 3.0
    if event.event_type == "category_view":
        return weights.get("view", 2) / 2
    return weights.get(event.event_type, 0.0)


def time_decay(age_hours: float) -> float:
    if age_hours <= 24:
        return 1.0
    if age_hours <= 24 * 7:
        return 0.6
    return 0.6 * 0.5 ** ((age_hours / 24 - 7) / 14)


def recency_rank(rank: int) -> float:
    return 0.5 + 0.5 * 0.93**rank


def _shares(scores: dict[str, float]) -> dict[str, float]:
    positive = {k: max(v, 0.0) for k, v in scores.items()}
    total = sum(positive.values())
    return {k: (v / total if total else 0.0) for k, v in positive.items()}


def compute_profile(events: list[InterestEvent], weights: dict[str, float], now: datetime) -> dict:
    """Return the interest profile. `events` may be in any order."""
    ordered = sorted((e for e in events if e.event_type != "impression"), key=lambda e: e.created_at, reverse=True)
    group_score: dict[str, float] = defaultdict(float)
    group_intent: dict[str, float] = defaultdict(float)
    group_browse: dict[str, float] = defaultdict(float)
    category_score: dict[str, float] = defaultdict(float)
    category_meta: dict[str, tuple[str, str]] = {}
    recent_group: dict[str, float] = defaultdict(float)
    earlier_group: dict[str, float] = defaultdict(float)
    total_weight = 0.0

    for rank, event in enumerate(ordered):
        base = event_weight(event, weights)
        age_hours = max((now - event.created_at).total_seconds() / 3600, 0)
        score = base * time_decay(age_hours) * recency_rank(rank)
        group_score[event.group] += score
        category_score[event.category_slug] += score
        category_meta[event.category_slug] = (event.category_name, event.group)
        if event.event_type in INTENT_EVENTS:
            group_intent[event.group] += score
        else:
            group_browse[event.group] += score
        if rank < RECENT_WINDOW:
            recent_group[event.group] += max(base, 0)
        else:
            earlier_group[event.group] += max(base, 0) * time_decay(age_hours)
        total_weight += abs(score)

    shares = _shares(group_score)
    recent_shares = _shares(recent_group)
    earlier_shares = _shares(earlier_group)
    ranked = sorted(shares.items(), key=lambda kv: kv[1], reverse=True)

    groups = []
    for group, share in ranked:
        intent, browse = max(group_intent[group], 0), max(group_browse[group], 0)
        groups.append(
            {
                "group": group,
                "score": round(group_score[group], 3),
                "share": round(share, 4),
                "recent_share": round(recent_shares.get(group, 0.0), 4),
                "earlier_share": round(earlier_shares.get(group, 0.0), 4),
                "intent_score": round(intent, 3),
                "browse_score": round(browse, 3),
                "signal": "purchase_intent" if intent >= 0.4 * (intent + browse) and intent > 0 else "browsing",
            }
        )

    primary = [g["group"] for g in groups[:1] if g["share"] >= 0.25]
    secondary = [g["group"] for g in groups[len(primary):] if g["share"] >= 0.12][:2]
    # Emerging / declining: the last RECENT_WINDOW interactions vs everything before them.
    enough_history = len(ordered) >= RECENT_WINDOW + 4
    emerging = [
        g["group"] for g in groups
        if enough_history and g["recent_share"] - g["earlier_share"] >= 0.2 and g["recent_share"] >= 0.3
    ]
    declining = [
        g["group"] for g in groups
        if enough_history and g["earlier_share"] - g["recent_share"] >= 0.2 and g["earlier_share"] >= 0.15
    ]
    top_share = groups[0]["share"] if groups else 0.0
    confidence = (1 - math.exp(-total_weight / 25)) * (0.5 + 0.5 * top_share)

    categories = sorted(
        (
            {"slug": slug, "name": category_meta[slug][0], "group": category_meta[slug][1], "score": round(s, 3)}
            for slug, s in category_score.items()
            if s > 0
        ),
        key=lambda c: c["score"],
        reverse=True,
    )
    return {
        "computed_at": now.isoformat(),
        "interaction_count": len(ordered),
        "total_weight": round(total_weight, 3),
        "confidence": round(confidence, 3),
        "primary": primary,
        "secondary": secondary,
        "emerging": emerging,
        "declining": declining,
        "groups": groups,
        "categories": categories,
    }
