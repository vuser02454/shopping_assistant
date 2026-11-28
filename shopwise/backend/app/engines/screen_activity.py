"""Rules for shopping activity spotted on screen. Pure functions, unit-tested.

The single most important rule: money is only "confirmed" when there is reliable evidence. A product page, a cart or
a checkout page is never a purchase, and a displayed price is not proof of payment.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

MONEY_ACTIONS = {"bought", "subscription", "payment"}
NON_MONEY_ACTIONS = {"viewed", "added_to_cart", "removed_from_cart", "wishlisted", "checkout_started"}
ACTIONS = MONEY_ACTIONS | NON_MONEY_ACTIONS

# Auto-confirmed only with an order/transaction reference on a confirmation screen read with high confidence, AND a
# product the desktop read as the order's item on that same screen (semantic role PURCHASED_PRODUCT, source
# "this_screen"). A recommendation, a viewed or carted product, a delivery person, an UNKNOWN role or a name carried
# over from an earlier frame is never auto-confirmed: the customer is asked.
AUTO_CONFIRM_MIN_CONFIDENCE = 0.85
AUTO_CONFIRM_MIN_ROLE_CONFIDENCE = 0.75
PRODUCT_ROLES = ("PURCHASED_PRODUCT", "VIEWED_PRODUCT", "PRODUCT_RECOMMENDATION", "WISHLIST_PRODUCT", "CART_PRODUCT",
                 "SEARCH_RESULT_PRODUCT", "UNKNOWN")
CART_EXPIRES_AFTER = timedelta(days=30)

# Same event seen again within these windows is a duplicate, not a second event.
DUPLICATE_WINDOW = {"viewed": timedelta(minutes=30), "checkout_started": timedelta(minutes=30)}
DEFAULT_DUPLICATE_WINDOW = timedelta(hours=6)


@dataclass(frozen=True)
class Decision:
    status: str                       # recorded | pending_confirmation | confirmed
    ledger_status: str | None         # None (no money) | pending_confirmation | confirmed
    confirmation_source: str | None   # user_confirmed | order_confirmation_screen | None


def decide(action: str, *, confirmation: str, detection_confidence: float | None, order_reference: str | None,
           has_amount: bool, product_role: str | None = None, product_role_confidence: float | None = None,
           product_role_source: str | None = None) -> Decision:
    """confirmation: 'user' (the customer pressed confirm/save) or 'auto' (saved by the assistant on its own).
    product_role*: the semantic role the name was read with (see desktop/src/semantics.cjs); only used for 'auto'."""
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}")
    if action in NON_MONEY_ACTIONS:
        return Decision("confirmed" if confirmation == "user" else "recorded", None, None)
    if confirmation == "user":
        return Decision("confirmed", "confirmed" if has_amount else None, "user_confirmed")
    item_proven = (product_role == "PURCHASED_PRODUCT" and product_role_source == "this_screen"
                   and (product_role_confidence or 0) >= AUTO_CONFIRM_MIN_ROLE_CONFIDENCE)
    reliable = bool(order_reference) and (detection_confidence or 0) >= AUTO_CONFIRM_MIN_CONFIDENCE and has_amount and item_proven
    if reliable:
        return Decision("confirmed", "confirmed", "order_confirmation_screen")
    return Decision("pending_confirmation", "pending_confirmation" if has_amount else None, None)


def merchant_from_site(site: str | None) -> str | None:
    """'www.amazon.in' -> 'Amazon', 'shop.example.com' -> 'Example'."""
    if not site:
        return None
    host = site.lower().removeprefix("www.").split("/")[0]
    parts = [p for p in host.split(".") if p]
    suffixes = {"com", "in", "co", "net", "org", "io", "store", "shop", "uk", "us", "app"}
    while len(parts) > 1 and parts[-1] in suffixes:   # amazon.co.in -> amazon
        parts.pop()
    if len(parts) > 1 and parts[0] in {"shop", "store", "m", "app", "www", "pay"}:   # shop.example -> example
        parts.pop(0)
    if not parts:
        return None
    name = parts[-1]
    return name.replace("-", " ").title()


def product_key(name: str, merchant: str | None) -> str:
    """Groups the same product at the same merchant across events (case, spacing and punctuation ignored)."""
    words = re.findall(r"[a-z0-9]+", name.lower())
    return f"{(merchant or '').lower()}|{' '.join(words)}"


@dataclass(frozen=True)
class Event:
    id: int
    action: str
    status: str
    name: str
    merchant: str | None
    price: str | None
    currency: str | None
    quantity: int
    at: datetime


def cart_state(events: list[Event], now: datetime) -> list[dict]:
    """Current screen cart: per product, the latest of added / removed / confirmed purchase decides the status.
    A pending (unconfirmed) purchase leaves the item ACTIVE: it is not proof the item was bought."""
    latest: dict[str, Event] = {}
    first_added: dict[str, datetime] = {}
    for e in sorted(events, key=lambda e: (e.at, e.id)):
        if e.status == "rejected":
            continue
        relevant = e.action in ("added_to_cart", "removed_from_cart") or (e.action == "bought" and e.status == "confirmed")
        if not relevant:
            continue
        k = product_key(e.name, e.merchant)
        if e.action == "added_to_cart" and (k not in latest or latest[k].action != "added_to_cart"):
            first_added[k] = e.at
        if e.action == "added_to_cart" or k in latest:
            latest[k] = e
    out = []
    for k, e in latest.items():
        if e.action == "added_to_cart":
            status = "EXPIRED" if now - e.at > CART_EXPIRES_AFTER else "ACTIVE"
        elif e.action == "removed_from_cart":
            status = "REMOVED"
        else:
            status = "PURCHASED"
        out.append({"key": k, "detection_id": e.id, "name": e.name, "merchant": e.merchant, "unit_price": e.price,
                    "currency": e.currency, "quantity": e.quantity, "status": status,
                    "added_at": first_added.get(k, e.at).isoformat(), "updated_at": e.at.isoformat()})
    return sorted(out, key=lambda r: r["updated_at"], reverse=True)
