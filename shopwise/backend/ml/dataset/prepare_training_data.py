"""Build leakage-free training/validation/test sets.

    .venv-ml/bin/python -m ml.dataset.prepare_training_data klarna
    .venv-ml/bin/python -m ml.dataset.prepare_training_data quick_commerce

Klarna (element detection): Klarna's own merchant-disjoint train/test split is kept as the test set; 15% of the
*train merchants* (seeded) become validation, so no merchant spans two splits. Near-duplicate screenshots that would
cross splits (deduplicate.py hashes) are dropped from the later split. Only pages with a screenshot and at least one
visible, non-empty box are kept; boxes are clipped to the screenshot.
Output: klarna_product_page_dataset_WTL_50k/processed/{train,val,test}.jsonl + splits_report.json.

Quick Commerce (activity): splits whole recordings (sessions), never frames. Recordings that share near-identical
frames are grouped and always land in the same split. Output: frames/splits.json. With 22 unique recordings the test
set is ~3 sessions, which is too small for confident estimates; the report says so.
"""

from __future__ import annotations

import argparse
import collections
import json
import random

import numpy as np

from ml.dataset.deduplicate import cross_split_drops, groups, near_pairs
from ml.dataset.fetch_sources import ROOT
from ml.dataset.normalize_labels import TRAINABLE_ELEMENTS

SEED = 20261128
KL = ROOT / "klarna_product_page_dataset_WTL_50k" / "processed"
QC = ROOT / "quick_commerce_screen_recordings"


def clip_box(b: list[float], w: int, h: int) -> list[float] | None:
    x0, y0 = max(0.0, b[0]), max(0.0, b[1])
    x1, y1 = min(float(w), b[0] + b[2]), min(float(h), b[1] + b[3])
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)]  # xyxy


def klarna_split_of(rec: dict, val_merchants: set[str]) -> str:
    if rec["split"] == "test":
        return "test"
    return "val" if f"{rec['market']}/{rec['merchant']}" in val_merchants else "train"


def klarna(val_frac: float = 0.15) -> dict:
    recs = [json.loads(line) for line in (KL / "annotations.jsonl").open()]
    train_merchants = sorted({f"{r['market']}/{r['merchant']}" for r in recs if r["split"] == "train"})
    rng = random.Random(SEED)
    val_merchants = set(rng.sample(train_merchants, round(len(train_merchants) * val_frac)))

    samples, skipped = [], collections.Counter()
    for r in recs:
        if not r["screenshot"]:
            skipped["no_screenshot"] += 1
            continue
        w, h = r["image_size"]
        boxes = []
        for b in r["boxes"]:
            if b["label"] not in TRAINABLE_ELEMENTS:
                continue
            xyxy = clip_box(b["bbox"], w, h) if b["visible"] else None
            if xyxy:
                boxes.append({"label": b["label"], "xyxy": xyxy, "text": b["text"]})
        if not boxes:
            skipped["no_visible_box"] += 1
            continue
        samples.append({"page_id": r["page_id"], "split": klarna_split_of(r, val_merchants), "market": r["market"],
                        "merchant": r["merchant"], "image": r["screenshot"], "size": [w, h], "boxes": boxes,
                        "annotation_source": "dataset_label", "verified": True})

    dup = json.loads((KL / "duplicates.json").read_text())
    hashes = np.array([int(dup["hashes"][s["page_id"]], 16) for s in samples], dtype=np.uint64)
    drop = set(cross_split_drops(samples, groups(len(samples), near_pairs(hashes, dup["bits"]))))
    kept = [s for i, s in enumerate(samples) if i not in drop]

    report = {"seed": SEED, "val_fraction_of_train_merchants": val_frac, "skipped": dict(skipped),
              "dropped_cross_split_near_duplicates": len(drop), "splits": {}}
    for split in ("train", "val", "test"):
        rows = [s for s in kept if s["split"] == split]
        with (KL / f"{split}.jsonl").open("w") as f:
            for s in rows:
                f.write(json.dumps(s, ensure_ascii=False) + "\n")
        report["splits"][split] = {
            "pages": len(rows), "merchants": len({(s["market"], s["merchant"]) for s in rows}),
            "class_counts": dict(collections.Counter(b["label"] for s in rows for b in s["boxes"])),
            "markets": dict(collections.Counter(s["market"] for s in rows))}
    m = {k: {(s["market"], s["merchant"]) for s in kept if s["split"] == k} for k in ("train", "val", "test")}
    report["merchant_overlap"] = {"train_val": len(m["train"] & m["val"]), "train_test": len(m["train"] & m["test"]),
                                  "val_test": len(m["val"] & m["test"])}
    (KL / "splits_report.json").write_text(json.dumps(report, indent=2))
    return report


def quick_commerce(fracs=(0.7, 0.15, 0.15), link_min_pairs: int = 3) -> dict:
    index = [json.loads(line) for line in (QC / "frames" / "index.jsonl").open()]
    videos = sorted({r["video_id"] for r in index}, key=lambda v: int(v.split("_")[1]))
    dup = json.loads((QC / "processed" / "duplicates.json").read_text())
    pos = {v: i for i, v in enumerate(videos)}
    links = [(pos[p["videos"][0]], pos[p["videos"][1]], 0) for p in dup["recording_pairs"] if p["pairs"] >= link_min_pairs]
    grp = groups(len(videos), links)
    grouped = {i for g in grp for i in g}
    units = [[videos[i] for i in g] for g in grp] + [[v] for i, v in enumerate(videos) if i not in grouped]
    rng = random.Random(SEED)
    rng.shuffle(units)
    n = len(videos)
    target = {"test": round(n * fracs[2]), "val": round(n * fracs[1])}
    split, counts = {}, collections.Counter()
    for u in sorted(units, key=len, reverse=True):  # place linked groups first
        s = next((k for k in ("test", "val") if counts[k] + len(u) <= target[k]), "train")
        for v in u:
            split[v] = s
        counts[s] += len(u)
    frames = collections.Counter(split[r["video_id"]] for r in index)
    out = {"seed": SEED, "unit": "recording session", "linked_groups": [[videos[i] for i in g] for g in grp],
           "splits": {k: sorted([v for v in split if split[v] == k], key=lambda v: int(v.split("_")[1])) for k in ("train", "val", "test")},
           "frames": dict(frames), "excluded_duplicates": json.loads((QC / "frames" / "config.json").read_text())["duplicates"],
           "limitation": f"Only {n} unique recordings: the test set has {counts['test']} sessions. Metrics on it will have "
                         "wide confidence intervals; report them with intervals and treat them as indicative."}
    (QC / "frames" / "splits.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", choices=["klarna", "quick_commerce"])
    res = klarna() if ap.parse_args().dataset == "klarna" else quick_commerce()
    print(json.dumps(res, indent=1)[:2500])
