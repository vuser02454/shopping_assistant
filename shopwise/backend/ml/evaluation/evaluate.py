"""Held-out evaluation and reports.

    # Model B on the merchant-disjoint Klarna test split (never used in training or model selection)
    PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.evaluation.evaluate detector --version v1 [--limit N]

    # Product extraction: existing rules detector vs ML (detector boxes + same OCR + same price scorer), paired,
    # on a seeded sample of English-language (US/GB) test pages with Klarna's labelled name/price text as truth
    PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.evaluation.evaluate extraction --version v1 --pages 300

Writes to datasets/reports/: training_metrics.json, classification_report.json, confusion_matrix.png, error_analysis.md,
extraction_comparison.json, model_comparison.json. Records the evaluation in the model registry (status EVALUATED).
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import re
import subprocess
import time
from pathlib import Path

import torch

from ml.dataset.fetch_sources import ROOT
from ml.evaluation.detection import evaluate_detector
from ml.evaluation.metrics import iou, mcnemar, wilson_interval
from ml.registry import Registry, RegistryError
from ml.training.config import MODELS_DIR, ElementDetectorConfig
from ml.training.train_elements import SHOTS, build_model, load_split, predictor

REPORTS = ROOT / "reports"
DESKTOP = Path(__file__).resolve().parents[3] / "desktop"


def load_detector(version: str, device: str):
    d = MODELS_DIR / "element_detection" / f"element-detector-{version}"
    ckpt = torch.load(d / "model.pt", map_location="cpu", weights_only=False)
    cfg = ElementDetectorConfig(**ckpt["config"])
    model = build_model(cfg, pretrained=False)
    model.load_state_dict(ckpt["state_dict"])
    model.to(device).eval()
    return model, cfg, d, ckpt


def device() -> str:
    return "mps" if torch.backends.mps.is_available() else "cpu"


def merge(path: Path, key: str, value) -> None:
    data = json.loads(path.read_text()) if path.exists() else {}
    data[key] = value
    path.write_text(json.dumps(data, indent=2))


# ---------------------------------------------------------------- detector
def detection_confusion(samples, preds_by_page, classes, accept=0.5):
    labels = classes + ["MISSED"]
    cols = classes + ["BACKGROUND"]
    m = [[0] * len(classes + ["MISSED"]) for _ in cols]  # rows: truth (+BACKGROUND), cols: predicted (+MISSED)
    for s in samples:
        preds = [p for p in preds_by_page[s["page_id"]] if p["score"] >= accept]
        used = set()
        for g in s["boxes"]:
            cands = sorted(((iou(p["xyxy"], g["xyxy"]), k) for k, p in enumerate(preds) if k not in used), reverse=True)
            if cands and cands[0][0] >= 0.5:
                used.add(cands[0][1])
                m[classes.index(g["label"])][classes.index(preds[cands[0][1]]["label"])] += 1
            else:
                m[classes.index(g["label"])][len(classes)] += 1
        for k, p in enumerate(preds):
            if k not in used:
                m[len(classes)][classes.index(p["label"])] += 1
    return {"rows_truth": cols, "cols_predicted": labels, "matrix": m}


def plot_confusion(conf: dict, path: Path, title: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    m = np.array(conf["matrix"], dtype=float)
    norm = m / np.maximum(m.sum(axis=1, keepdims=True), 1)
    fig, ax = plt.subplots(figsize=(8.5, 6.5))
    ax.imshow(norm, cmap="Greys", vmin=0, vmax=1)
    ax.set_xticks(range(len(conf["cols_predicted"])), [c.replace("_", "\n") for c in conf["cols_predicted"]], fontsize=8)
    ax.set_yticks(range(len(conf["rows_truth"])), conf["rows_truth"], fontsize=8)
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            ax.text(j, i, f"{int(m[i, j])}", ha="center", va="center", fontsize=8, color="white" if norm[i, j] > 0.5 else "black")
    ax.set_xlabel("predicted (score ≥ 0.5, IoU ≥ 0.5)")
    ax.set_ylabel("ground truth")
    ax.set_title(title, fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def eval_detector(version: str, limit: int | None) -> dict:
    dev = device()
    model, cfg, d, ckpt = load_detector(version, dev)
    test = load_split("test")
    if limit:
        test = random.Random(cfg.seed).sample(test, min(limit, len(test)))
    raw = predictor(model, cfg.classes, dev)
    cache: dict[str, list] = {}

    def predict(s):
        cache[s["page_id"]] = raw(s)
        return cache[s["page_id"]]

    t0 = time.time()
    res = evaluate_detector(predict, test, cfg.classes)
    res["seconds"] = round(time.time() - t0, 1)
    res["device"] = dev
    res["model_bytes"] = (d / "model.pt").stat().st_size
    res["parameters"] = sum(p.numel() for p in model.parameters())
    res["throughput_pages_per_s"] = round(len(test) / max(res["seconds"], 1e-9), 2)
    conf = detection_confusion(test, cache, cfg.classes)
    res["confusion"] = conf
    by_market = collections.defaultdict(lambda: [0, 0])
    for s in test:
        preds = cache[s["page_id"]]
        for g in s["boxes"]:
            best = max((p for p in preds if p["label"] == g["label"]), key=lambda p: p["score"], default=None)
            hit = bool(best and best["score"] >= 0.5 and iou(best["xyxy"], g["xyxy"]) >= 0.5)
            by_market[s["market"]][0] += hit
            by_market[s["market"]][1] += 1
    res["top1_hit_rate_by_market"] = {k: {"rate": round(h / n, 4), "boxes": n, "ci95": [round(x, 4) for x in wilson_interval(h, n)]}
                                      for k, (h, n) in sorted(by_market.items())}

    model_id = f"element-detection/element-detector-{version}"
    (d / "test_metrics.json").write_text(json.dumps(res, indent=2))
    log = [json.loads(line) for line in (d / "train_log.jsonl").open()] if (d / "train_log.jsonl").exists() else []
    merge(REPORTS / "training_metrics.json", model_id, {"config": json.loads((d / "config.json").read_text()), "epochs": log,
                                                        "best_epoch": ckpt["epoch"], "val": json.loads((d / "val_metrics.json").read_text())})
    merge(REPORTS / "classification_report.json", model_id,
          {"split": "klarna test (merchant-disjoint)", **{k: v for k, v in res.items() if k != "confusion"}})
    plot_confusion(conf, REPORTS / "confusion_matrix.png", f"{model_id} — Klarna test ({len(test)} pages)")
    (d / "confusion_matrix.json").write_text(json.dumps(conf, indent=2))
    write_error_analysis(model_id, test, cache, cfg.classes, res)

    reg = Registry()
    if model_id not in reg.models:
        reg.register(task="element-detection", name="element-detector", version=version, kind="torchvision-fasterrcnn",
                     data_sources=cfg.data_sources, artifact=str((d / "model.pt").relative_to(MODELS_DIR.parent)),
                     classes=cfg.classes, config=str((d / "config.json").relative_to(MODELS_DIR.parent)),
                     description="Shopping-interface element detector (5 classes) trained on Klarna screenshots + WTL boxes.")
    try:
        reg.record_evaluation(model_id, "datasets/reports/classification_report.json",
                              {"map50": res["map50"], "mean_top1_hit_rate": res["mean_top1_hit_rate"], "test_pages": len(test)})
    except RegistryError as exc:
        print(f"registry: {exc}")
    reg.save()
    return res


def write_error_analysis(model_id, test, cache, classes, res) -> None:
    lines = [f"# Error analysis — {model_id}\n", f"Klarna test split, {len(test)} pages from merchants never seen in training.\n",
             "| Class | AP@0.5 | Top-1 hit | False-positive rate (class not labelled) |", "|---|---|---|---|"]
    for c in classes:
        p = res["per_class"][c]
        lines.append(f"| {c} | {p['ap50']} | {p['top1_hit_rate']} | {p['false_positive_rate']} (n={p['unlabelled_pages']}) |")
    lines += ["", "## Top-1 hit rate by market (95% Wilson CI)", ""]
    for k, v in res["top1_hit_rate_by_market"].items():
        lines.append(f"- {k}: {v['rate']} [{v['ci95'][0]}, {v['ci95'][1]}] over {v['boxes']} boxes")
    lines += ["", "## Confusions between classes (truth → predicted, IoU ≥ 0.5)", ""]
    conf = res["confusion"]
    for i, t in enumerate(conf["rows_truth"]):
        for j, p in enumerate(conf["cols_predicted"]):
            if t != p and conf["matrix"][i][j] and not (t == "BACKGROUND" and p == "MISSED"):
                lines.append(f"- {t} → {p}: {conf['matrix'][i][j]}")
    lines += ["", "## Most confident misses (best box of the right class scored high but missed the truth)", ""]
    worst = []
    for s in test:
        for g in s["boxes"]:
            best = max((p for p in cache[s["page_id"]] if p["label"] == g["label"]), key=lambda p: p["score"], default=None)
            if best and best["score"] >= 0.5 and iou(best["xyxy"], g["xyxy"]) < 0.5:
                worst.append((best["score"], s["page_id"], g["label"], round(iou(best["xyxy"], g["xyxy"]), 2)))
    for sc, pid, lab, o in sorted(worst, reverse=True)[:25]:
        lines.append(f"- `{pid}` {lab}: score {sc:.2f}, IoU {o}")
    lines += ["", "Known label noise: WTL boxes are the labelled DOM node's layout box; a few are offset by ~10 px or",
              "cover a wrapper element (e.g. the whole image carousel), which lowers IoU without the detection being wrong.", ""]
    (REPORTS / "error_analysis.md").write_text("\n".join(lines))


# ---------------------------------------------------------------- extraction comparison
NUM = re.compile(r"\d{1,3}(?:[ ,.]\d{3})*(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?")


def parse_price(text: str | None) -> float | None:
    """Numeric value of a price string in US/GB/EU formats ('$1,299.00', '£12.50', '3,79 €'); None if absent."""
    if not text:
        return None
    m = NUM.search(text.replace(" ", " "))
    if not m:
        return None
    s = m.group(0).replace(" ", "")
    if re.search(r"[.,]\d{1,2}$", s):
        dec_sep = s[-3] if s[-3] in ".," else s[-2]
        whole, dec = s[: s.rfind(dec_sep)], s[s.rfind(dec_sep) + 1:]
        return float(re.sub(r"[.,]", "", whole) + "." + dec)
    return float(re.sub(r"[.,]", "", s))


def tokens(text: str | None) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def name_match(pred: str | None, truth: str | None, thr: float = 0.8) -> bool:
    p, t = tokens(pred), tokens(truth)
    if not p or not t:
        return False
    common = sum((collections.Counter(p) & collections.Counter(t)).values())
    if not common:
        return False
    prec, rec = common / len(p), common / len(t)
    return 2 * prec * rec / (prec + rec) >= thr


def eval_extraction(version: str, pages: int) -> dict:
    dev = device()
    model, cfg, d, _ = load_detector(version, dev)
    rng = random.Random(cfg.seed)
    test = [s for s in load_split("test") if s["market"] in ("US", "GB")
            and {"PRODUCT_NAME", "PRODUCT_PRICE"} <= {b["label"] for b in s["boxes"]}]
    sample = rng.sample(test, min(pages, len(test)))
    pred = predictor(model, cfg.classes, dev)
    inputs = REPORTS / "extraction_inputs.jsonl"
    with inputs.open("w") as f:
        for s in sample:
            ps = pred(s)
            top = {c: max((p for p in ps if p["label"] == c and p["score"] >= 0.5), key=lambda p: p["score"], default=None)
                   for c in ("PRODUCT_NAME", "PRODUCT_PRICE")}
            f.write(json.dumps({"page_id": s["page_id"], "image": str(SHOTS / s["image"]),
                                "name_box": top["PRODUCT_NAME"]["xyxy"] if top["PRODUCT_NAME"] else None,
                                "price_box": top["PRODUCT_PRICE"]["xyxy"] if top["PRODUCT_PRICE"] else None}) + "\n")
    outputs = REPORTS / "extraction_outputs.jsonl"
    subprocess.run(["node", "scripts/eval-extraction.cjs", str(inputs), str(outputs)], cwd=DESKTOP, check=True)
    got = {r["page_id"]: r for r in map(json.loads, outputs.open())}

    rows = []
    for s in sample:
        truth = {b["label"]: b["text"] for b in s["boxes"]}
        tp = parse_price(truth.get("PRODUCT_PRICE"))
        r = got[s["page_id"]]
        rows.append({
            "page_id": s["page_id"], "truth_name": truth.get("PRODUCT_NAME"), "truth_price": tp,
            "existing_name_ok": name_match(r["existing"]["name"], truth.get("PRODUCT_NAME")),
            "ml_name_ok": name_match(r["ml"]["name"], truth.get("PRODUCT_NAME")),
            "existing_price_ok": tp is not None and r["existing"]["price"] is not None and abs(float(r["existing"]["price"]) - tp) < 0.005,
            "ml_price_ok": tp is not None and r["ml"]["price"] is not None and abs(float(r["ml"]["price"]) - tp) < 0.005,
            "existing_action": r["existing"]["action"], "existing": r["existing"], "ml": r["ml"], "ocr_ms": r["ocr_ms"]})

    def summary(field_a: str, field_b: str) -> dict:
        n = len(rows)
        a = sum(x[field_a] for x in rows)
        b = sum(x[field_b] for x in rows)
        only_a = sum(x[field_a] and not x[field_b] for x in rows)
        only_b = sum(x[field_b] and not x[field_a] for x in rows)
        return {"n": n, "existing": {"correct": a, "rate": round(a / n, 4), "ci95": [round(v, 4) for v in wilson_interval(a, n)]},
                "ml": {"correct": b, "rate": round(b / n, 4), "ci95": [round(v, 4) for v in wilson_interval(b, n)]},
                "only_existing_correct": only_a, "only_ml_correct": only_b, "mcnemar_p": round(mcnemar(only_a, only_b), 6)}

    res = {"model": f"element-detection/element-detector-{version}", "pages": len(rows),
           "selection": "seeded random US/GB Klarna test pages with labelled name and price (merchants unseen in training)",
           "truth": "Klarna analysts' labelled Name / Price node text", "ocr": "production Tesseract.js pipeline, same lines for both",
           "name_rule": "token F1 >= 0.8 against the labelled name", "price_rule": "numeric value equal to the labelled price",
           "product_name": summary("existing_name_ok", "ml_name_ok"), "price": summary("existing_price_ok", "ml_price_ok"),
           "existing_detector_returned_nothing": sum(1 for x in rows if x["existing_action"] is None),
           "ocr_ms_median": sorted(x["ocr_ms"] for x in rows)[len(rows) // 2] if rows else None,
           "not_measured": ["merchant (no merchant label in Klarna)", "quantity (no quantity label in Klarna)"]}
    (REPORTS / "extraction_comparison.json").write_text(json.dumps({**res, "rows": rows}, indent=2, ensure_ascii=False))
    merge(REPORTS / "model_comparison.json", "product_extraction_klarna_en", res)
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["detector", "extraction"])
    ap.add_argument("--version", default="v1")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--pages", type=int, default=300)
    a = ap.parse_args()
    res = eval_detector(a.version, a.limit) if a.what == "detector" else eval_extraction(a.version, a.pages)
    print(json.dumps({k: v for k, v in res.items() if k not in ("confusion", "rows")}, indent=1)[:4000])


if __name__ == "__main__":
    main()
