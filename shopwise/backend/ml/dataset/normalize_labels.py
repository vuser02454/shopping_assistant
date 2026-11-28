"""The unified label taxonomy and the mapping from each source's original labels.

Original labels are always kept next to the normalized one; anything without a mapping becomes None
(never guessed). Activity names match the existing screen detector's actions (app/engines/screen_activity.py)
so ML predictions flow into the same ledger.
"""

from __future__ import annotations

ELEMENTS = [
    "PRODUCT_NAME", "PRODUCT_PRICE", "PRODUCT_IMAGE", "QUANTITY_SELECTOR", "ADD_TO_CART_BUTTON",
    "REMOVE_FROM_CART_BUTTON", "WISHLIST_BUTTON", "CART_ICON", "CHECKOUT_BUTTON", "ORDER_CONFIRMATION",
    "PAYMENT_STATUS", "MERCHANT_NAME",
]

ACTIVITIES = [
    "PRODUCT_VIEWED", "PRODUCT_SEARCHED", "ADDED_TO_CART", "REMOVED_FROM_CART", "WISHLISTED",
    "CHECKOUT_STARTED", "PURCHASE_CONFIRMED", "SUBSCRIPTION", "PAYMENT", "UNKNOWN",
]

# Klarna WTL `klarna-ai-label` values -> elements. Only these 5 exist in the data.
KLARNA_ELEMENT = {
    "Name": "PRODUCT_NAME",
    "Price": "PRODUCT_PRICE",
    "Main picture": "PRODUCT_IMAGE",
    "Add to cart": "ADD_TO_CART_BUTTON",
    "Cart": "CART_ICON",
}
# Element classes that have real training labels (the detector is trained and evaluated on these only).
TRAINABLE_ELEMENTS = [KLARNA_ELEMENT[k] for k in ("Name", "Price", "Main picture", "Add to cart", "Cart")]

# Synerise event files -> activities.
SYNERISE_ACTIVITY = {
    # A page visit whose page type is unknown (url is an anonymous ID) does not prove a product view -> UNKNOWN.
    # (event-transition-v1 was trained before this correction: its class "PRODUCT_VIEWED" means "page_visit".)
    "page_visit": "UNKNOWN",
    "search_query": "PRODUCT_SEARCHED",
    "add_to_cart": "ADDED_TO_CART",
    "remove_from_cart": "REMOVED_FROM_CART",
    "product_buy": "PURCHASE_CONFIRMED",
}

# Existing ShopWise screen detector actions (screen_detections.action) <-> activities.
SHOPWISE_ACTION = {
    "viewed": "PRODUCT_VIEWED",
    "added_to_cart": "ADDED_TO_CART",
    "removed_from_cart": "REMOVED_FROM_CART",
    "wishlisted": "WISHLISTED",
    "checkout_started": "CHECKOUT_STARTED",
    "bought": "PURCHASE_CONFIRMED",
    "subscription": "SUBSCRIPTION",
    "payment": "PAYMENT",
}
ACTIVITY_TO_SHOPWISE = {v: k for k, v in SHOPWISE_ACTION.items()}


def element(source: str, original: str) -> str | None:
    if source == "klarna_wtl":
        return KLARNA_ELEMENT.get(original)
    return original if original in ELEMENTS else None


def activity(source: str, original: str) -> str | None:
    if source == "synerise":
        return SYNERISE_ACTIVITY.get(original)
    if source == "shopwise":
        return SHOPWISE_ACTION.get(original)
    return original if original in ACTIVITIES else None
