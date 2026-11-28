"""Consolidated status of the screen-activity dataset, labels and models.

    .venv-ml/bin/python -m ml.annotation.consolidated_report     # -> datasets/reports/consolidated_report.{json,md}

Joins the AI drafts (annotations_ai/), the human labels (annotations/), the annotation-quality gate and the model
evaluation reports. Only human labels count as verified; drafts are counted as suggestions.

Review outcome of a suggestion (from the labelling tool):
  approved   used, and the saved label kept its activity, frame (±2 frames) and product name
  corrected  used, but the person changed the activity, moved it by more than 2 frames or changed the product
  rejected   dismissed by the person
  pending    not reviewed yet
Missing = a human label in a fully reviewed recording with no suggestion of the same activity within ±10 s (the drafts
missed it). False suggestion = a suggestion in a fully reviewed recording with no human label of the same activity
within ±10 s.
"""

from __future__ import annotations

import collections
import json
from datetime import datetime, timezone

from ml.annotation.quality import effective_activity, report as quality_report
from ml.annotation.store import LabelStore
from ml.dataset.fetch_sources import ROOT
from ml.dataset.normalize_labels import ACTIVITIES

REPORTS = ROOT / "reports"
MATCH_S = 10.0


def review_outcome(draft: dict, labels_by_id: dict) -> str:
    r = draft.get("review") or {}
    if not r:
        return "pending"
    if r.get("status") == "rejected":
        return "rejected"
    lab = labels_by_id.get(r.get("label_id"))
    if lab is None:
        return "corrected"  # accepted, but the label was later changed or deleted
    same = (effective_activity(lab) == draft["activity"] and abs(lab["frame_id"] - draft["frame_number"]) <= 2
            and (lab.get("product_name") or "").strip().lower()[:20] == (draft["product"].get("name") or draft.get("search_query") or "").strip().lower()[:20]
            or (effective_activity(lab) == draft["activity"] and abs(lab["frame_id"] - draft["frame_number"]) <= 2
                and not draft["product"].get("name") and not draft.get("search_query")))
    return "approved" if same else "corrected"


