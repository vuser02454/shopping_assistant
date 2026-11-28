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
