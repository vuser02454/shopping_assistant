"""AI-DRAFTED annotations for the Quick Commerce recordings. NOT ground truth.

    .venv-ml/bin/python -m ml.annotation.ai_draft sample_9 sample_12 sample_13      # or --all

Input: OCR of the frames (ml.annotation.ocr_frames). Output, in the ShopWise annotation exchange schema
(annotation_source "AI_GENERATED", requires_human_review true):
datasets/quick_commerce_screen_recordings/annotations_ai/<video>.json

These drafts are suggestions for the person labelling in Admin → Label recordings. They are never read by the
annotation-quality gate, the activity-model trainer or the detector comparison; only a label a person saves there
counts. The rules are deliberately conservative (better a missing draft than a wrong one):

* ADDED_TO_CART / REMOVED_FROM_CART: the cart item counter in the bottom bar ("3 items · View Cart") changes, and the
  new value is read in >= 3 OCR'd frames (OCR misreads like "Sitems" for "5 items" are normalised, single-frame
  readings are ignored). A counter that first appears is a LOW-confidence add (earlier cart contents unknown).
* PRODUCT_SEARCHED: an explicit "Showing results for "<query>"" heading. Rotating placeholders ("Search for 'Eggs'")
  and keyboard typing alone are not searches.
* PRODUCT_VIEWED: product-detail cues ("Hide/View product details", "Explore all <brand> items", "Highlights",
  "Net Qty", ...) on consecutive frames; product name = the title line repeated across those frames.
* CHECKOUT_STARTED: a step after the cart (login to proceed, address entry, payment options, "Slide to Pay").
  A cart page showing a "Proceed" button is not enough. Checkout is never a purchase.
* PURCHASE_CONFIRMED / PAYMENT: only explicit confirmation text ("order placed", "payment successful", ...).
* Frames with sensitive text (card number, OTP, password, banking) are skipped.
Prices are read only next to a currency mark; Tesseract's English model reads "₹" as "¥", so "¥" is taken as INR and
the raw text is kept in the evidence.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
from datetime import datetime, timezone

from PIL import Image

from app.engines.ml_samples import is_sensitive, redact
from ml.annotation.store import LabelStore

DATASET = {
    "name": "Quick Commerce Grocery App Screen Recording Dataset",
    "source": "https://huggingface.co/datasets/vvijwal/Quick_Commerce_Grocery_App_Screen_Recording_Dataset",
    "description": "Mobile screen recordings of simulated shopping sessions in Indian quick-commerce grocery apps "
                   "(browse, search, product pages, cart, checkout). No annotations are shipped with the dataset.",
    "licence": "CC BY 4.0 (attribution required; dataset card forbids tracking real users or extracting payment/personal details)",
    "supported_tasks": ["temporal shopping-activity recognition (after human labelling)", "screen-state classification",
                        "OCR-based product extraction", "UI element localisation (needs boxes)"],
}

COUNTER = re.compile(r"(?:^|[^\w])(\d{1,2}|[SlITOdB])\s?[l|d]?\s?(?i:items?|ltems?|itams|ltams|tems|iterr\w*|htams|[Mf]?hems|Mtems|ftems|Itemns)\b")
DIGITISH = {"S": "5", "s": "5", "l": "1", "I": "1", "i": "1", "T": "1", "O": "0", "o": "0", "d": "4", "B": "8"}
SEARCH = re.compile(r"showing results for\s*[\"“”'‘’]\s*([^\"“”'‘’]{2,60})", re.I)
PDP_STRONG = re.compile(r"(hide|view) product details|explore all .{2,40} items|\bnet qty\b", re.I)
PDP_WEAK = re.compile(r"^highlights\b|seller details|frequently bought together|similar products|you might also like|"
                      r"payment offers?\b|product details", re.I)
BRAND = re.compile(r"explore all (.{2,40}?) items", re.I)
CHECKOUT = re.compile(r"enter your phone number to proceed|slide to pay|payment options|select your location|"
                      r"add address details|your address has been saved|choose (?:a )?payment|select (?:a )?payment", re.I)
PURCHASE = re.compile(r"order (?:placed|confirmed|successful)|thank you for (?:your )?order|your order is (?:confirmed|on the way)|"
                      r"order has been placed", re.I)
PAYMENT_OK = re.compile(r"payment (?:successful|received|complete)|paid successfully|transaction successful", re.I)
WISHLIST = re.compile(r"added to (?:your )?wishlist|saved to wishlist|added to your list", re.I)
PRICE = re.compile(r"[₹¥]\s?(\d{1,3}(?:,\d{2,3})*|\d{2,6})(?!\d)")
# A selling price line: "₹129 ₹999 87% OFF". "₹125 OFF" (a coupon) and payment-offer lines are not prices.
PRICE_LINE = re.compile(r"[₹¥]\s?(\d{1,3}(?:,\d{2,3})*|\d{2,6})(?!\d)(?!\s*off).*\d{1,2}\s?%\s*off", re.I)
TITLE_ANCHOR = re.compile(r"\d{1,2}\s?%\s*off|net qty|^\W*\d+\s*(?:pieces?|pack|g|kg|ml|l)\b", re.I)
NOT_TITLE = re.compile(r"eligible|refund|replacement|delivery|offer|explore|highlights|details|similar|bought together|"
                       r"view cart|items?\b|recorder|showing results|cart|coupon|save|mins?\b|policy|description|"
                       r"you might|payment|bill|to pay|proceed|address|seller|information|return|condition|warranty|"
                       r"included in|power source|skin type|colou?r\b|material|verification|kills|product is|while every|"
                       r"actual product|quantity|pack size|shape|wattage|type\b|brand\b|flavou?r", re.I)
MIN_RUN = 3


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_count(text: str) -> int | None:
    m = COUNTER.search(text)
    if not m:
        return None
    raw = "".join(DIGITISH.get(c, c) for c in m.group(1))
    return int(raw) if raw.isdigit() and 0 < int(raw) < 60 else None


def counter_reads(frames: list[dict], height: float) -> list[tuple[int, int]]:
    reads = []
    for f in frames:
        vals = [parse_count(line["text"]) for line in f["lines"] if line["bbox"][1] > 0.85 * height]
        vals = [v for v in vals if v]
        if vals:
            reads.append((f["frame_id"], vals[-1]))
    return reads


def counter_runs(frames: list[dict], height: float) -> list[dict]:
    """Stable counter values: [{value, first_frame, last_frame, n}] from bottom-bar readings."""
    reads = []
    for f in frames:
        vals = [parse_count(line["text"]) for line in f["lines"] if line["bbox"][1] > 0.85 * height]
        vals = [v for v in vals if v]
        if vals:
            reads.append((f["frame_id"], vals[-1]))
    runs: list[dict] = []
    for fid, v in reads:
        if runs and runs[-1]["value"] == v:
            runs[-1]["last_frame"], runs[-1]["n"] = fid, runs[-1]["n"] + 1
        else:
            runs.append({"value": v, "first_frame": fid, "last_frame": fid, "n": 1})
    stable = [r for r in runs if r["n"] >= MIN_RUN]
    merged: list[dict] = []
    for r in stable:  # a misread run in between can split one value: join equal neighbours
        if merged and merged[-1]["value"] == r["value"]:
            merged[-1]["last_frame"], merged[-1]["n"] = r["last_frame"], merged[-1]["n"] + r["n"]
        else:
            merged.append(dict(r))
    return merged


def norm_box(bbox: list[float], w: float, h: float) -> dict:
    return {"x_min": round(max(0, bbox[0]) / w, 4), "y_min": round(max(0, bbox[1]) / h, 4),
            "x_max": round(min(w, bbox[2]) / w, 4), "y_max": round(min(h, bbox[3]) / h, 4)}


def ui_elements(frame: dict, w: float, h: float, *, title: str | None = None) -> list[dict]:
    out = []
    for line in frame["lines"]:
        t = line["text"]
        kind = ("ADD_TO_CART_BUTTON" if re.fullmatch(r"\W*(add|add to cart)\W*", t, re.I) else
                "CART_ICON" if re.search(r"view cart", t, re.I) else
                "CHECKOUT_BUTTON" if re.search(r"proceed to pay|slide to pay|add address to proceed|proceed with phone", t, re.I) else
                "PRODUCT_PRICE" if PRICE.search(t) and re.search(r"off|mrp", t, re.I) else
                "PRODUCT_NAME" if title and t.strip()[:20].lower() == title[:20].lower() else
                "ORDER_CONFIRMATION" if PURCHASE.search(t) else
                "PAYMENT_STATUS" if PAYMENT_OK.search(t) else None)
        if kind:
            out.append({"type": kind, "text": t[:80], "bbox": norm_box(line["bbox"], w, h), "bbox_source": "ocr_text_line"})
    return out


def pdp_segments(frames: list[dict]) -> list[dict]:
    segs: list[dict] = []
    for i, f in enumerate(frames):
        texts = [line["text"] for line in f["lines"]]
        strong = any(PDP_STRONG.search(t) for t in texts)
        weak = sum(bool(PDP_WEAK.search(t)) for t in texts)
        if strong or weak >= 2:
            if segs and i - segs[-1]["last_index"] <= 3:
                segs[-1]["frames"].append(f)
                segs[-1]["last_index"] = i
            else:
                segs.append({"frames": [f], "last_index": i})
    return [s for s in segs if len(s["frames"]) >= 2]


def _title_ok(t: str, conf: float) -> bool:
    words = re.findall(r"[A-Za-z]{2,}", t)
    return (len(words) >= 2 and 10 <= len(t) <= 120 and conf >= 55 and not NOT_TITLE.search(t) and not PRICE.search(t)
            and "%" not in t)


def _main_anchor(t: str) -> bool:
    """The product's own price line (one amount, one discount) or its Net Qty line; carousel rows list several."""
    if re.search(r"net qty", t, re.I):
        return True
    return len(re.findall(r"%\s*off", t, re.I)) == 1 and bool(PRICE.search(t) or re.search(r"\b\d{3,6}\b", t))