def build(store: LabelStore | None = None) -> dict:
    store = store or LabelStore()
    vids = sorted(store.index(), key=lambda v: int(v.split("_")[1]))
    splits = store.splits()
    q = quality_report(store)
    per_rec, by_activity, by_conf, outcomes = [], collections.Counter(), collections.Counter(), collections.Counter()
    missing, false_sugg, dedup = [], [], collections.Counter()
    repeats, guarded, timing = 0, 0, collections.Counter()
    names = collections.Counter()
    ocr_done = drafted = 0
    for v in vids:
        has_ocr = (store.qc / "ocr" / f"{v}.jsonl").exists()
        path = store.qc / "annotations_ai" / f"{v}.json"
        doc = json.loads(path.read_text()) if path.exists() else None
        ocr_done += has_ocr
        drafted += doc is not None
        drafts = doc["annotations"] if doc else []
        labels = store.load(v)
        by_id = {e["id"]: e for e in labels["events"]}
        for d in drafts:
            by_activity[d["activity"]] += 1
            by_conf[d["confidence"]] += 1
            outcomes[review_outcome(d, by_id)] += 1
            repeats += bool(d.get("possible_repeat_of"))
            if d.get("timing"):
                timing[d["timing"].split(" ")[0]] += 1
            if d["activity"] == "PRODUCT_VIEWED":
                names["views"] += 1
                names["detector_found_name"] += bool(d.get("detector_name"))
                if d.get("detector_agrees_with_rules") is not None:
                    names["both_named"] += 1
                    names["agree"] += bool(d["detector_agrees_with_rules"])
                names["filled_by_detector"] += (d.get("name_source") or "").startswith("element detector") and d.get("detector_agrees_with_rules") is None
                names["named"] += bool(d["product"].get("name"))
            elif d.get("name_source"):
                names["adds_named_by_detector"] += 1
        if doc:
            for k, n in doc.get("dedup", {}).items():
                dedup[k] += n
            guarded += doc.get("frames_skipped_by_privacy_guard", 0)
        if labels["reviewed"] and doc:
            for e in labels["events"]:
                act = effective_activity(e)
                if not any(d["activity"] == act and abs(d["timestamp_seconds"] - e["timestamp"]) <= MATCH_S for d in drafts):
                    missing.append(f"{v} {act} at {e['timestamp']:.1f}s")
            for d in drafts:
                if not any(effective_activity(e) == d["activity"] and abs(d["timestamp_seconds"] - e["timestamp"]) <= MATCH_S
                           for e in labels["events"]):
                    false_sugg.append(f"{v} {d['draft_id']} {d['activity']} at {d['timestamp_seconds']:.1f}s")
        per_rec.append({"video_id": v, "split": splits.get(v), "ocr": has_ocr, "drafts": len(drafts),
                        "reviewed_drafts": sum(1 for d in drafts if d.get("review")), "labels": len(labels["events"]),
                        "fully_reviewed": labels["reviewed"]})

    def read(name):
        p = REPORTS / name
        return json.loads(p.read_text()) if p.exists() else None

    cls = read("classification_report.json") or {}
    det_key = next((k for k in cls if k.startswith("element-detection/")), None)
    detector = cls.get(det_key) if det_key else None
    comparison = (read("model_comparison.json") or {}).get("product_extraction_klarna_en")
    events = (read("model_comparison.json") or {}).get("synerise_next_event")

    blockers = list(q.get("not_ready_because", []))
    if not any(r["labels"] for r in per_rec):
        blockers.insert(0, "no human labels yet: review the AI suggestions in Admin → Label recordings (test recordings first)")
    if drafted < len(vids):
        blockers.append(f"AI suggestions exist for {drafted}/{len(vids)} recordings (OCR done for {ocr_done})")
    if not by_activity.get("PURCHASE_CONFIRMED"):
        blockers.append("no recording in this dataset shows an order confirmation (checked: OCR text of all frames and the final "
                        "screens of all 22 recordings), so PURCHASE_CONFIRMED cannot reach the gate from this dataset alone; "
                        "it needs consented recordings that include completed orders")
    if detector is None:
        blockers.append("element detector not evaluated on the held-out test split yet")

    return {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "recordings": {"total": len(vids), "ocr_done": ocr_done, "drafted": drafted,
                       "fully_reviewed": sum(r["fully_reviewed"] for r in per_rec)},
        "ai_suggestions": {"total": sum(by_activity.values()), "by_activity": {a: by_activity.get(a, 0) for a in ACTIVITIES},
                           "by_confidence": dict(by_conf), "add_timing": dict(timing),
                           "review_outcomes": {k: outcomes.get(k, 0) for k in ("approved", "corrected", "rejected", "pending")}},
        "duplicates": {**dict(dedup), "repeat_views_flagged": repeats},
        "frames_skipped_by_privacy_guard": guarded,
        "missing_events_in_reviewed_recordings": missing, "false_suggestions_in_reviewed_recordings": false_sugg,
        "verified": {"labelled_events": q.get("total_labelled_events", 0), "examples_per_split": q.get("examples_per_split"),
                     "examples_per_activity": q.get("examples_per_activity"),
                     "labels_started_from_ai_drafts": q.get("labels_started_from_ai_drafts", 0)},
        "label_issues": {"missing_fields": q.get("missing_annotations"), "conflicts": q.get("conflicting_annotations"),
                         "invalid": q.get("invalid_annotations")},
        "dataset_ready_for_activity_training": q.get("training_ready", False),
        "detector_evaluation": detector, "existing_vs_ml_extraction": comparison, "event_model": events,
        "detector_on_recordings": dict(names),
        "blockers_for_activity_training": blockers, "per_recording": per_rec,
        "flagsmith_experiment": "not created: the activity model is not trained, evaluated or integrated",
    }


