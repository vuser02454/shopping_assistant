"""Annotation quality report and the readiness gate for activity-model training.

    .venv-ml/bin/python -m ml.annotation.quality          # -> datasets/reports/annotation_quality.{json,md}

Reads only human labels (annotations/<video>.json, written via Admin → Label recordings). Rules:
* an event the annotator marked "Unsure" (verification_status = needs_review) counts as UNKNOWN for training and
  testing; its original label is kept in the file;
* only recordings marked fully reviewed are usable (in an unreviewed recording, unlabelled time is not "no action");
* the gate refuses training until every split has enough examples of the key classes (see MIN_*).
"""

from __future__ import annotations

import collections
import json
from datetime import datetime, timezone

from ml.annotation.store import LabelStore
from ml.dataset.fetch_sources import ROOT
from ml.dataset.normalize_labels import ACTIVITIES

REPORTS = ROOT / "reports"
KEY_CLASSES = ["PRODUCT_VIEWED", "ADDED_TO_CART", "CHECKOUT_STARTED", "PURCHASE_CONFIRMED"]
MIN_TRAIN_PER_KEY_CLASS = 20
MIN_EVAL_PER_KEY_CLASS = 5   # per split, for val and test
CART_LIKE = {"ADDED_TO_CART", "REMOVED_FROM_CART", "WISHLISTED", "PURCHASE_CONFIRMED"}
CONFLICT_WINDOW_S = 1.0


def effective_activity(e: dict) -> str:
    return "UNKNOWN" if e.get("verification_status") == "needs_review" else e["activity"]


def recording_checks(doc: dict, n_frames: int, fps: float) -> dict:
    """Missing fields and conflicts within one recording's labels."""
    ev = sorted(doc["events"], key=lambda e: e["frame_id"])
    missing, conflicts, invalid = [], [], []
    for e in ev:
        act = effective_activity(e)
        if not 1 <= e["frame_id"] <= n_frames:
            invalid.append(f"{e['id']}: frame {e['frame_id']} outside 1..{n_frames}")
        if abs(e["timestamp"] - (e["frame_id"] - 1) / fps) > 1e-6:
            invalid.append(f"{e['id']}: timestamp {e['timestamp']} does not match frame {e['frame_id']}")
        if act in CART_LIKE and not e.get("product_name"):
            missing.append(f"{e['id']} {act} at {e['timestamp']:.1f}s: no product name")
        if act in ("ADDED_TO_CART", "PURCHASE_CONFIRMED", "PAYMENT") and e.get("price") is None:
            missing.append(f"{e['id']} {act} at {e['timestamp']:.1f}s: no price")
        if e.get("price") is not None and not e.get("product_name") and act not in ("PAYMENT", "SUBSCRIPTION"):
            missing.append(f"{e['id']} {act}: price without a product name")
    for a, b in zip(ev, ev[1:]):
        if abs(b["timestamp"] - a["timestamp"]) <= CONFLICT_WINDOW_S:
            same = effective_activity(a) == effective_activity(b) and (a.get("product_name") or "") == (b.get("product_name") or "")
            kind = "duplicate" if same else "conflict"
            conflicts.append(f"{kind}: {effective_activity(a)} at {a['timestamp']:.1f}s vs {effective_activity(b)} at {b['timestamp']:.1f}s")
    acts = [effective_activity(e) for e in ev]
    if "PURCHASE_CONFIRMED" in acts:
        first_buy = acts.index("PURCHASE_CONFIRMED")
        if not ({"ADDED_TO_CART", "CHECKOUT_STARTED"} & set(acts[:first_buy])):
            conflicts.append("check: purchase confirmed with no add-to-cart or checkout labelled before it")
    return {"missing": missing, "conflicts": conflicts, "invalid": invalid}


