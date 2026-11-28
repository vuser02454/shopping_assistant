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
from ml.annotation.buttons import transitions as button_transitions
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
                      r"placing your order|payment processing|open your upi app|total payable|select payment option|"
                      r"add address details|your address has been saved|choose (?:a )?payment|select (?:a )?payment", re.I)
PURCHASE = re.compile(r"order (?:placed|confirmed|successful)|thank you for (?:your )?order|your order is (?:confirmed|on the way)|"
                      r"order has been placed", re.I)
# Policy text that mentions an order without confirming one ("Once order placed, any cancellation may result in a fee")
NOT_CONFIRMATION = re.compile(r"\b(?:once|if|when|after|before|until)\b[^.]{0,30}\b(?:order|payment)\b|cancell?ation|refund|policy", re.I)
PAYMENT_OK = re.compile(r"payment (?:successful|received|complete)|paid successfully|transaction successful", re.I)
WISHLIST = re.compile(r"added to (?:your )?wishlist|saved to wishlist|added to your list", re.I)
PRICE = re.compile(r"[₹¥]\s?(\d{1,3}(?:,\d{2,3})*|\d{2,6})(?!\d)")
# A selling price line: "₹129 ₹999 87% OFF". "₹125 OFF" (a coupon) and payment-offer lines are not prices.
PRICE_LINE = re.compile(r"[₹¥]\s?(\d{1,3}(?:,\d{2,3})*|\d{2,6})(?!\d)(?!\s*off).*\d{1,2}\s?%\s*off", re.I)
TITLE_ANCHOR = re.compile(r"\d{1,2}\s?%\s*off|net qty|^\W*\d+\s*(?:pieces?|pack|g|kg|ml|l)\b", re.I)
# Lines that are page furniture, policy text or a spec-table row, never a product title. Whole words only
# ("cart" must not reject "Cartridges"); spec-row labels only at the start of a line ("Flavour: Unflavoured" is a row,
# "Pizza Flavour Combo" is a title).
NOT_TITLE = re.compile(r"\b(eligible|refund|replacement|delivery|offers?|explore|highlights|details|similar|bought together|"
                       r"view cart|items?|recorder|showing results|cart|coupons?|save|mins?|policy|description|"
                       r"you might|payment|bill|to pay|proceed|address|seller|information|returns?|condition|warranty|"
                       r"included in|verification|kills|product is|while every|actual product)\b|"
                       r"^\W*(power source|skin type|colou?r|material|quantity|pack size|shape|wattage|type|brand|flavou?r)\b", re.I)
MIN_RUN = 3


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_count(text: str) -> int | None:
    m = COUNTER.search(text)
    if not m:
        return None
    raw = "".join(DIGITISH.get(c, c) for c in m.group(1))
    return int(raw) if raw.isdigit() and 0 < int(raw) < 60 else None


CLEAN_COUNT = re.compile(r"(?:^|[^\w])(\d{1,2})\s?(?i:items?)\b")
MIN_SINGLE_CONF = 35


def counter_reads(frames: list[dict], height: float) -> list[dict]:
    """Bottom-bar counter readings: [{frame_id, value, clean, conf}]. clean = read as "<digits> item(s)" exactly."""
    reads = []
    for f in frames:
        best = None
        for line in f["lines"]:
            if line["bbox"][1] <= 0.85 * height:
                continue
            v = parse_count(line["text"])
            if v:
                best = {"frame_id": f["frame_id"], "value": v, "conf": line["confidence"],
                        "clean": bool((m := CLEAN_COUNT.search(line["text"])) and int(m.group(1)) == v)}
        if best:
            reads.append(best)
    return reads


