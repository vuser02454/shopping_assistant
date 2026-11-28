"""ShopWise annotation exchange format: one JSON schema for every dataset, with provenance on every annotation.

    .venv-ml/bin/python -m ml.annotation.exchange export      # -> datasets/annotations_export/*.json
    .venv-ml/bin/python -m ml.annotation.exchange validate <file.json>

Document: {"dataset": {name, source, description, licence, supported_tasks}, "annotations": [...]}
Annotation: {sample_id, frame_number, timestamp_seconds, activity, product{name, brand, price, currency, quantity,
merchant, category, url}, ui_elements[{type, bbox{x_min,y_min,x_max,y_max} (0-1) | null, ...}], evidence,
confidence LOW|MEDIUM|HIGH, annotation_source, requires_human_review} (+ optional extra keys).

annotation_source (what produced the label, never mixed up):
  DATASET_ORIGINAL       shipped with the dataset (Klarna analysts' element labels, Synerise logged event types)
  DERIVED_FROM_ORIGINAL  computed deterministically from original fields (normalised boxes, a price parsed from the
                         labelled price text); the original value is kept alongside
  AI_GENERATED           drafted by a model/rules (the Quick Commerce video drafts): requires_human_review = true
  HUMAN                  saved by a person in Admin → Label recordings

training_rows() is the integration point for the Python training pipeline: it yields only rows that are allowed as
ground truth: DATASET_ORIGINAL / DERIVED_FROM_ORIGINAL / HUMAN. AI_GENERATED rows are refused unless explicitly asked
for as *weak* labels (allow_ai_weak=True), and then they are marked weak.
"""

from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path

from ml.annotation.store import LabelStore
from ml.dataset.fetch_sources import ROOT
from ml.dataset.normalize_labels import ACTIVITIES, ELEMENTS

OUT = ROOT / "annotations_export"
SOURCES = {"DATASET_ORIGINAL", "DERIVED_FROM_ORIGINAL", "AI_GENERATED", "HUMAN"}
CONFIDENCE = {"LOW", "MEDIUM", "HIGH"}
PRODUCT_KEYS = ("name", "brand", "price", "currency", "quantity", "merchant", "category", "url")
SEED = 20261128


class ExchangeError(ValueError):
    pass


# ---------------------------------------------------------------- validation + loading
def validate(doc: dict) -> list[str]:
    errs = []
    ds = doc.get("dataset") or {}
    for k in ("name", "source", "description", "licence", "supported_tasks"):
        if k not in ds:
            errs.append(f"dataset.{k} missing")
    for i, a in enumerate(doc.get("annotations", [])):
        w = f"annotations[{i}] ({a.get('sample_id')})"
        if a.get("activity") not in ACTIVITIES:
            errs.append(f"{w}: activity {a.get('activity')!r} not in the taxonomy")
        if a.get("annotation_source") not in SOURCES:
            errs.append(f"{w}: annotation_source {a.get('annotation_source')!r}")
        if a.get("confidence") not in CONFIDENCE:
            errs.append(f"{w}: confidence {a.get('confidence')!r}")
        if a.get("annotation_source") == "AI_GENERATED" and a.get("requires_human_review") is not True:
            errs.append(f"{w}: AI_GENERATED annotations must have requires_human_review = true")
        prod = a.get("product")
        if not isinstance(prod, dict) or set(PRODUCT_KEYS) - set(prod):
            errs.append(f"{w}: product must have {', '.join(PRODUCT_KEYS)}")
        elif prod.get("price") is not None and (not isinstance(prod["price"], (int, float)) or prod["price"] < 0):
            errs.append(f"{w}: price must be a non-negative number or null")
        for el in a.get("ui_elements", []):
            if el.get("type") not in ELEMENTS:
                errs.append(f"{w}: ui element type {el.get('type')!r}")
            b = el.get("bbox")
            if b is not None:
                vals = [b.get(k) for k in ("x_min", "y_min", "x_max", "y_max")]
                if any(not isinstance(v, (int, float)) or not 0 <= v <= 1 for v in vals) or vals[0] >= vals[2] or vals[1] >= vals[3]:
                    errs.append(f"{w}: bbox must be normalised 0-1 with min < max")
    return errs


def load(path: str | Path) -> dict:
    doc = json.loads(Path(path).read_text())
    errs = validate(doc)
    if errs:
        raise ExchangeError("; ".join(errs[:10]))
    return doc


def training_rows(doc: dict, *, allow_ai_weak: bool = False):
    """Annotations usable as labels. AI drafts only as explicit weak labels, never as ground truth."""
    for a in doc["annotations"]:
        src = a["annotation_source"]
        if src == "AI_GENERATED":
            accepted = (a.get("review") or {}).get("status") == "accepted"
            if not allow_ai_weak or not accepted:
                continue
            yield {**a, "weak_label": True}
        else:
            yield {**a, "weak_label": False}


