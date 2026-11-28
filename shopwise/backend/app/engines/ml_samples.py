"""Training samples from the customer's own screen recording (opt-in). Pure, unit-tested.

When the recorder saves a shopping ACTION (added to cart, removed, wishlisted, checkout, bought, payment,
subscription) and the customer has opted in, the desktop app sends one sample: what the detector predicted, the
OCR text (redacted) and, only at the "text_and_screenshot" consent level, a downscaled JPEG of the screen.
Rules enforced here, server-side, whatever the client sends:
* never for "viewed" (not an action) and never for sensitive screens (card / OTP / password / banking);
* emails, UPI IDs, phone numbers and any run of 7+ digits are redacted from the text;
* screenshots must be real JPEGs within size limits and are refused unless the consent level allows them;
* a sample's label is "unverified" until the customer confirms or corrects the detection; only then is it
  ground truth. An unanswered prediction is never treated as correct.
"""

from __future__ import annotations

import re

CONSENT_LEVELS = ("off", "text", "text_and_screenshot")
SAMPLE_ACTIONS = ("added_to_cart", "removed_from_cart", "wishlisted", "checkout_started", "bought", "subscription", "payment")
ACTIVITY = {"viewed": "PRODUCT_VIEWED", "added_to_cart": "ADDED_TO_CART", "removed_from_cart": "REMOVED_FROM_CART",
            "wishlisted": "WISHLISTED", "checkout_started": "CHECKOUT_STARTED", "bought": "PURCHASE_CONFIRMED",
            "subscription": "SUBSCRIPTION", "payment": "PAYMENT"}
MAX_LINES, MAX_LINE_CHARS = 400, 300
MAX_JPEG_BYTES, MAX_JPEG_SIDE = 400_000, 1600

# Same rule as the desktop assistant (desktop/src/detect.cjs) and the browser recorder (frontend/src/lib/screenText.ts).
SENSITIVE = re.compile(r"\b(card number|cvv|cvc|expiry date|expiration date|name on card|mm\s*/\s*yy|upi pin|"
                       r"enter (?:the |your )?otp|one[- ]time password|otp (?:sent|has been sent)|net\s?banking|ifsc|"
                       r"account number|password|passcode|security code)\b", re.I)
CARD_NUMBER = re.compile(r"\b(?:\d{4}[ -]){3}\d{4}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
UPI_ID = re.compile(r"\b[\w.-]{2,}@[a-z]{2,}\b", re.I)  # UPI handles: name@okicici, 98765@ybl
PHONE = re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s-]?)?(?:\d[\s-]?){10}(?!\d)")
LONG_DIGITS = re.compile(r"\d{7,}")


class SampleRefused(ValueError):
    pass


def is_sensitive(text: str) -> bool:
    return bool(SENSITIVE.search(text) or CARD_NUMBER.search(text))


def redact(text: str) -> str:
    text = EMAIL.sub("[email]", text)
    text = UPI_ID.sub("[upi id]", text)
    text = PHONE.sub("[number]", text)
    return LONG_DIGITS.sub("[number]", text)


def clean_lines(lines: list[dict]) -> list[dict]:
    """Keep layout + redacted text only (no per-character data)."""
    out = []
    for line in lines[:MAX_LINES]:
        text = str(line.get("text", ""))[:MAX_LINE_CHARS].strip()
        if not text:
            continue
        row = {"text": redact(text)}
        for k in ("top", "left", "width", "height", "confidence"):
            v = line.get(k)
            if isinstance(v, (int, float)):
                row[k] = round(float(v), 1)
        out.append(row)
    return out


def jpeg_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) from a baseline/progressive JPEG header, or None if it is not a JPEG."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg = int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3):
            h = int.from_bytes(data[i + 5:i + 7], "big")
            w = int.from_bytes(data[i + 7:i + 9], "big")
            return (w, h)
        i += 2 + seg
    return None


def check_sample(*, consent: str, action: str, lines: list[dict], screenshot: bytes | None) -> list[dict]:
    """Raises SampleRefused with the reason; returns the cleaned OCR lines."""
    if consent not in ("text", "text_and_screenshot"):
        raise SampleRefused("The customer has not agreed to share shopping moments for training")
    if action not in SAMPLE_ACTIONS:
        raise SampleRefused("Only shopping actions are kept as samples (not views)")
    if is_sensitive(" \n".join(str(line.get("text", "")) for line in lines)):
        raise SampleRefused("Sensitive screen: nothing is kept")
    if screenshot is not None:
        if consent != "text_and_screenshot":
            raise SampleRefused("Screenshots are not allowed at this consent level")
        if len(screenshot) > MAX_JPEG_BYTES:
            raise SampleRefused("Screenshot too large")
        size = jpeg_size(screenshot)
        if not size or max(size) > MAX_JPEG_SIDE or min(size) < 16:
            raise SampleRefused("Screenshot must be a JPEG of at most 1600 px per side")
    return clean_lines(lines)


def label_from_resolution(predicted: str, decision: str, final_action: str) -> dict:
    """Ground truth from the customer's answer to the detection. predicted/final_action are ShopWise actions."""
    if decision == "confirm_purchase" or decision == "added_to_cart":
        truth = ACTIVITY[final_action]
        same = truth == ACTIVITY[predicted]
        return {"label_status": "verified", "verified_activity": truth, "is_correct": same,
                "verification_source": "user_confirmed" if same else "user_corrected"}
    if decision == "not_purchased":
        # the prediction (a purchase/payment) was wrong; what actually happened is unknown
        return {"label_status": "rejected", "verified_activity": None, "is_correct": False, "verification_source": "user_rejected"}
    return {"label_status": "unverified", "verified_activity": None, "is_correct": None, "verification_source": None}