def counter_runs(frames: list[dict], height: float) -> list[dict]:
    """Accepted counter states, in order: [{value, first_frame, last_frame, n, kind}].

    kind "stable": the value was read on >= MIN_RUN consecutive readings.
    kind "single": a short reading (1-2 frames) accepted only when it is exactly previous + 1 (or the first value),
    read cleanly as "<n> item(s)" with OCR confidence >= MIN_SINGLE_CONF, and no later stable value is lower.
    Everything else (misreads like 3 -> 31 -> 3) is ignored. Equal neighbours are joined.
    """
    reads = counter_reads(frames, height)
    runs: list[dict] = []
    for r in reads:
        if runs and runs[-1]["value"] == r["value"]:
            cur = runs[-1]
            cur["last_frame"], cur["n"] = r["frame_id"], cur["n"] + 1
            cur["clean"] |= r["clean"]
            cur["conf"] = max(cur["conf"], r["conf"])
        else:
            runs.append({"value": r["value"], "first_frame": r["frame_id"], "last_frame": r["frame_id"], "n": 1,
                         "clean": r["clean"], "conf": r["conf"]})
    accepted: list[dict] = []
    for i, r in enumerate(runs):
        nxt = next((x for x in runs[i + 1:] if x["n"] >= MIN_RUN), None)
        if r["n"] >= MIN_RUN:
            kind = "stable"
        elif (r["clean"] and r["conf"] >= MIN_SINGLE_CONF and (nxt is None or nxt["value"] >= r["value"])
              and ((accepted and r["value"] == accepted[-1]["value"] + 1) or (not accepted and nxt is not None))):
            kind = "single"
        else:
            continue
        if accepted and accepted[-1]["value"] == r["value"]:
            last = accepted[-1]
            last["last_frame"], last["n"] = r["last_frame"], last["n"] + r["n"]
            last["kind"] = "stable" if "stable" in (last["kind"], kind) else "single"
        else:
            accepted.append({k: r[k] for k in ("value", "first_frame", "last_frame", "n")} | {"kind": kind})
    # A two-digit count that loses a digit ("11 items" read as "1 items") looks like a big drop followed by a rise
    # back above the old value: drop such readings and join the neighbours again.
    cleaned: list[dict] = []
    for i, r in enumerate(accepted):
        prev = cleaned[-1] if cleaned else None
        nxt = accepted[i + 1] if i + 1 < len(accepted) else None
        if prev and nxt and r["value"] < 10 <= prev["value"] and r["value"] < prev["value"] and nxt["value"] >= prev["value"]:
            continue
        if prev and prev["value"] == r["value"]:
            prev["last_frame"], prev["n"] = r["last_frame"], prev["n"] + r["n"]
        else:
            cleaned.append(r)
    return cleaned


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


CART_SCREEN = re.compile(r"^\W*(your )?cart\W*$|bill (summary|details)|click to pay|proceed to pay|to pay\b|checkout", re.I)


def pdp_segments(frames: list[dict]) -> list[dict]:
    """Runs of product-detail frames. Up to 2 non-product frames may sit inside a run (scrolling, an image viewer),
    but a cart or checkout screen in between always ends it: what follows is another product page."""
    segs: list[dict] = []
    cart_since_last = False
    for i, f in enumerate(frames):
        texts = [line["text"] for line in f["lines"]]
        strong = any(PDP_STRONG.search(t) for t in texts)
        weak = sum(bool(PDP_WEAK.search(t)) for t in texts)
        cart = any(CART_SCREEN.search(t) for t in texts)
        if cart or not (strong or weak >= 2):   # cart lists also show "Net Qty": a cart screen is never a product page
            cart_since_last |= cart
            continue
        if True:
            if segs and i - segs[-1]["last_index"] <= 3 and not cart_since_last:
                segs[-1]["frames"].append(f)
                segs[-1]["last_index"] = i
            else:
                segs.append({"frames": [f], "last_index": i})
            cart_since_last = False
    return [s for s in segs if len(s["frames"]) >= 2]


QTY_START = re.compile(r"^\W*(net qty|\d+\s*(pack|packs|pcs|pieces|piece|pc|g|gm|kg|ml|l|ltr)\b)", re.I)
PACK_TAIL = re.compile(r"\s+\d+\s*(pack|pc|pcs)\s*\([^)]*\)\s*$", re.I)


