"""Metrics shared by every model. Pure numpy, unit-tested (tests/ml)."""

from __future__ import annotations

import math

import numpy as np


# ---------------------------------------------------------------- detection
def iou(a: list[float], b: list[float]) -> float:
    """IoU of two xyxy boxes."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def average_precision(dets: list[tuple[str, float, list[float]]], gts: dict[str, list[list[float]]],
                      thr: float = 0.5) -> float:
    """VOC all-point AP for one class. dets: (image_id, score, xyxy); gts: image_id -> list of xyxy."""
    n_gt = sum(len(v) for v in gts.values())
    if n_gt == 0:
        return float("nan")
    used = {k: [False] * len(v) for k, v in gts.items()}
    tp, fp = [], []
    for img, _, box in sorted(dets, key=lambda d: -d[1]):
        best, j_best = 0.0, -1
        for j, g in enumerate(gts.get(img, [])):
            o = iou(box, g)
            if o > best:
                best, j_best = o, j
        if best >= thr and not used[img][j_best]:
            used[img][j_best] = True
            tp.append(1)
            fp.append(0)
        else:
            tp.append(0)
            fp.append(1)
    if not tp:
        return 0.0
    tp_c, fp_c = np.cumsum(tp), np.cumsum(fp)
    rec = tp_c / n_gt
    prec = tp_c / np.maximum(tp_c + fp_c, 1e-9)
    mrec = np.concatenate([[0.0], rec, [1.0]])
    mpre = np.concatenate([[0.0], prec, [0.0]])
    for i in range(len(mpre) - 2, -1, -1):
        mpre[i] = max(mpre[i], mpre[i + 1])
    idx = np.where(mrec[1:] != mrec[:-1])[0]
    return float(np.sum((mrec[idx + 1] - mrec[idx]) * mpre[idx + 1]))


# ---------------------------------------------------------------- classification
def confusion(y_true: list[str], y_pred: list[str], labels: list[str]) -> np.ndarray:
    pos = {lab: i for i, lab in enumerate(labels)}
    m = np.zeros((len(labels), len(labels)), dtype=int)
    for t, p in zip(y_true, y_pred):
        m[pos[t], pos[p]] += 1
    return m


def classification_report(y_true: list[str], y_pred: list[str], labels: list[str]) -> dict:
    m = confusion(y_true, y_pred, labels)
    per = {}
    for i, lab in enumerate(labels):
        tp, fp, fn = m[i, i], m[:, i].sum() - m[i, i], m[i, :].sum() - m[i, i]
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        per[lab] = {"precision": round(float(p), 4), "recall": round(float(r), 4),
                    "f1": round(float(2 * p * r / (p + r)) if p + r else 0.0, 4), "support": int(m[i, :].sum()),
                    "false_positives": int(fp), "false_negatives": int(fn)}
    present = [lab for lab in labels if per[lab]["support"]]
    n = int(m.sum())
    return {"accuracy": round(float(np.trace(m) / n), 4) if n else 0.0, "n": n,
            "macro_f1": round(float(np.mean([per[lab]["f1"] for lab in present])), 4) if present else 0.0,
            "per_class": per, "confusion_matrix": {"labels": labels, "matrix": m.tolist()}}


# ---------------------------------------------------------------- uncertainty
def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion k/n (good for small n and proportions near 0/1)."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def mcnemar(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value. b = A right & B wrong, c = A wrong & B right (paired, same items)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def two_proportion_z(k1: int, n1: int, k2: int, n2: int) -> dict:
    """Unpaired comparison of two rates (e.g. correction rate per variant): difference, 95% CI, p-value."""
    if not n1 or not n2:
        return {"diff": None, "ci": None, "p_value": None}
    p1, p2 = k1 / n1, k2 / n2
    se = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    pooled = (k1 + k2) / (n1 + n2)
    se0 = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    z = (p1 - p2) / se0 if se0 else 0.0
    p = math.erfc(abs(z) / math.sqrt(2))
    return {"diff": p1 - p2, "ci": (p1 - p2 - 1.96 * se, p1 - p2 + 1.96 * se), "p_value": p}


def bootstrap_ci(values: list[float], stat=np.median, n: int = 2000, seed: int = 0) -> tuple[float, float]:
    if not values:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    arr = np.asarray(values, dtype=float)
    s = [stat(rng.choice(arr, size=len(arr), replace=True)) for _ in range(n)]
    return (float(np.percentile(s, 2.5)), float(np.percentile(s, 97.5)))
