"""Element-detector evaluation on a labelled split: AP@0.5 per class, top-1 hit rate, false positives, latency."""

from __future__ import annotations

import statistics
import time

import numpy as np

from ml.evaluation.metrics import average_precision, iou


def evaluate_detector(predict, samples: list[dict], classes: list[str], score_floor: float = 0.05,
                      accept: float = 0.5) -> dict:
    """predict(sample) -> list of {"label", "score", "xyxy"}. samples carry "page_id" and "boxes".

    * ap50: VOC AP at IoU 0.5 over all detections above score_floor;
    * top1_hit_rate: the best-scoring box of the class (the one ShopWise would use) overlaps the truth (IoU >= 0.5),
      over pages where the class is labelled;
    * false_positive_rate: pages where the class is NOT labelled but a box scores >= accept (what would mislead OCR);
    * latency per page (ms).
    """
    dets = {c: [] for c in classes}
    pr = {c: {"tp": 0, "fp": 0, "fn": 0} for c in classes}   # at score >= accept, IoU >= 0.5, greedy one-to-one
    fp_examples = {c: [] for c in classes}
    fn_examples = {c: [] for c in classes}
    gts = {c: {} for c in classes}
    top1 = {c: [0, 0] for c in classes}
    fp_pages = {c: [0, 0] for c in classes}
    lat = []
    for s in samples:
        t0 = time.perf_counter()
        preds = predict(s)
        lat.append((time.perf_counter() - t0) * 1000)
        for c in classes:
            g = [b["xyxy"] for b in s["boxes"] if b["label"] == c]
            gts[c][s["page_id"]] = g
            pc = sorted([p for p in preds if p["label"] == c and p["score"] >= score_floor], key=lambda p: -p["score"])
            used = set()
            for p in (x for x in pc if x["score"] >= accept):
                j = max(((iou(p["xyxy"], gg), k) for k, gg in enumerate(g) if k not in used), default=(0.0, -1))
                if j[0] >= 0.5:
                    used.add(j[1])
                    pr[c]["tp"] += 1
                else:
                    pr[c]["fp"] += 1
                    if len(fp_examples[c]) < 15:
                        fp_examples[c].append({"page_id": s["page_id"], "score": round(p["score"], 3), "best_iou": round(j[0], 2)})
            for k in range(len(g)):
                if k not in used:
                    pr[c]["fn"] += 1
                    if len(fn_examples[c]) < 15:
                        best = max((p["score"] for p in pc), default=0.0)
                        fn_examples[c].append({"page_id": s["page_id"], "best_score_of_class": round(best, 3)})
            dets[c] += [(s["page_id"], p["score"], p["xyxy"]) for p in pc]
            if g:
                top1[c][1] += 1
                top1[c][0] += bool(pc) and pc[0]["score"] >= accept and max(iou(pc[0]["xyxy"], x) for x in g) >= 0.5
            else:
                fp_pages[c][1] += 1
                fp_pages[c][0] += bool(pc) and pc[0]["score"] >= accept
    per = {}
    for c in classes:
        per[c] = {"ap50": round(average_precision(dets[c], gts[c]), 4),
                  "top1_hit_rate": round(top1[c][0] / top1[c][1], 4) if top1[c][1] else None, "labelled_pages": top1[c][1],
                  "false_positive_rate": round(fp_pages[c][0] / fp_pages[c][1], 4) if fp_pages[c][1] else None,
                  "unlabelled_pages": fp_pages[c][1],
                  "precision": round(pr[c]["tp"] / (pr[c]["tp"] + pr[c]["fp"]), 4) if pr[c]["tp"] + pr[c]["fp"] else None,
                  "recall": round(pr[c]["tp"] / (pr[c]["tp"] + pr[c]["fn"]), 4) if pr[c]["tp"] + pr[c]["fn"] else None,
                  **pr[c]}
    return {"pages": len(samples), "map50": round(float(np.nanmean([per[c]["ap50"] for c in classes])), 4),
            "mean_top1_hit_rate": round(float(np.mean([per[c]["top1_hit_rate"] for c in classes if per[c]["top1_hit_rate"] is not None])), 4),
            "per_class": per, "thresholds": {"score": accept, "iou": 0.5},
            "false_positive_examples": fp_examples, "false_negative_examples": fn_examples,
            "latency_ms": {"mean": round(statistics.fmean(lat), 1), "median": round(statistics.median(lat), 1),
                           "p95": round(float(np.percentile(lat, 95)), 1)} if lat else None}
