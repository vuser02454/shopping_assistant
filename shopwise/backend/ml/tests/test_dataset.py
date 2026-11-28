"""Dataset pipeline tests: pure functions on synthetic inputs (no dataset download needed)."""

import numpy as np
from PIL import Image

from ml.annotation.schema import validate
from ml.dataset import deduplicate as dd
from ml.dataset.extract_frames import annotate, frame_diff
from ml.dataset.normalize_labels import ACTIVITIES, ELEMENTS, TRAINABLE_ELEMENTS, activity, element
from ml.dataset.parse_annotations import visible_fraction
from ml.dataset.prepare_training_data import clip_box, klarna_split_of


# ---------------------------------------------------------------- labels
def test_label_mapping_keeps_unknowns_unmapped():
    assert element("klarna_wtl", "Add to cart") == "ADD_TO_CART_BUTTON"
    assert element("klarna_wtl", "Wishlist") is None                     # not in Klarna: never guessed
    assert activity("synerise", "product_buy") == "PURCHASE_CONFIRMED"
    assert activity("shopwise", "bought") == "PURCHASE_CONFIRMED" and activity("shopwise", "nope") is None
    assert set(TRAINABLE_ELEMENTS) <= set(ELEMENTS) and len(TRAINABLE_ELEMENTS) == 5
    assert ACTIVITIES[-1] == "UNKNOWN"


# ---------------------------------------------------------------- boxes
def test_visible_fraction_and_clip():
    assert visible_fraction([0, 0, 10, 10], (375, 2000)) == 1.0
    assert visible_fraction([0, 1995, 10, 10], (375, 2000)) == 0.5       # half below the screenshot crop
    assert visible_fraction([0, 2100, 10, 10], (375, 2000)) == 0.0
    assert visible_fraction([0, 0, 0, 10], (375, 2000)) == 0.0           # empty box
    assert clip_box([-5, 1990, 20, 30], 375, 2000) == [0.0, 1990.0, 15.0, 2000.0]
    assert clip_box([0, 2001, 10, 10], 375, 2000) is None


# ---------------------------------------------------------------- duplicates & splits
def test_hamming_and_groups():
    h = np.array([0b0, 0b1, 0b111111, 0xFFFF_FFFF_FFFF_FFFF], dtype=np.uint64)
    d = dd.hamming_matrix(h, h)
    assert d[0, 1] == 1 and d[0, 2] == 6 and d[0, 3] == 64
    pairs = dd.near_pairs(h, bits=4)
    assert pairs == [(0, 1, 1)]
    assert dd.groups(4, pairs) == [[0, 1]]


def test_cross_split_drops_removes_later_split_only():
    items = [{"split": "train"}, {"split": "test"}, {"split": "val"}, {"split": "test"}, {"split": "test"}]
    # group 1 spans train/test/val -> drop val and test; group 2 is test-only -> keep both
    assert dd.cross_split_drops(items, [[0, 1, 2], [3, 4]]) == [1, 2]


def test_klarna_split_keeps_merchants_together():
    val = {"US/shop.com"}
    assert klarna_split_of({"split": "train", "market": "US", "merchant": "shop.com"}, val) == "val"
    assert klarna_split_of({"split": "train", "market": "GB", "merchant": "shop.com"}, val) == "train"
    assert klarna_split_of({"split": "test", "market": "US", "merchant": "shop.com"}, val) == "test"


# ---------------------------------------------------------------- frames
def test_frame_annotation_marks_transitions_and_redundant(tmp_path, monkeypatch):
    import ml.dataset.extract_frames as ef
    monkeypatch.setattr(ef, "QC", tmp_path)
    rng = np.random.default_rng(0)
    a = rng.integers(0, 255, (256, 128, 3), dtype=np.uint8)
    b = 255 - a
    paths = []
    for i, arr in enumerate([a, a, b]):
        p = tmp_path / f"f_{i + 1:06d}.jpg"
        Image.fromarray(arr).save(p, quality=95)
        paths.append(p)
    rows = annotate(paths, fps=2.0, transition=30.0, dup_bits=4, video_id="sample_1")
    assert [r["timestamp"] for r in rows] == [0.0, 0.5, 1.0]
    assert rows[1]["redundant"] and not rows[1]["transition"]           # identical frame
    assert rows[2]["transition"] and not rows[2]["redundant"]            # inverted image = new screen
    assert frame_diff(np.zeros((2, 2), np.uint8), np.full((2, 2), 10, np.uint8)) == 10.0


# ---------------------------------------------------------------- annotation validation
def _event(**kw):
    e = {"id": "e1", "frame_id": 3, "timestamp": 1.0, "activity": "ADDED_TO_CART", "annotation_source": "human",
         "verification_status": "human_verified", "price": 27.0, "currency": "INR", "quantity": 1}
    e.update(kw)
    return e


def test_annotation_validation():
    doc = {"video_id": "sample_1", "reviewed": False, "events": [_event()]}
    assert validate(doc, n_frames=10, fps=2.0) == []
    bad = {"video_id": "sample_1", "reviewed": False, "events": [
        _event(activity="BOUGHT_MAYBE"), _event(id="e2", annotation_source="model"), _event(id="e3", frame_id=11),
        _event(id="e4", timestamp=9.0), _event(id="e5", price=-1), _event(id="e6", quantity=0), _event(id="e6")]}
    errs = " | ".join(validate(bad, n_frames=10, fps=2.0))
    for needle in ("unknown activity", "must be 'human'", "frame_id out of range", "timestamp does not match",
                   "non-negative", "positive integer", "duplicate id"):
        assert needle in errs, needle