def write(r: dict) -> None:
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "consolidated_report.json").write_text(json.dumps(r, indent=2, ensure_ascii=False))
    s, rec = r["ai_suggestions"], r["recordings"]
    md = [f"# Screen-activity dataset: consolidated report\n\nGenerated {r['generated']}. Verified = saved by a person. "
          "AI suggestions are not labels.\n",
          "## Recordings", "",
          f"- {rec['total']} recordings; OCR done {rec['ocr_done']}; AI suggestions drafted {rec['drafted']}; fully reviewed by a person {rec['fully_reviewed']}",
          "", "## AI suggestions", "", f"Total {s['total']} (by confidence: {s['by_confidence']}; add-to-cart timing: {s['add_timing']}).", "",
          "| Activity | Suggestions |", "|---|---|"]
    md += [f"| {a} | {n} |" for a, n in s["by_activity"].items()]
    o = s["review_outcomes"]
    md += ["", f"Review: approved {o['approved']} · corrected {o['corrected']} · rejected {o['rejected']} · pending {o['pending']}", "",
           "## Duplicates and missing events", "",
           f"- Product-view segments merged as one viewing: {r['duplicates'].get('product_view_segments_merged', 0)}; exact duplicates dropped: "
           f"{r['duplicates'].get('duplicates_dropped', 0)}; repeat views flagged (same product, other activity in between): {r['duplicates']['repeat_views_flagged']}",
           f"- Frames skipped by the privacy guard (card / OTP / banking text, including price rows that look like card numbers): {r['frames_skipped_by_privacy_guard']}",
           f"- Missing events (labels with no suggestion, reviewed recordings only): {len(r['missing_events_in_reviewed_recordings'])}",
           f"- False suggestions (no matching label, reviewed recordings only): {len(r['false_suggestions_in_reviewed_recordings'])}",
           "", "## Verified examples (human labels in fully reviewed recordings)", "",
           "| Activity | Train | Val | Test |", "|---|---|---|---|"]
    eps = r["verified"]["examples_per_split"] or {}
    md += [f"| {a} | {eps.get('train', {}).get(a, 0)} | {eps.get('val', {}).get(a, 0)} | {eps.get('test', {}).get(a, 0)} |" for a in ACTIVITIES]
    md += ["", f"Dataset ready for activity-model training: **{'yes' if r['dataset_ready_for_activity_training'] else 'no'}**", ""]
    md += ["## Detector evaluation (held-out Klarna test merchants)", ""]
    d = r["detector_evaluation"]
    if d:
        md += [f"- mAP@0.5 {d['map50']}, mean top-1 hit rate {d['mean_top1_hit_rate']} on {d['pages']} pages; latency median {d['latency_ms']['median']} ms "
               f"(p95 {d['latency_ms']['p95']} ms, {d['device']}); {d['parameters']:,} parameters", "",
               "| Class | AP@0.5 | Precision@0.5 | Recall@0.5 | Top-1 hit | False-positive rate |", "|---|---|---|---|---|---|"]
        for c, v in d["per_class"].items():
            md.append(f"| {c} | {v['ap50']} | {v.get('precision', '—')} | {v.get('recall', '—')} | {v['top1_hit_rate']} | {v['false_positive_rate']} |")
    else:
        md.append("Not evaluated yet.")
    md += ["", "## Existing detector vs ML (product extraction, same pages, same OCR)", ""]
    c = r["existing_vs_ml_extraction"]
    if c:
        md.append(f"{c['pages']} seeded US/GB Klarna test pages (merchants unseen in training); truth = analysts' labelled name/price text.")
        for k in ("product_name", "price"):
            x = c[k]
            md.append(f"- all pages, {k}: existing {x['existing']['rate']} {x['existing']['ci95']} vs ML {x['ml']['rate']} {x['ml']['ci95']} "
                      f"(n={x['n']}, McNemar p={x['mcnemar_p']})")
        fs = c.get("fired_subset")
        if fs:
            for k in ("name", "price"):
                x = fs[k]
                md.append(f"- pages where the existing detector produced a record, {k}: existing {x['existing']['rate']} {x['existing']['ci95']} "
                          f"vs ML {x['ml']['rate']} {x['ml']['ci95']} (n={fs['n']}, McNemar p={x['mcnemar_p']})")
    dn = r.get("detector_on_recordings") or {}
    if dn:
        md += ["", "## Element detector applied to the recordings (transfer, not accuracy)", "",
               f"- {dn.get('views', 0)} drafted product views; detector found a name box with readable text in {dn.get('detector_found_name', 0)}",
               f"- where rules and detector both named the product: {dn.get('agree', 0)}/{dn.get('both_named', 0)} agree",
               f"- names filled by the detector where the rules had none: {dn.get('filled_by_detector', 0)}; adds named from them: {dn.get('adds_named_by_detector', 0)}",
               "- agreement is consistency between two AI methods, not accuracy; only human labels measure accuracy"]
    else:
        md.append("Not run yet.")
    md += ["", "## Blockers for activity-model training", ""] + [f"- {b}" for b in r["blockers_for_activity_training"]]
    md += ["", f"Flagsmith experiment: {r['flagsmith_experiment']}.", ""]
    (REPORTS / "consolidated_report.md").write_text("\n".join(md))


if __name__ == "__main__":
    rep = build()
    write(rep)
    print(json.dumps({k: rep[k] for k in ("recordings", "ai_suggestions", "dataset_ready_for_activity_training", "blockers_for_activity_training")}, indent=1, ensure_ascii=False))