def segment_product(seg: dict) -> dict:
    """Title = the line(s) directly above the selling-price / discount / Net Qty line, voted across frames;
    fallback: the truncated title in the top bar. Price = the amount on a "₹X ... N% OFF" line, voted."""
    titles, header = collections.Counter(), collections.Counter()
    brand = None
    prices = collections.Counter()
    for f in seg["frames"]:
        lines = sorted(f["lines"], key=lambda line: line["bbox"][1])
        for i, line in enumerate(lines):
            t = re.sub(r"\s+", " ", line["text"]).strip(" -|>»~\\/[]J\"'=“”")
            if (m := BRAND.search(t)) and not brand:
                brand = m.group(1).strip()
            if pm := PRICE_LINE.search(t):
                prices[pm.group(1).replace(",", "")] += 1
            if 25 < line["bbox"][1] < 70 and t.endswith(("...", "..", "…")) and _title_ok(t.rstrip(".…"), line["confidence"]):
                header[t] += 1
            if TITLE_ANCHOR.search(t) and _main_anchor(t):
                above = [x for x in lines[max(0, i - 3):i] if 0 < line["bbox"][1] - x["bbox"][3] < 70]
                parts = [re.sub(r"\s+", " ", x["text"]).strip(" -|>»~") for x in above if _title_ok(x["text"], x["confidence"])]
                if parts:
                    titles[" ".join(parts[-2:])] += 1
    best = titles.most_common(1)[0] if titles else None
    if best and (best[1] >= 3 or (best[1] >= 2 and not header)):
        name, votes, source = best[0], best[1], "line above price"
    elif header:
        name, votes, source = header.most_common(1)[0][0], header.most_common(1)[0][1], "top bar (truncated)"
    else:
        name, votes, source = None, 0, None
    top_price = prices.most_common(1)[0] if prices else None
    price = top_price[0] if top_price and top_price[1] >= 2 else None
    return {"name": name, "brand": brand, "price": float(price) if price else None, "currency": "INR" if price else None,
            "title_votes": votes, "title_source": source, "price_votes": top_price[1] if top_price else 0}


