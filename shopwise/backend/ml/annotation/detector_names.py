"""Fill product names in AI drafts with the trained element detector (Klarna-trained; applied to app recordings).

    PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.annotation.detector_names --all

For each drafted PRODUCT_VIEWED, the detector looks at up to 3 frames of that viewing; the text inside its top
PRODUCT_NAME box (score >= 0.5), taken from the frame's existing OCR lines, is the detector's name for the product.
* where the rules found no title, that name is filled in (name_source "element detector box + OCR") and the adds made
  while that product page was open inherit it;
* where the rules did find a title, the two are compared (token F1 >= 0.8 = agree): a measure of how well the
  web-page detector transfers to these apps. Agreement is not accuracy: neither side is ground truth.
Drafts stay AI_GENERATED and requires_human_review. Run after ml.annotation.ai_draft (which rebuilds drafts without it).
"""

from __future__ import annotations

import argparse
import collections
import json
import re

import torch
from PIL import Image
from torchvision.transforms.functional import pil_to_tensor

from ml.annotation.store import LabelStore
from ml.evaluation.evaluate import device, load_detector, name_match

NAME_SOURCE = "element detector box + OCR (AI)"


def text_in_box(lines: list[dict], box: list[float]) -> str | None:
    x0, y0, x1, y1 = box
    picked = []
    for line in sorted(lines, key=lambda line: line["bbox"][1]):
        lx0, ly0, lx1, ly1 = line["bbox"]
        h = max(1.0, ly1 - ly0)
        if min(ly1, y1) - max(ly0, y0) >= 0.5 * h and min(lx1, x1) - max(lx0, x0) > 0 and line["confidence"] >= 50:
            picked.append(re.sub(r"\s+", " ", line["text"]).strip(" -|>»~"))
    text = " ".join(p for p in picked if p)
    return text if len(re.findall(r"[A-Za-z]{2,}", text)) >= 2 and len(text) <= 160 else None


@torch.no_grad()
def name_box(model, classes, dev, path) -> tuple[list[float], float] | None:
    img = pil_to_tensor(Image.open(path).convert("RGB")).float().div(255).to(dev)
    out = model([img])[0]
    k = classes.index("PRODUCT_NAME") + 1
    best = None
    for box, lab, sc in zip(out["boxes"].cpu(), out["labels"].cpu(), out["scores"].cpu()):
        if int(lab) == k and float(sc) >= 0.5 and (best is None or float(sc) > best[1]):
            best = ([float(v) for v in box], float(sc))
    return best


def run(videos: list[str], version: str = "v1") -> dict:
    store = LabelStore()
    dev = device()
    model, cfg, _, _ = load_detector(version, dev)
    stats = collections.Counter()
    for v in videos:
        path = store.qc / "annotations_ai" / f"{v}.json"
        ocr_path = store.qc / "ocr" / f"{v}.jsonl"
        if not path.exists() or not ocr_path.exists():
            continue
        doc = json.loads(path.read_text())
        ocr = {r["frame_id"]: r["lines"] for r in map(json.loads, ocr_path.open())}
        for a in doc["annotations"]:
            if a["activity"] != "PRODUCT_VIEWED":
                continue
            start, end = a["frame_number"], a.get("end_frame_number") or a["frame_number"]
            cand = [f for f in sorted(ocr) if start <= f <= end]
            picks = cand[:: max(1, len(cand) // 3)][:3]
            names = collections.Counter()
            for fid in picks:
                hit = name_box(model, cfg.classes, dev, store.frame_path(v, fid))
                if hit and (t := text_in_box(ocr[fid], hit[0])):
                    names[t] += 1
            stats["views"] += 1
            if not names:
                stats["detector_found_nothing"] += 1
                continue
            det_name = names.most_common(1)[0][0]
            a["detector_name"] = det_name
            rules = a["product"].get("name")
            if rules:
                stem = rules.rstrip(".… ").lower()
                truncated = rules.rstrip().endswith(("..", "…"))
                # the rules' title is part of the detector's (top-bar title cut with "..", or one line of a title
                # wrapped over two lines): same product, the detector read more of the name
                prefix = (len(stem) >= 15 and stem in det_name.lower()) or (
                    truncated and len(stem) >= 10 and det_name.lower().startswith(stem[: max(10, len(stem) - 2)]))
                agree = prefix or name_match(det_name, rules)
                a["detector_agrees_with_rules"] = bool(agree)
                stats["agree" if agree else "disagree"] += 1
                if not agree and (a.get("title_source") or "").startswith("top bar"):
                    # the top bar can show a promo banner ("recently added: ...") instead of this page's title
                    a["rules_name"] = rules
                    a["product"]["name"] = det_name
                    a["name_source"] = NAME_SOURCE + "; replaces a top-bar title that disagreed"
                    stats["top_bar_title_replaced"] += 1
                elif prefix and len(det_name) > len(stem):
                    a["product"]["name"] = det_name
                    a["name_source"] = NAME_SOURCE + "; extends the title the rules read"
                    stats["full_name_replaced_truncated"] += 1
            else:
                a["product"]["name"] = det_name
                a["name_source"] = NAME_SOURCE
                a["evidence"] += f" Name read inside the element detector's PRODUCT_NAME box: \"{det_name}\" (AI, unverified)."
                stats["filled"] += 1
                # adds made while this product page was open inherit the name
                for b in doc["annotations"]:
                    if (b["activity"] == "ADDED_TO_CART" and not b["product"].get("name")
                            and start <= b["frame_number"] <= end + 40):
                        b["product"]["name"] = det_name
                        b["name_source"] = NAME_SOURCE
                        b["evidence"] += f" Product page open: \"{det_name}\" (name from the element detector; unverified)."
                        stats["adds_named"] += 1
        doc["detector_names"] = {"model": f"element-detection/element-detector-{version}", "note": NAME_SOURCE}
        path.write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    return dict(stats)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--version", default="v1")
    a = ap.parse_args()
    store = LabelStore()
    vids = sorted(store.index(), key=lambda x: int(x.split("_")[1])) if a.all else a.videos
    print(json.dumps(run(vids, a.version)))