# ---------------------------------------------------------------- Klarna
KLARNA_DS = {
    "name": "Klarna Product Page Dataset (WTL 50k + screenshots 50k)",
    "source": "https://zenodo.org/records/12605480 · arXiv:2111.02168 (Hotti et al.)",
    "description": "51,701 offline snapshots of e-commerce product pages (8,175 merchants, 8 markets, 2018-19) as rendered "
                   "DOM with per-node layout (WTL) and mobile screenshots (375 px wide, top 2000 px). Analysts labelled "
                   "5 elements per page: Name, Price, Main picture, Add to cart, Cart.",
    "licence": "CC BY-NC-SA 4.0: non-commercial, share-alike; models trained on it are experiment-only in ShopWise",
    "supported_tasks": ["web element localisation (5 classes)", "product name / price extraction from page text",
                        "page-layout recognition"],
}
CURRENCY_MARKS = [("$", "USD"), ("£", "GBP"), ("€", "EUR"), ("EUR", "EUR"), ("USD", "USD"), ("GBP", "GBP"), ("SEK", "SEK"),
                  ("NOK", "NOK")]
KR_MARKET = {"SE": "SEK", "NO": "NOK"}


def klarna_currency(text: str, market: str) -> str | None:
    for mark, cur in CURRENCY_MARKS:
        if mark in text:
            return cur
    if re.search(r"\bkr\b|:-", text, re.I):
        return KR_MARKET.get(market)
    return None


def klarna_annotation(rec: dict) -> dict:
    from ml.evaluation.evaluate import parse_price  # handles US/GB/EU number formats

    w, h = rec["image_size"]
    els, texts = [], {}
    for b in rec["boxes"]:
        if not b["visible"] or b["label"] is None:
            continue
        x, y, bw, bh = b["bbox"]
        x0, y0, x1, y1 = max(0.0, x), max(0.0, y), min(float(w), x + bw), min(float(h), y + bh)
        if x1 - x0 < 1 or y1 - y0 < 1:
            continue
        els.append({"type": b["label"], "original_label": b["original_label"], "text": b["text"][:200],
                    "bbox": {"x_min": round(x0 / w, 4), "y_min": round(y0 / h, 4), "x_max": round(x1 / w, 4), "y_max": round(y1 / h, 4)},
                    "bbox_source": "DERIVED_FROM_ORIGINAL (WTL node box in page px, clipped to the screenshot, ÷ image size)",
                    "label_source": "DATASET_ORIGINAL"})
        texts.setdefault(b["label"], b["text"])
    price_text = texts.get("PRODUCT_PRICE")
    price = parse_price(price_text)
    return {
        "sample_id": rec["page_id"], "frame_number": None, "timestamp_seconds": None, "activity": "UNKNOWN",
        "product": {"name": (texts.get("PRODUCT_NAME") or "").strip() or None, "brand": None, "price": price,
                    "currency": klarna_currency(price_text or "", rec["market"]) if price is not None else None,
                    "quantity": None, "merchant": rec["merchant"], "category": None, "url": None},
        "product_sources": {"name": "DATASET_ORIGINAL (labelled Name node text)",
                            "price": f"DERIVED_FROM_ORIGINAL (parsed from labelled Price text {price_text!r})",
                            "currency": "DERIVED_FROM_ORIGINAL (currency mark in the price text; 'kr' by market)",
                            "merchant": "DATASET_ORIGINAL (folder = merchant domain)"},
        "ui_elements": els, "image": f"{rec['screenshot']}", "image_size": [w, h], "split": rec["split"], "market": rec["market"],
        "evidence": "Crawler snapshot of a product page with analyst element labels. No user was recorded, so no shopping "
                    "action can be inferred (a visible Add-to-cart button is not a click).",
        "confidence": "HIGH", "annotation_source": "DATASET_ORIGINAL", "requires_human_review": False,
    }


def export_klarna(n: int) -> dict:
    ann = ROOT / "klarna_product_page_dataset_WTL_50k" / "processed" / "annotations.jsonl"
    recs = [json.loads(line) for line in ann.open()]
    recs = [r for r in recs if r["screenshot"] and any(b["visible"] for b in r["boxes"])]
    sample = random.Random(SEED).sample(recs, min(n, len(recs)))
    return {"dataset": KLARNA_DS, "sample_of": f"{n} seeded pages of {len(recs)} with a screenshot and a visible labelled element",
            "full_conversion": "ml.annotation.exchange.klarna_annotation(record) for each row of processed/annotations.jsonl",
            "annotations": [klarna_annotation(r) for r in sample]}


# ---------------------------------------------------------------- Synerise
SYNERISE_DS = {
    "name": "Synerise RecSys Challenge 2025 — Universal Behavioral Modeling dataset",
    "source": "https://github.com/Synerise/recsys2025 (code, MIT) · https://recsys.synerise.com (data)",
    "description": "Anonymised e-commerce event logs (product_buy, add_to_cart, remove_from_cart, page_visit, search_query) "
                   "with product properties (category id, 100 price buckets, quantised name embedding). No text, no images.",
    "licence": "CC BY-NC 4.0: non-commercial; models trained on it are experiment-only in ShopWise",
    "supported_tasks": ["next-event / funnel modelling", "churn and propensity prediction", "behavioural features"],
}
SYNERISE_ACT = {"product_buy": "PURCHASE_CONFIRMED", "add_to_cart": "ADDED_TO_CART", "remove_from_cart": "REMOVED_FROM_CART",
                "search_query": "PRODUCT_SEARCHED", "page_visit": "UNKNOWN"}