def report(store: LabelStore | None = None) -> dict:
    store = store or LabelStore()
    if not store.available:
        return {"available": False, "message": "No frames extracted yet."}
    fps, splits, index = store.fps(), store.splits(), store.index()
    per_split = {s: collections.Counter() for s in ("train", "val", "test")}
    recordings, totals = [], collections.Counter()
    for v, rows in sorted(index.items(), key=lambda kv: int(kv[0].split("_")[1])):
        doc = store.load(v)
        split = splits.get(v, "unsplit")
        checks = recording_checks(doc, len(rows), fps)
        counts = collections.Counter(effective_activity(e) for e in doc["events"])
        if doc["reviewed"] and split in per_split:
            per_split[split].update(counts)
        totals.update(counts)
        recordings.append({"video_id": v, "split": split, "reviewed": doc["reviewed"], "events": len(doc["events"]),
                           "unsure_as_unknown": sum(e.get("verification_status") == "needs_review" for e in doc["events"]),
                           "from_ai_draft": sum(bool(e.get("from_ai_draft")) for e in doc["events"]),
                           "annotator": doc.get("annotator"), "counts": dict(counts), **checks})
    reviewed = [r for r in recordings if r["reviewed"]]
    usable_events = sum(sum(per_split[s].values()) for s in per_split)
    present = {a: totals.get(a, 0) for a in ACTIVITIES}
    nonzero = [n for n in present.values() if n]
    imbalance = round(max(nonzero) / min(nonzero), 2) if len(nonzero) > 1 else None

    gate = []
    for c in KEY_CLASSES:
        if per_split["train"][c] < MIN_TRAIN_PER_KEY_CLASS:
            gate.append(f"train has {per_split['train'][c]} {c} (need ≥{MIN_TRAIN_PER_KEY_CLASS})")
        for s in ("val", "test"):
            if per_split[s][c] < MIN_EVAL_PER_KEY_CLASS:
                gate.append(f"{s} has {per_split[s][c]} {c} (need ≥{MIN_EVAL_PER_KEY_CLASS})")
    unreviewed_test = [r["video_id"] for r in recordings if r["split"] == "test" and not r["reviewed"]]
    if unreviewed_test:
        gate.append(f"test recordings not fully reviewed: {', '.join(unreviewed_test)}")
    if any(r["invalid"] for r in reviewed):
        gate.append("invalid labels in reviewed recordings (see per-recording 'invalid')")
    return {
        "available": True, "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "recordings": len(recordings), "reviewed_recordings": len(reviewed),
        "reviewed_by_split": {s: sum(1 for r in reviewed if r["split"] == s) for s in ("train", "val", "test")},
        "total_labelled_events": sum(r["events"] for r in recordings), "usable_events_in_reviewed_recordings": usable_events,
        "examples_per_activity": present, "examples_per_split": {s: dict(c) for s, c in per_split.items()},
        "imbalance_ratio_max_over_min": imbalance,
        "classes_with_no_examples": [a for a, n in present.items() if n == 0],
        "missing_annotations": {r["video_id"]: r["missing"] for r in recordings if r["missing"]},
        "conflicting_annotations": {r["video_id"]: r["conflicts"] for r in recordings if r["conflicts"]},
        "invalid_annotations": {r["video_id"]: r["invalid"] for r in recordings if r["invalid"]},
        "unsure_events_counted_as_unknown": sum(r["unsure_as_unknown"] for r in recordings),
        "labels_started_from_ai_drafts": sum(r["from_ai_draft"] for r in recordings),
        "per_recording": recordings,
        "training_ready": not gate, "not_ready_because": gate,
        "thresholds": {"key_classes": KEY_CLASSES, "min_train": MIN_TRAIN_PER_KEY_CLASS, "min_val_test": MIN_EVAL_PER_KEY_CLASS},
    }


def write(rep: dict) -> None:
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "annotation_quality.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False))
    if not rep.get("available"):
        (REPORTS / "annotation_quality.md").write_text(f"# Annotation quality\n\n{rep['message']}\n")
        return
    md = [f"# Annotation quality\n\nGenerated {rep['generated']} from human labels (Admin → Label recordings).\n",
          f"- Recordings: {rep['recordings']}; fully reviewed: {rep['reviewed_recordings']} "
          f"(train {rep['reviewed_by_split']['train']}, val {rep['reviewed_by_split']['val']}, test {rep['reviewed_by_split']['test']})",
          f"- Labelled events: {rep['total_labelled_events']}; usable (in reviewed recordings): {rep['usable_events_in_reviewed_recordings']}",
          f"- Unsure events counted as UNKNOWN: {rep['unsure_events_counted_as_unknown']}",
          f"- Labels a person saved starting from an AI suggestion: {rep['labels_started_from_ai_drafts']} (still human labels; tracked to measure anchoring)",
          f"- Imbalance (largest / smallest non-empty class): {rep['imbalance_ratio_max_over_min']}",
          f"- Classes with no examples: {', '.join(rep['classes_with_no_examples']) or 'none'}", "",
          "| Activity | All | Train (reviewed) | Val (reviewed) | Test (reviewed) |", "|---|---|---|---|---|"]
    for a, n in rep["examples_per_activity"].items():
        md.append(f"| {a} | {n} | {rep['examples_per_split']['train'].get(a, 0)} | {rep['examples_per_split']['val'].get(a, 0)} | {rep['examples_per_split']['test'].get(a, 0)} |")
    md += ["", f"## Training gate: {'READY' if rep['training_ready'] else 'NOT READY'}", ""]
    md += [f"- {g}" for g in rep["not_ready_because"]] or ["All thresholds met."]
    for title, key in (("Missing annotations", "missing_annotations"), ("Conflicting annotations", "conflicting_annotations"),
                       ("Invalid annotations", "invalid_annotations")):
        md += ["", f"## {title}", ""]
        md += [f"- {v}: {item}" for v, items in rep[key].items() for item in items] or ["None."]
    (REPORTS / "annotation_quality.md").write_text("\n".join(md) + "\n")


if __name__ == "__main__":
    r = report()
    write(r)
    print(json.dumps({k: r.get(k) for k in ("reviewed_recordings", "total_labelled_events", "training_ready", "not_ready_because")}, indent=1, ensure_ascii=False))