def _title_ok(t: str, conf: float) -> bool:
    words = re.findall(r"[A-Za-z]{2,}", t)
    return (len(words) >= 2 and 10 <= len(t) <= 120 and conf >= 55 and not NOT_TITLE.search(t) and not PRICE.search(t)
            and "%" not in t and not QTY_START.match(t))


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
                    titles[PACK_TAIL.sub("", " ".join(parts[-2:])).strip()] += 1
    best = titles.most_common(1)[0] if titles else None
    # a title read right above the product's own price / Net Qty line wins over the top bar, which can be a promo
    # banner ("recently added: ...") rather than this page's title
    if best and best[1] >= 2:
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
    all_frames = len(frames)
    # Privacy guard (same rule as the app): a frame with card / OTP / password / banking text is not read at all.
    # It also catches rows of 4-digit prices that look like a card number; those frames are skipped too (counted below).
    guarded = {f["frame_id"] for f in frames if is_sensitive(" ".join(line["text"] for line in f["lines"]))}
    frames = [f for f in frames if f["frame_id"] not in guarded]
    skipped_sensitive = all_frames - len(frames)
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

    order = [f["frame_id"] for f in frames]
    pos = {fid: i for i, fid in enumerate(order)}
    reads = counter_reads(frames, h)

    # cart counter changes (computed first: they also separate product viewings)
    changes = []
    runs = counter_runs(frames, h)
    for prev, cur in zip([None] + runs[:-1], runs):
        after = prev["last_frame"] if prev else 0
        first_new = next((r["frame_id"] for r in reads if r["frame_id"] > after and r["value"] == cur["value"]), cur["first_frame"])
        changes.append({"prev": prev, "cur": cur, "frame": first_new})

    # searches
    searches, last_q = [], {}
    for f in frames:
        for line in f["lines"]:
            if m := SEARCH.search(line["text"]):
                q = m.group(1).strip().rstrip(".,")
                if f["frame_id"] - last_q.get(q.lower(), -10_000) > 60 * fps:
                    searches.append((f["frame_id"], q, line["text"]))
                last_q[q.lower()] = f["frame_id"]
    # type-ahead: results shown while the query was still being typed ("ao" -> "aoc", "be" -> "besan") are part of the
    # later, longer search; keep only the completed query
    searches = [x for i, x in enumerate(searches)
                if not any(y[0] > x[0] and ((y[0] - x[0] <= 15 * fps and y[1].lower().startswith(x[1].lower())
                                             and len(y[1]) > len(x[1]))
                                            or (len(x[1].strip()) <= 2 and y[0] - x[0] <= 5 * fps))
                           for y in searches[i + 1:])]
    cart_frames = [f["frame_id"] for f in frames if any(CART_SCREEN.search(line["text"]) for line in f["lines"])]
    barriers = sorted([s_[0] for s_ in searches] + [c["frame"] for c in changes if c["prev"]] + cart_frames)

    # product-detail segments. Two segments are ONE viewing only if they are <= 30 s apart, nothing happened in
    # between (no search, no cart change) and their names/brands do not conflict.
    def compatible(a: dict, b: dict) -> bool:
        if a["name"] and b["name"]:
            return a["name"][:20].lower() == b["name"][:20].lower()
        return not (a["brand"] and b["brand"] and a["brand"] != b["brand"])

    merged_segs: list[dict] = []
    merges = 0
    for seg in pdp_segments(frames):
        p = segment_product(seg)
        prev = merged_segs[-1] if merged_segs else None
        if prev:
            gap_from, gap_to = prev["seg"]["frames"][-1]["frame_id"], seg["frames"][0]["frame_id"]
            quiet = not any(gap_from < b_ < gap_to for b_ in barriers)
            if quiet and gap_to - gap_from <= 30 * fps and compatible(prev["p"], p):
                prev["seg"]["frames"] += seg["frames"]
                prev["p"] = segment_product(prev["seg"])
                merges += 1
                continue
        merged_segs.append({"seg": seg, "p": p})
    segs = []
    for item in merged_segs:
        seg, p = item["seg"], item["p"]
        first, last = seg["frames"][0]["frame_id"], seg["frames"][-1]["frame_id"]
        repeat_of = next((a_["draft_ref"] for a_ in reversed(anns) if a_["activity"] == "PRODUCT_VIEWED" and p["name"]
                          and (a_["product"]["name"] or "")[:20].lower() == p["name"][:20].lower()), None)
        segs.append((first, last, p))
        prod = {k: p[k] for k in ("name", "brand", "price", "currency")}
        title_source = p.get("title_source")
        add("PRODUCT_VIEWED", first, end_frame=last, product=prod,
            ui=ui_elements(seg["frames"][0], w, h, title=p["name"]),
            evidence=(f"Product-detail page cues on {len(seg['frames'])} OCR'd frames ({ts(first)}–{ts(last)} s). "
                      + (f"Title from the {p['title_source']}, read on {p['title_votes']} frames" if p['name'] else "No reliable title read")
                      + (f"; price ₹{p['price']:g} on a 'N% OFF' line on {p['price_votes']} frames" if p['price'] else "")
                      + ". A product page being open is evidence of viewing, not of interest or purchase."
                      + (" The same product was viewed earlier with other activity in between: a repeat view, not a duplicate." if repeat_of else "")),
            confidence="MEDIUM" if p["name"] else "LOW", rule="pdp_cues")
        anns[-1]["title_source"] = title_source
        anns[-1]["draft_ref"] = f"v{len(segs)}"
        anns[-1]["possible_repeat_of_ref"] = repeat_of

    for fid, q, text in searches:
        add("PRODUCT_SEARCHED", fid, product={}, evidence=f"Results heading read: \"{text[:80]}\" (query \"{q}\").",
            confidence="HIGH", rule="showing_results_for")
        anns[-1]["search_query"] = q

    def attribute(frame):
        return next((p for s_, e_, p in reversed(segs) if s_ <= frame and frame - e_ <= 20 * fps), None)

    # Button evidence (pixels only): ADD -> stepper in place = an add, exact to the frame. Frames the privacy guard
    # skipped, and the unchanged frames right after them, are not examined.
    ocr_ids = sorted(fmap) + sorted(guarded)
    def guarded_frame(fid):
        last = max((x for x in ocr_ids if x <= fid), default=None)
        return last in guarded
    rows = [r for r in store.index()[video] if not guarded_frame(r["frame_id"])]
    btn = button_transitions([(r["frame_id"], r["timestamp"], str(store.qc / r["path"])) for r in rows])
    used_btn = set()

    def button_in(kind, start_s, end_s):
        for k, e in enumerate(btn):
            if k not in used_btn and e["kind"] == kind and start_s - 0.5 <= e["timestamp"] <= end_s + 0.5:
                used_btn.add(k)
                return e
        return None

    def button_ui(e):
        return [{"type": "ADD_TO_CART_BUTTON", "text": "ADD → − 1 +" if e["kind"] == "add" else "− 1 + → ADD",
                 "bbox": norm_box(e["box"], w, h), "bbox_source": "pixel_button_detector"}]

    for c in changes:
        prev, cur, fid = c["prev"], c["cur"], c["frame"]
        att = attribute(fid)
        single = cur["kind"] == "single"
        if prev is None:
            b_ = button_in("add", ts(fid) - 10, ts(fid))
            efid = b_["frame_id"] if b_ else fid
            att = attribute(efid) or att
            add("ADDED_TO_CART", efid, product={**({"name": att["name"]} if att and att["name"] else {})},
                ui=(button_ui(b_) if b_ else []) + ui_elements(fmap[fid], w, h), confidence="MEDIUM" if b_ else "LOW",
                rule="counter_first_seen+button" if b_ else "counter_first_seen",
                evidence=(f"Cart bar first read as {cur['value']} items at {ts(fid)} s ({cur['kind']} reading, {cur['n']} frames). "
                          + (f"The ADD button turned into a − 1 + stepper at {ts(efid)} s (exact). Earlier cart contents unknown, so quantity is unknown."
                             if b_ else "Something was added, but the cart may already have held items, so quantity and time are unknown.")
                          + (f" Product page open: \"{att['name']}\"." if att and att["name"] else "")))
            anns[-1]["timing"] = "exact (±0.5 s)" if b_ else "unknown (counter first seen)"
            continue
        delta = cur["value"] - prev["value"]
        if delta == 0:
            continue
        # exact when the old value was read on the previous OCR'd frame, or at most 1 s earlier (frames in between
        # were skipped as unchanged); else a window, unless a button change inside the window pins the moment
        exact = pos.get(fid, 0) - pos.get(prev["last_frame"], -99) == 1 or ts(fid) - ts(prev["last_frame"]) <= 1.0
        b_ = button_in("add" if delta > 0 else "remove", ts(prev["last_frame"]), ts(fid))
        efid = b_["frame_id"] if b_ else fid
        if b_ and delta > 0:
            att = attribute(efid) or att
        act = "ADDED_TO_CART" if delta > 0 else "REMOVED_FROM_CART"
        add(act, efid, window_start=None if (exact or b_) else prev["last_frame"],
            product={"quantity": abs(delta), **({"name": att["name"]} if att and att["name"] and delta > 0 else {})},
            ui=(button_ui(b_) if b_ else []) + ui_elements(fmap[fid], w, h),
            confidence="MEDIUM" if (b_ or not single) else "LOW",
            rule=("counter_change+button" if b_ else "counter_single_reading" if single else "counter_change"),
            evidence=(f"Cart counter {prev['value']} → {cur['value']} items. "
                      + (f"The button at the item changed {'ADD → − 1 +' if delta > 0 else '− 1 + → ADD'} at {ts(efid)} s (exact); the counter shows the new value at {ts(fid)} s. "
                         if b_ else f"Exact to one frame: {ts(prev['last_frame'])} s still showed {prev['value']}, {ts(fid)} s shows {cur['value']}. "
                         if exact else f"Changed between {ts(prev['last_frame'])} s and {ts(fid)} s (the bar was not readable in between). ")
                      + ("New value read on only 1-2 frames (accepted because it is exactly +1, read cleanly and not contradicted later). "
                         if single else f"New value stable on {cur['n']} readings. ")
                      + ("A change of more than 1 may be several separate actions." if abs(delta) > 1 else "")
                      + (f" Product page open: \"{att['name']}\"" + (" (attribution not verified)." if not b_ else ".") if att and att["name"] and delta > 0 else "")))
        anns[-1]["timing"] = "exact (±0.5 s)" if (exact or b_) else "window"

    # button changes with no counter change (counter unreadable, privacy-skipped or the recording ended)
    for k, e in enumerate(btn):
        if k in used_btn or any(a_["activity"] in ("ADDED_TO_CART", "REMOVED_FROM_CART") and abs(a_["timestamp_seconds"] - e["timestamp"]) <= 3 for a_ in anns):
            continue
        att = attribute(e["frame_id"]) if e["kind"] == "add" else None
        add("ADDED_TO_CART" if e["kind"] == "add" else "REMOVED_FROM_CART", e["frame_id"],
            product={"quantity": 1, **({"name": att["name"]} if att and att["name"] else {})}, ui=button_ui(e),
            confidence="MEDIUM" if e["kind"] == "add" else "LOW", rule="button_change",
            evidence=(f"The button changed {'ADD → − 1 + (the item went into the cart)' if e['kind'] == 'add' else '− 1 + → ADD (the item left the cart)'} "
                      f"at {ts(e['frame_id'])} s, in place, between frames ≤1 s apart (exact). No cart-counter change was readable around it."
                      + (f" Product page open: \"{att['name']}\"." if att and att["name"] else "")))
        anns[-1]["timing"] = "exact (±0.5 s)"

    # checkout, purchase, payment, wishlist (first frame of each contiguous run)
    for activity, rx, conf, rule in (("CHECKOUT_STARTED", CHECKOUT, "MEDIUM", "checkout_step"),
                                     ("PURCHASE_CONFIRMED", PURCHASE, "MEDIUM", "order_confirmation_text"),
                                     ("PAYMENT", PAYMENT_OK, "MEDIUM", "payment_success_text"),
                                     ("WISHLISTED", WISHLIST, "MEDIUM", "wishlist_toast")):
        last_hit = -10_000
        for f in frames:
            hit = next((line["text"] for line in f["lines"] if (rx.search(line["text"]) or (
                        activity == "CHECKOUT_STARTED" and line["bbox"][1] < 0.12 * h and re.fullmatch(r"\W*checkout\W*", line["text"], re.I)))
                        and not (activity in ("PURCHASE_CONFIRMED", "PAYMENT") and NOT_CONFIRMATION.search(line["text"]))), None)
            if hit:
                if f["frame_id"] - last_hit > 60 * fps:
                    add(activity, f["frame_id"], ui=ui_elements(f, w, h), confidence=conf, rule=rule,
                        evidence=f"Screen text: \"{hit[:90]}\"." + (" Checkout is not a purchase." if activity == "CHECKOUT_STARTED" else ""))
                last_hit = f["frame_id"]

    anns.sort(key=lambda a: a["frame_number"])
    # drop exact duplicates: same activity, same product/query, within 10 s (counter events are never duplicates)
    kept, dropped = [], 0
    for a_ in anns:
        key = (a_["activity"], (a_["product"]["name"] or a_.get("search_query") or "").lower()[:20])
        if a_["activity"] not in ("ADDED_TO_CART", "REMOVED_FROM_CART") and any(
                (k_["activity"], (k_["product"]["name"] or k_.get("search_query") or "").lower()[:20]) == key
                and a_["timestamp_seconds"] - k_["timestamp_seconds"] <= 10 for k_ in kept[-5:]):
            dropped += 1
            continue
        kept.append(a_)
    anns = kept
    for k, a in enumerate(anns, 1):
        a["draft_id"] = f"{video}-d{k:03d}"
    ref = {a.get("draft_ref"): a["draft_id"] for a in anns if a.get("draft_ref")}
    for a in anns:
        a["possible_repeat_of"] = ref.get(a.pop("possible_repeat_of_ref", None))
        a.pop("draft_ref", None)
    return {"dataset": DATASET, "generated": now(), "generator": "ml.annotation.ai_draft v1 (OCR + rules)",
            "video_id": video, "frame_size": [w, h], "fps": fps, "ocr_frames": len(frames),
            "dedup": {"product_view_segments_merged": merges, "duplicates_dropped": dropped},
            "frames_skipped_by_privacy_guard": skipped_sensitive,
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
