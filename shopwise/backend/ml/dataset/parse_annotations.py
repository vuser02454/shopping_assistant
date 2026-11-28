"""Parse Klarna WTL pages into one compact annotation file (Model B supervision).

    .venv-ml/bin/python -m ml.dataset.parse_annotations [--limit N] [--workers 8]

Reads every <split>/<market>/<merchant>/<page>/elements_metadata.json, keeps the nodes carrying the analysts'
`klarna-ai-label` attribute, and writes datasets/klarna_product_page_dataset_WTL_50k/processed/annotations.jsonl:

    {"page_id": "train/US/www.x.com/123", "split": "train", "market": "US", "merchant": "www.x.com",
     "screenshot": "train/US/www.x.com/123/first.png" | null, "image_size": [375, 2000] | null,
     "n_elements": 1443, "boxes": [{"original_label": "Price", "label": "PRODUCT_PRICE",
     "bbox": [x, y, w, h], "visible": true, "tag": "span", "text": "325 kr"}], "problems": []}

`visible` = the box lies at least half inside the screenshot (screenshots are crops of the top of the page).
Labels come only from the dataset ("annotation_source": "dataset_label", verified by Klarna's analysts).
"""

from __future__ import annotations

import argparse
import json
import os
from multiprocessing import Pool
from pathlib import Path

from ml.dataset.fetch_sources import ROOT
from ml.dataset.inspect_sources import _png_size
from ml.dataset.normalize_labels import element

WTL = ROOT / "klarna_product_page_dataset_WTL_50k" / "raw"
SHOTS = ROOT / "klarna_product_page_dataset_screenshots_50k" / "raw"
OUT = ROOT / "klarna_product_page_dataset_WTL_50k" / "processed" / "annotations.jsonl"


def visible_fraction(bbox: list[float], size: tuple[int, int] | None) -> float:
    if not size:
        return 0.0
    x, y, w, h = bbox
    if w <= 0 or h <= 0:
        return 0.0
    ix = max(0.0, min(x + w, size[0]) - max(x, 0))
    iy = max(0.0, min(y + h, size[1]) - max(y, 0))
    return ix * iy / (w * h)


def parse_page(rel: str) -> dict:
    split, market, merchant, pid = rel.split("/")
    shot = SHOTS / rel / "first.png"
    size = _png_size(shot) if shot.exists() else None
    rec = {"page_id": rel, "split": split, "market": market, "merchant": merchant,
           "screenshot": f"{rel}/first.png" if size else None, "image_size": list(size) if size else None,
           "n_elements": 0, "boxes": [], "problems": [], "annotation_source": "dataset_label"}
    try:
        nodes = json.loads((WTL / rel / "elements_metadata.json").read_bytes())
    except Exception as exc:  # noqa: BLE001
        rec["problems"].append(f"unreadable elements_metadata: {type(exc).__name__}")
        return rec
    rec["n_elements"] = len(nodes)
    for n in nodes:
        orig = (n.get("attributes") or {}).get("klarna-ai-label")
        if not orig:
            continue
        loc, sz = n.get("location") or {}, n.get("size") or {}
        bbox = [float(loc.get("x", 0)), float(loc.get("y", 0)), float(sz.get("width", 0)), float(sz.get("height", 0))]
        if bbox[2] <= 0 or bbox[3] <= 0:
            rec["problems"].append(f"empty box for {orig}")
        rec["boxes"].append({"original_label": orig, "label": element("klarna_wtl", orig), "bbox": bbox,
                             "visible": visible_fraction(bbox, size) >= 0.5, "tag": n.get("tag"),
                             "text": (n.get("text_local") or n.get("text") or "")[:200]})
    labels = [b["original_label"] for b in rec["boxes"]]
    rec["problems"] += [f"duplicate label {lab}" for lab in sorted(set(labels)) if labels.count(lab) > 1]
    return rec


def pages(limit: int | None = None) -> list[str]:
    out = sorted(str(p.relative_to(WTL)) for p in WTL.glob("*/*/*/*") if p.is_dir())
    return out[:limit] if limit else out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    todo = pages(a.limit)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    with tmp.open("w") as f, Pool(a.workers) as pool:
        for i, rec in enumerate(pool.imap(parse_page, todo, chunksize=32), 1):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if i % 5000 == 0:
                print(f"{i}/{len(todo)}", flush=True)
    tmp.replace(OUT)
    print(f"wrote {len(todo)} pages to {OUT}")


if __name__ == "__main__":
    main()