def empty_product() -> dict:
    return {"name": None, "brand": None, "price": None, "currency": None, "quantity": None, "merchant": None,
            "category": None, "url": None}


def draft(store: LabelStore, video: str) -> dict:
    ocr_path = store.qc / "ocr" / f"{video}.jsonl"
    frames = sorted((json.loads(line) for line in ocr_path.open()), key=lambda r: r["frame_id"])
    frames = [f for f in frames if not is_sensitive(" ".join(line["text"] for line in f["lines"]))]
    fps = store.fps()
    by_id = {r["frame_id"]: r for r in store.index()[video]}
    w, h = Image.open(store.qc / by_id[1]["path"]).size
    ts = lambda fid: round((fid - 1) / fps, 2)  # noqa: E731
    fmap = {f["frame_id"]: f for f in frames}
    anns: list[dict] = []

    def add(activity, frame_id, *, end_frame=None, window_start=None, product=None, ui=None, evidence="", confidence="LOW", rule=""):
        for el in ui or []:
            el["text"] = redact(el["text"])
        anns.append({"sample_id": f"{video}#f{frame_id}", "video_id": video, "frame_number": frame_id,
                     "timestamp_seconds": ts(frame_id), "end_frame_number": end_frame,
                     "end_timestamp_seconds": ts(end_frame) if end_frame else None, "activity": activity,
                     "action_window_start_seconds": ts(window_start) if window_start else None,
                     "product": {**empty_product(), **(product or {})}, "ui_elements": ui or [], "evidence": redact(evidence),
                     "confidence": confidence, "annotation_source": "AI_GENERATED", "requires_human_review": True,
                     "rule": rule, "review": None})

    # product-detail segments (also used to attribute cart adds)
    segs = []
    merged_segs: list[dict] = []
    for seg in pdp_segments(frames):  # the same product page re-opened within 30 s is one viewing
        p = segment_product(seg)
        prev = merged_segs[-1] if merged_segs else None
        same = prev and ((p["name"] and prev["p"]["name"] and p["name"][:20].lower() == prev["p"]["name"][:20].lower())
                         or (not p["name"] and not prev["p"]["name"] and p["brand"] and p["brand"] == prev["p"]["brand"]))
        if same and seg["frames"][0]["frame_id"] - prev["seg"]["frames"][-1]["frame_id"] <= 30 * fps:
            prev["seg"]["frames"] += seg["frames"]
            prev["p"] = segment_product(prev["seg"])
        else:
            merged_segs.append({"seg": seg, "p": p})
    for item in merged_segs:
        seg, p = item["seg"], item["p"]
        first, last = seg["frames"][0]["frame_id"], seg["frames"][-1]["frame_id"]
        segs.append((first, last, p))
        prod = {k: p[k] for k in ("name", "brand", "price", "currency")}
        conf = "MEDIUM" if p["name"] else "LOW"
        add("PRODUCT_VIEWED", first, end_frame=last, product=prod,
            ui=ui_elements(seg["frames"][0], w, h, title=p["name"]),
            evidence=(f"Product-detail page cues on {len(seg['frames'])} OCR'd frames ({ts(first)}–{ts(last)} s). "
                      + (f"Title from the {p['title_source']}, read on {p['title_votes']} frames" if p['name'] else "No reliable title read")
                      + (f"; price ₹{p['price']:g} on a 'N% OFF' line on {p['price_votes']} frames" if p['price'] else "")
                      + ". A product page being open is evidence of viewing, not of interest or purchase."),
            confidence=conf, rule="pdp_cues")

    # searches
    last_q: dict[str, int] = {}
    for f in frames:
        for line in f["lines"]:
            if m := SEARCH.search(line["text"]):
                q = m.group(1).strip().rstrip(".,")
                if f["frame_id"] - last_q.get(q.lower(), -10_000) > 60 * fps:
                    add("PRODUCT_SEARCHED", f["frame_id"], product={"name": None}, ui=[],
                        evidence=f"Results heading read: \"{line['text'][:80]}\" (query \"{q}\").", confidence="HIGH",
                        rule="showing_results_for")
                    anns[-1]["search_query"] = q
                last_q[q.lower()] = f["frame_id"]

    # cart counter changes
    runs = counter_runs(frames, h)
    reads = counter_reads(frames, h)
    for prev, cur in zip([None] + runs[:-1], runs):
        after = prev["last_frame"] if prev else 0
        cur["first_frame"] = next((fid for fid, v in reads if fid > after and v == cur["value"]), cur["first_frame"])
        f = fmap[cur["first_frame"]]
        if prev is None:
            attributed = next((p for s, e, p in reversed(segs) if s <= cur["first_frame"] and cur["first_frame"] - e <= 20 * fps), None)
            add("ADDED_TO_CART", cur["first_frame"], product={**({"name": attributed["name"]} if attributed and attributed["name"] else {})},
                ui=ui_elements(f, w, h), confidence="LOW", rule="counter_first_seen",
                evidence=(f"Cart bar first read as {cur['value']} items at {ts(cur['first_frame'])} s (stable on {cur['n']} frames). "
                          "Something was added, but the cart may already have held items, so the quantity is unknown."
                          + (f" A product page for \"{attributed['name']}\" was open just before (attribution not verified)." if attributed and attributed["name"] else "")))
            continue
        delta = cur["value"] - prev["value"]
        if delta == 0:
            continue
        attributed = next((p for s, e, p in reversed(segs) if s <= cur["first_frame"] and cur["first_frame"] - e <= 20 * fps), None)
        act = "ADDED_TO_CART" if delta > 0 else "REMOVED_FROM_CART"
        add(act, cur["first_frame"], end_frame=None, window_start=prev["last_frame"],
            product={"quantity": abs(delta), **({"name": attributed["name"]} if attributed and attributed["name"] and delta > 0 else {})},
            ui=ui_elements(f, w, h), confidence="MEDIUM", rule="counter_change",
            evidence=(f"Cart counter {prev['value']} → {cur['value']} items between {ts(prev['last_frame'])} s and "
                      f"{ts(cur['first_frame'])} s (each value stable on ≥{MIN_RUN} frames)."
                      + (" A change of more than 1 may be several separate actions." if abs(delta) > 1 else "")
                      + (f" Product page open just before: \"{attributed['name']}\" (attribution not verified)." if attributed and attributed["name"] and delta > 0 else "")))
    # checkout, purchase, payment, wishlist (first frame of each contiguous run)
    for activity, rx, conf, rule in (("CHECKOUT_STARTED", CHECKOUT, "MEDIUM", "checkout_step"),
                                     ("PURCHASE_CONFIRMED", PURCHASE, "MEDIUM", "order_confirmation_text"),
                                     ("PAYMENT", PAYMENT_OK, "MEDIUM", "payment_success_text"),
                                     ("WISHLISTED", WISHLIST, "MEDIUM", "wishlist_toast")):
        last_hit = -10_000
        for f in frames:
            hit = next((line["text"] for line in f["lines"] if rx.search(line["text"])), None)
            if hit:
                if f["frame_id"] - last_hit > 60 * fps:
                    add(activity, f["frame_id"], ui=ui_elements(f, w, h), confidence=conf, rule=rule,
                        evidence=f"Screen text: \"{hit[:90]}\"." + (" Checkout is not a purchase." if activity == "CHECKOUT_STARTED" else ""))
                last_hit = f["frame_id"]

    anns.sort(key=lambda a: a["frame_number"])
    for k, a in enumerate(anns, 1):
        a["draft_id"] = f"{video}-d{k:03d}"
    return {"dataset": DATASET, "generated": now(), "generator": "ml.annotation.ai_draft v1 (OCR + rules)",
            "video_id": video, "frame_size": [w, h], "fps": fps, "ocr_frames": len(frames),
            "notice": "AI_GENERATED drafts. Not ground truth. Accept or reject each in Admin → Label recordings.",
            "annotations": anns}


def save(doc: dict, store: LabelStore) -> None:
    d = store.qc / "annotations_ai"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{doc['video_id']}.json"
    if path.exists():  # keep earlier review decisions for drafts that still exist
        old = {a["draft_id"]: a.get("review") for a in json.loads(path.read_text())["annotations"]}
        for a in doc["annotations"]:
            a["review"] = old.get(a["draft_id"])
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="*")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    store = LabelStore()
    vids = [p.stem for p in sorted((store.qc / "ocr").glob("sample_*.jsonl"))] if a.all else a.videos
    for v in vids:
        doc = draft(store, v)
        save(doc, store)
        c = collections.Counter(x["activity"] for x in doc["annotations"])
        print(v, dict(c))


if __name__ == "__main__":
    main()
