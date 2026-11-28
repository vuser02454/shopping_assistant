"""Pixel evidence for add-to-cart: an "ADD" button turning into a "− 1 +" stepper in place.

OCR cannot read white text on the apps' coloured buttons reliably, but the button's shape can be measured:
* a button = a saturated (blue / pink / green) rectangle, 14-60 px tall, wider than 1.4x its height;
* its white text pixels: "ADD" is one centred word (most white in the middle), a stepper has a "−" at the left end and
  a "+" at the right end (white at both ends, little in the middle). Measured on sample_9/12/13:
  ADD left <= 0.10, middle >= 0.64, right <= 0.11; stepper left >= 0.27, middle <= 0.24, right >= 0.41.
A transition ADD -> stepper at the same place (box IoU >= 0.5) between frames <= 1 s apart is an add, exact to that
frame; stepper -> ADD is a removal to zero. Used only to draft AI suggestions (and to pin the time of a counter change).
"""

from __future__ import annotations

import numpy as np
from PIL import Image
from scipy import ndimage

from ml.evaluation.metrics import iou


def buttons(im: Image.Image) -> list[dict]:
    a = np.asarray(im.convert("RGB")).astype(int)
    mx, mn = a.max(-1), a.min(-1)
    mask = ((mx - mn) / np.maximum(mx, 1) > 0.45) & (mx > 110)
    lab, _ = ndimage.label(mask)
    out = []
    for sl in ndimage.find_objects(lab):
        ys, xs = sl
        h, w = ys.stop - ys.start, xs.stop - xs.start
        if not (14 <= h <= 60 and 30 <= w <= 360 and w >= 1.4 * h and mask[sl].mean() > 0.6):
            continue
        white = a[sl].min(-1) > 175
        tot = int(white.sum())
        if tot < 30:
            continue
        left = white[:, : w // 4].sum() / tot
        right = white[:, 3 * w // 4:].sum() / tot
        mid = white[:, 3 * w // 8: 5 * w // 8].sum() / tot
        state = ("ADD" if mid >= 0.5 and left <= 0.15 and right <= 0.15 else
                 "STEPPER" if left >= 0.2 and right >= 0.2 and mid <= 0.3 else None)
        if state:
            out.append({"state": state, "box": [xs.start, ys.start, xs.stop, ys.stop],
                        "profile": [round(float(left), 2), round(float(mid), 2), round(float(right), 2)]})
    return out


def transitions(frame_paths: list[tuple[int, float, str]], max_gap_s: float = 1.0) -> list[dict]:
    """frame_paths: [(frame_id, timestamp, path)] in order. Returns [{frame_id, timestamp, kind: add|remove, box}]."""
    prev = None
    out = []
    for fid, ts, path in frame_paths:
        cur = buttons(Image.open(path))
        if prev and ts - prev[1] <= max_gap_s:
            for b in cur:
                for p in prev[2]:
                    if iou(p["box"], b["box"]) >= 0.5 and p["state"] != b["state"]:
                        kind = "add" if (p["state"], b["state"]) == ("ADD", "STEPPER") else "remove"
                        out.append({"frame_id": fid, "timestamp": ts, "kind": kind, "box": b["box"],
                                    "before": p["profile"], "after": b["profile"]})
        prev = (fid, ts, cur)
    # one event per button change (a transition can be seen on consecutive frame pairs while it animates)
    dedup = []
    for e in out:
        if not any(d["kind"] == e["kind"] and e["timestamp"] - d["timestamp"] <= 1.5 and iou(d["box"], e["box"]) >= 0.3 for d in dedup):
            dedup.append(e)
    return dedup
