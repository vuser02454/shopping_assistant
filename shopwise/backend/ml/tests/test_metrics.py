import math

from ml.evaluation import metrics as m


def test_iou():
    assert m.iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert m.iou([0, 0, 10, 10], [10, 10, 20, 20]) == 0.0
    assert math.isclose(m.iou([0, 0, 10, 10], [5, 0, 15, 10]), 50 / 150)


def test_ap_perfect_and_with_false_positive():
    gts = {"a": [[0, 0, 10, 10]], "b": [[0, 0, 10, 10]]}
    assert m.average_precision([("a", 0.9, [0, 0, 10, 10]), ("b", 0.8, [0, 0, 10, 10])], gts) == 1.0
    # highest-scoring detection is wrong: precision 1/2 at recall 0.5, 2/3 at recall 1; interpolated -> 2/3 everywhere
    ap = m.average_precision([("a", 0.99, [50, 50, 60, 60]), ("a", 0.9, [0, 0, 10, 10]), ("b", 0.8, [0, 0, 10, 10])], gts)
    assert math.isclose(ap, 2 / 3)
    # duplicate detection of the same object counts once
    assert m.average_precision([("a", 0.9, [0, 0, 10, 10]), ("a", 0.8, [0, 0, 10, 10])], {"a": [[0, 0, 10, 10]]}) == 1.0


def test_classification_report():
    r = m.classification_report(["A", "A", "B", "U"], ["A", "B", "B", "U"], ["A", "B", "U"])
    assert r["accuracy"] == 0.75 and r["per_class"]["A"]["recall"] == 0.5 and r["per_class"]["B"]["false_positives"] == 1
    assert r["confusion_matrix"]["matrix"] == [[1, 1, 0], [0, 1, 0], [0, 0, 1]]


def test_wilson_and_mcnemar_and_z():
    lo, hi = m.wilson_interval(8, 10)
    assert 0.44 < lo < 0.5 and 0.94 < hi < 0.97
    assert m.wilson_interval(0, 0) == (0.0, 1.0)
    assert m.mcnemar(0, 0) == 1.0 and m.mcnemar(10, 0) < 0.01 and m.mcnemar(5, 5) == 1.0
    z = m.two_proportion_z(10, 100, 30, 100)
    assert z["p_value"] < 0.001 and z["ci"][1] < 0


def test_price_parsing_and_name_match():
    from ml.evaluation.evaluate import name_match, parse_price
    assert parse_price("$1,299.00") == 1299.0 and parse_price("£12.50") == 12.5
    assert parse_price("3,79 € *") == 3.79 and parse_price("1.299,00 €") == 1299.0 and parse_price("325 kr") == 325.0
    assert parse_price("no price") is None
    assert name_match("Efest LUC Blu4 Bluetooth Intelligent 4-Bay Charger", "Efest LUC Blu4 Bluetooth Intelligent 4-Bay Charger")
    assert not name_match("Add to cart", "Efest LUC Blu4 Charger") and not name_match(None, "x")


def test_evaluate_detector_precision_recall_and_examples():
    from ml.evaluation.detection import evaluate_detector
    samples = [{"page_id": "p1", "boxes": [{"label": "A", "xyxy": [0, 0, 10, 10]}]},
               {"page_id": "p2", "boxes": [{"label": "A", "xyxy": [0, 0, 10, 10]}]}]
    preds = {"p1": [{"label": "A", "score": 0.9, "xyxy": [0, 0, 10, 10]}, {"label": "A", "score": 0.8, "xyxy": [50, 50, 60, 60]}],
             "p2": [{"label": "A", "score": 0.3, "xyxy": [0, 0, 10, 10]}]}
    r = evaluate_detector(lambda s: preds[s["page_id"]], samples, ["A"])
    a = r["per_class"]["A"]
    assert (a["tp"], a["fp"], a["fn"]) == (1, 1, 1) and a["precision"] == 0.5 and a["recall"] == 0.5
    assert r["false_positive_examples"]["A"][0]["page_id"] == "p1" and r["false_negative_examples"]["A"][0]["page_id"] == "p2"
