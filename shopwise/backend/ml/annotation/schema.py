"""Unified annotation schema for screen-activity labels, plus validation.

One file per recording: datasets/quick_commerce_screen_recordings/annotations/<video_id>.json

    {"video_id": "sample_1", "session_id": "sample_1", "source_dataset": "quick_commerce",
     "reviewed": false,                 # true = the annotator watched the whole recording; unmarked time is "no event"
     "annotator": "…", "updated_at": "…",
     "events": [{"id": "…", "frame_id": 25, "timestamp": 12.0, "activity": "ADDED_TO_CART",
                 "original_label": "ADDED_TO_CART", "product_name": "Toned Milk", "brand": null, "price": 27.0,
                 "currency": "INR", "quantity": 1, "merchant": "…", "notes": "",
                 "annotation_source": "human", "verification_status": "human_verified", "created_at": "…",
                 "entities": [{"text": "Whiskers the Cat", "role": "DELIVERY_PERSON"},     # optional: semantic roles of
                              {"text": "Katsu Curry", "role": "PRODUCT_RECOMMENDATION"}]}]}  # what is on the frame

Labels are only ever written by a person through the labelling tool. Model output is never stored here.
"""

from __future__ import annotations

from ml.dataset.normalize_labels import ACTIVITIES

VERIFICATION = {"human_verified", "needs_review"}
# Semantic roles of on-screen text: same taxonomy as desktop/src/semantics.cjs (ROLES).
SEMANTIC_ROLES = {
    "PURCHASED_PRODUCT", "VIEWED_PRODUCT", "PRODUCT_RECOMMENDATION", "WISHLIST_PRODUCT", "CART_PRODUCT", "SEARCH_RESULT_PRODUCT",
    "ORDER_CONFIRMATION", "ORDER_STATUS", "ORDER_ID", "PAYMENT_STATUS", "PAYMENT_AMOUNT", "REFUND_INFORMATION",
    "DELIVERY_PERSON", "RIDER_NAME", "DELIVERY_STATUS", "DELIVERY_ADDRESS", "ESTIMATED_DELIVERY_TIME", "TRACKING_INFORMATION",
    "MERCHANT_NAME", "STORE_NAME", "BRAND_NAME", "ADVERTISEMENT", "NAVIGATION_ELEMENT", "USER_PROFILE", "QUANTITY", "PRICE", "UNKNOWN",
}
CURRENCIES = {"INR", "USD", "EUR", "GBP", "SEK", "NOK"}


def validate(doc: dict, n_frames: int | None = None, fps: float | None = None) -> list[str]:
    """Problems with an annotation file (empty list = valid)."""
    errs = []
    for k in ("video_id", "events", "reviewed"):
        if k not in doc:
            errs.append(f"missing {k}")
    ids = set()
    for i, e in enumerate(doc.get("events", [])):
        where = f"event {i} ({e.get('id')})"
        if e.get("activity") not in ACTIVITIES:
            errs.append(f"{where}: unknown activity {e.get('activity')!r}")
        if e.get("annotation_source") != "human":
            errs.append(f"{where}: annotation_source must be 'human'")
        if e.get("verification_status") not in VERIFICATION:
            errs.append(f"{where}: bad verification_status")
        fid = e.get("frame_id")
        if not isinstance(fid, int) or fid < 1 or (n_frames and fid > n_frames):
            errs.append(f"{where}: frame_id out of range")
        elif fps and abs(e.get("timestamp", -1) - (fid - 1) / fps) > 1e-6:
            errs.append(f"{where}: timestamp does not match frame_id")
        if e.get("price") is not None and (not isinstance(e["price"], (int, float)) or e["price"] < 0):
            errs.append(f"{where}: price must be a non-negative number")
        if e.get("currency") and e["currency"] not in CURRENCIES:
            errs.append(f"{where}: unknown currency")
        if e.get("quantity") is not None and (not isinstance(e["quantity"], int) or e["quantity"] < 1):
            errs.append(f"{where}: quantity must be a positive integer")
        ents = e.get("entities", [])
        if not isinstance(ents, list):
            errs.append(f"{where}: entities must be a list")
            ents = []
        for j, ent in enumerate(ents):
            if not isinstance(ent, dict) or not str(ent.get("text") or "").strip():
                errs.append(f"{where}: entity {j} needs text")
            elif ent.get("role") not in SEMANTIC_ROLES:
                errs.append(f"{where}: entity {j} has unknown role {ent.get('role')!r}")
        if e.get("id") in ids:
            errs.append(f"{where}: duplicate id")
        ids.add(e.get("id"))
    return errs