def export_synerise(clients: int = 3, per_client: int = 25) -> dict:
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    base = ROOT / "synerise_recsys2025" / "data"
    buys = pq.read_table(base / "input" / "product_buy.parquet", columns=["client_id"])
    ids = sorted(set(pc.unique(buys.column("client_id")).to_pylist()))
    chosen = random.Random(SEED).sample(ids, clients)
    props = pq.read_table(base / "product_properties.parquet", columns=["sku", "category", "price"])
    prop = {s: (c, p) for s, c, p in zip(*(props.column(k).to_pylist() for k in ("sku", "category", "price")))}
    events = []
    for t in SYNERISE_ACT:
        cols = ["client_id", "timestamp"] + (["sku"] if t in ("product_buy", "add_to_cart", "remove_from_cart") else
                                             ["url"] if t == "page_visit" else [])
        tbl = pq.read_table(base / "input" / f"{t}.parquet", columns=cols, filters=[("client_id", "in", chosen)])
        for row in tbl.to_pylist():
            events.append({**row, "event": t})
    anns = []
    for c in chosen:
        ev = sorted((e for e in events if e["client_id"] == c), key=lambda e: e["timestamp"])[-per_client:]
        for e in ev:
            cat, bucket = prop.get(e.get("sku"), (None, None))
            anns.append({
                "sample_id": f"client{c}@{e['timestamp'].isoformat()}", "frame_number": None, "timestamp_seconds": None,
                "event_time": e["timestamp"].isoformat(), "client_id": c, "activity": SYNERISE_ACT[e["event"]],
                "product": {"name": None, "brand": None, "price": None, "currency": None, "quantity": None, "merchant": None,
                            "category": None, "url": None},
                "dataset_fields": {"event": e["event"], "sku": e.get("sku"), "category_id": cat, "price_bucket_0_99": bucket,
                                   "url_id": e.get("url")},
                "ui_elements": [],
                "evidence": (f"Logged event '{e['event']}'." + (" Page type is unknown (anonymous url id), so it is not "
                             "evidence of a product view." if e["event"] == "page_visit" else "")),
                "confidence": "HIGH", "annotation_source": "DATASET_ORIGINAL", "requires_human_review": False})
    return {"dataset": SYNERISE_DS, "sample_of": f"last {per_client} events of {clients} seeded clients with purchases",
            "annotations": anns}


# ---------------------------------------------------------------- Quick Commerce
def export_quick_commerce() -> dict:
    store = LabelStore()
    from ml.annotation.ai_draft import DATASET
    anns = []
    for p in sorted((store.qc / "annotations_ai").glob("sample_*.json"), key=lambda p: int(p.stem.split("_")[1])):
        anns += json.loads(p.read_text())["annotations"]
    human = []
    for v in store.index():
        for e in store.load(v)["events"]:
            human.append({"sample_id": f"{v}#f{e['frame_id']}", "video_id": v, "frame_number": e["frame_id"],
                          "timestamp_seconds": e["timestamp"],
                          "activity": "UNKNOWN" if e.get("verification_status") == "needs_review" else e["activity"],
                          "product": {"name": e.get("product_name"), "brand": e.get("brand"), "price": e.get("price"),
                                      "currency": e.get("currency"), "quantity": e.get("quantity"), "merchant": e.get("merchant"),
                                      "category": None, "url": None},
                          "ui_elements": [], "evidence": e.get("notes") or "", "confidence": "HIGH",
                          "annotation_source": "HUMAN", "requires_human_review": False,
                          "from_ai_draft": e.get("from_ai_draft")})
    return {"dataset": DATASET, "annotations": human + anns,
            "counts": {"HUMAN": len(human), "AI_GENERATED": len(anns)}}


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--klarna-pages", type=int, default=50)
    v = sub.add_parser("validate")
    v.add_argument("path")
    a = ap.parse_args()
    if a.cmd == "validate":
        errs = validate(json.loads(Path(a.path).read_text()))
        print("valid" if not errs else "\n".join(errs[:50]))
        raise SystemExit(1 if errs else 0)
    OUT.mkdir(parents=True, exist_ok=True)
    for name, doc in (("klarna_product_pages.sample.json", export_klarna(a.klarna_pages)),
                      ("synerise_recsys2025.sample.json", export_synerise()),
                      ("quick_commerce_recordings.json", export_quick_commerce())):
        errs = validate(doc)
        if errs:
            raise SystemExit(f"{name}: {errs[:5]}")
        (OUT / name).write_text(json.dumps(doc, indent=1, ensure_ascii=False, default=str))
        print(f"{name}: {len(doc['annotations'])} annotations, valid")


if __name__ == "__main__":
    main()