# ---------------------------------------------------------------- annotation quality + training gate
def test_quality_unsure_is_unknown_conflicts_missing_and_gate(tmp_path):
    import json as _json

    from ml.annotation.quality import effective_activity, recording_checks, report
    from ml.annotation.store import LabelStore

    assert effective_activity({"activity": "ADDED_TO_CART", "verification_status": "needs_review"}) == "UNKNOWN"
    ev = lambda i, f, a, **kw: {"id": i, "frame_id": f, "timestamp": (f - 1) / 2, "activity": a,  # noqa: E731
                                "verification_status": "human_verified", **kw}
    doc = {"events": [ev("a", 3, "ADDED_TO_CART"), ev("b", 4, "REMOVED_FROM_CART", product_name="Milk"),
                      ev("c", 20, "PURCHASE_CONFIRMED", product_name="Milk", price=27.0)]}
    chk = recording_checks(doc, n_frames=30, fps=2.0)
    assert any("no product name" in m for m in chk["missing"]) and any("no price" in m for m in chk["missing"])
    assert any(c.startswith("conflict") for c in chk["conflicts"])                  # two different actions 0.5 s apart
    assert not any("no add-to-cart" in c for c in chk["conflicts"])                  # add-to-cart came first
    assert recording_checks({"events": [ev("x", 99, "WISHLISTED")]}, 30, 2.0)["invalid"]

    fr = tmp_path / "quick_commerce_screen_recordings" / "frames"
    fr.mkdir(parents=True)
    rows = [{"video_id": v, "frame_id": i, "timestamp": (i - 1) / 2, "transition": False, "redundant": False}
            for v in ("sample_1", "sample_2") for i in range(1, 11)]
    (fr / "index.jsonl").write_text("\n".join(_json.dumps(r) for r in rows))
    (fr / "config.json").write_text(_json.dumps({"fps": 2.0}))
    (fr / "splits.json").write_text(_json.dumps({"splits": {"train": ["sample_1"], "val": [], "test": ["sample_2"]}}))
    store = LabelStore(tmp_path)
    store.upsert_event("sample_1", {"frame_id": 2, "activity": "ADDED_TO_CART", "product_name": "Milk", "price": 27}, "t")
    store.upsert_event("sample_1", {"frame_id": 8, "activity": "PURCHASE_CONFIRMED", "verification_status": "needs_review"}, "t")
    r = report(store)
    assert r["total_labelled_events"] == 2 and r["reviewed_recordings"] == 0 and r["usable_events_in_reviewed_recordings"] == 0
    assert r["examples_per_activity"]["UNKNOWN"] == 1 and r["unsure_events_counted_as_unknown"] == 1
    assert r["training_ready"] is False and any("sample_2" in g for g in r["not_ready_because"])
    store.set_reviewed("sample_1", True, "t")
    assert report(store)["examples_per_split"]["train"] == {"ADDED_TO_CART": 1, "UNKNOWN": 1}


# ---------------------------------------------------------------- annotation exchange schema
def _exch(**over):
    a = {"sample_id": "s1", "frame_number": 3, "timestamp_seconds": 1.0, "activity": "ADDED_TO_CART",
         "product": {k: None for k in ("name", "brand", "price", "currency", "quantity", "merchant", "category", "url")},
         "ui_elements": [{"type": "CART_ICON", "bbox": {"x_min": 0.1, "y_min": 0.1, "x_max": 0.2, "y_max": 0.2}}],
         "evidence": "x", "confidence": "MEDIUM", "annotation_source": "AI_GENERATED", "requires_human_review": True}
    a.update(over)
    return {"dataset": {"name": "d", "source": "s", "description": "x", "licence": "l", "supported_tasks": []}, "annotations": [a]}


def test_exchange_validation_and_ground_truth_rules():
    from ml.annotation.exchange import klarna_currency, training_rows, validate
    assert validate(_exch()) == []
    assert any("requires_human_review" in e for e in validate(_exch(requires_human_review=False)))
    assert any("taxonomy" in e for e in validate(_exch(activity="BOUGHT")))
    assert any("normalised" in e for e in validate(_exch(ui_elements=[{"type": "CART_ICON", "bbox": {"x_min": 5, "y_min": 0, "x_max": 9, "y_max": 1}}])))
    assert any("ui element" in e for e in validate(_exch(ui_elements=[{"type": "BUY_BUTTON", "bbox": None}])))
    # AI drafts are never ground truth; accepted ones only as explicit weak labels
    assert list(training_rows(_exch())) == []
    assert list(training_rows(_exch(), allow_ai_weak=True)) == []
    accepted = _exch(review={"status": "accepted"})
    assert [r["weak_label"] for r in training_rows(accepted, allow_ai_weak=True)] == [True]
    assert [r["weak_label"] for r in training_rows(_exch(annotation_source="HUMAN", requires_human_review=False))] == [False]
    assert klarna_currency("24,95 €", "NL") == "EUR" and klarna_currency("325 kr", "SE") == "SEK" and klarna_currency("99", "US") is None


def test_ai_draft_counter_parsing_ignores_ocr_noise():
    from ml.annotation.ai_draft import counter_runs, parse_count
    assert [parse_count(t) for t in ("3litems A View Cart", "Slitems A", "2 Items ~", "4ditems", "Titem A", "12 items")] == [3, 5, 2, 4, 1, 12]
    assert parse_count("Explore all DesiDiya items") is None and parse_count("Free delivery") is None
    fr = [{"frame_id": i, "lines": [{"text": t, "bbox": [0, 800, 10, 810]}]} for i, t in enumerate(
        ["2 items", "2 items", "2 items", "21 items", "3 items", "3 items", "3 items"], 1)]
    assert [(r["value"], r["first_frame"]) for r in counter_runs(fr, 864)] == [(2, 1), (3, 5)]   # one-frame misread ignored
