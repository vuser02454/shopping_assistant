# Screen-activity ML pipeline

Status: **phases 1–7 done for the models the data supports; activity model, integration and A/B test are blocked on
human labels** (see [Gates](#gates)). Numbers below are measured; reports live in `datasets/reports/`.

## Layout

```
shopwise/
├── datasets/                         raw data git-ignored; manifests, licences, reports committed
│   ├── quick_commerce_screen_recordings/   23 MP4s (HF, sha256-verified), frames/, annotations/ (human labels)
│   ├── synerise_recsys2025/                code/ (git clone), data/ (event parquet), CC BY-NC
│   ├── klarna_product_page_dataset_WTL_50k/        raw -> ~/Downloads/… (symlink), processed/ (boxes, splits)
│   ├── klarna_product_page_dataset_screenshots_50k/ raw -> ~/Downloads/… (symlink)
│   └── reports/                      inventory, quality, compatibility, training, evaluation, comparison
├── backend/requirements-ml.txt       ML-only deps, installed into backend/.venv-ml (API deps unchanged)
└── backend/ml/
    ├── dataset/      fetch_sources, inspect_sources, parse_annotations, extract_frames, deduplicate,
    │                 normalize_labels (unified taxonomy), prepare_training_data (leakage-free splits)
    ├── annotation/   label_tool (local labelling UI) + schema (validation)
    ├── training/     config, train_elements (Model B), train_events (Synerise)
    ├── evaluation/   metrics (AP, P/R/F1, Wilson CI, McNemar, z-test, bootstrap), detection, evaluate
    ├── models/       registry.json (+ git-ignored artifacts per model/version)
    ├── registry.py   versions, provenance, status, promotion rules, rollback
    └── tests/        pytest: metrics, dataset pipeline, registry
desktop/scripts/eval-extraction.cjs   runs the production OCR + existing detector vs ML boxes (offline evaluation)
```

## Commands (from `shopwise/backend`)

```bash
python3 -m venv .venv-ml && .venv-ml/bin/pip install -r requirements-ml.txt
.venv-ml/bin/python -m ml.dataset.fetch_sources all          # download QC + Synerise, link Klarna (no copies)
.venv-ml/bin/python -m ml.dataset.inspect_sources --hash     # -> datasets/reports/dataset_inventory.*
.venv-ml/bin/python -m ml.dataset.parse_annotations          # Klarna WTL boxes -> processed/annotations.jsonl (~3 min)
.venv-ml/bin/python -m ml.dataset.extract_frames             # QC frames @2 fps, transitions, redundancy
.venv-ml/bin/python -m ml.dataset.deduplicate klarna && .venv-ml/bin/python -m ml.dataset.deduplicate quick_commerce
.venv-ml/bin/python -m ml.dataset.prepare_training_data klarna && .venv-ml/bin/python -m ml.dataset.prepare_training_data quick_commerce
PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.training.train_elements --version v1 --epochs 10 --images-per-epoch 4000 --val-images 600
.venv-ml/bin/python -m ml.training.train_events --modulus 100 --version v1
PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.evaluation.evaluate detector --version v1
PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.evaluation.evaluate extraction --version v1 --pages 300
.venv-ml/bin/python -m ml.annotation.label_tool --annotator "<name>"   # standalone labelling page (same storage as /admin/labels)
.venv-ml/bin/python -m ml.annotation.ocr_frames sample_9 sample_12 sample_13   # OCR (2x) of non-redundant frames
.venv-ml/bin/python -m ml.annotation.ai_draft sample_9 sample_12 sample_13      # AI suggestions (never labels)
.venv-ml/bin/python -m ml.annotation.quality                                     # annotation report + training gate
.venv-ml/bin/python -m ml.annotation.exchange export                             # all datasets in the exchange schema
.venv-ml/bin/python -m pytest -q ml/tests
```

Klarna sources default to `~/Downloads/<name>`; override with `KLARNA_WTL_DIR` / `KLARNA_SCREENSHOTS_DIR`.
Data root override: `SHOPWISE_DATASETS`.

## The data (measured, `datasets/reports/dataset_inventory.md`)

| Source | Licence | What it holds | Labels | Used for |
|---|---|---|---|---|
| Quick Commerce recordings (Hugging Face, pinned revision) | CC BY 4.0 | 23 MP4s, 98 min; sample_17 = sample_16 (byte-identical) → 22 sessions; 11,419 frames @2 fps | **none** | activity model, after human labelling |
| Synerise RecSys 2025 | CC BY-NC 4.0 | 176 M events, 1.9 M clients, Jun–Nov 2022; names/queries only as quantized embeddings | event types | next-event prior only (never images) |
| Klarna WTL 50k | CC BY-NC-SA 4.0 | 51,701 pages (DOM + node boxes), 8,175 merchants, 8 markets | 252,188 analyst boxes, 5 element types | element detector |
| Klarna screenshots 50k | CC BY-NC-SA 4.0 | 39,793 PNGs, 375 px wide (top of page) | via WTL | element detector |

Only Klarna WTL + screenshots are combined (same pages). Splits: Klarna merchant-disjoint 23,684 / 4,052 / 11,782
pages (216 cross-split near-duplicates dropped); Quick Commerce by whole recording, near-duplicate recordings grouped
(16 / 3 / 3, test = sample_9, 12, 13: too few sessions for confident estimates); Synerise by client (70/15/15).
The 7 other requested element types (remove-from-cart, wishlist, checkout, order confirmation, payment status, quantity
selector, merchant name) have **no labels in any dataset** and are not trained.

## Models

| Model | Data | Status | Held-out result |
|---|---|---|---|
| Element detector v1 (Faster R-CNN MobileNetV3-FPN, COCO-pretrained, 5 classes) | Klarna | training in progress | not evaluated yet (held-out results will be in `datasets/reports/classification_report.json`) |
| Event-transition v1 (gradient boosting, next event from the last 5) | Synerise | EVALUATED | macro-F1 0.373 vs 0.188 for majority / Markov baselines; accuracy 0.61 vs 0.88 (baselines always say "page view"); add-to-cart F1 0.15, purchase F1 0.28: weak, a soft prior only |
| Activity model | Quick Commerce + human labels | **not started: no labels yet** | — |
| Existing rules + OCR detector | — | PRODUCTION (fallback) | measured against ML extraction on Klarna EN pages: `extraction_comparison.json` |

Both trained models are **non-commercial** (training-data licences) and the registry refuses to promote them.

## Labels: Admin → Label recordings

`/admin/labels` (admin token) shows the 22 recordings, test recordings first. Step through frames (←/→, Shift+arrow to
the next screen change), pick the activity (1–0), add the product / price / quantity seen, Enter to save, and
**Mark fully reviewed** when the whole recording was watched (then unlabelled time counts as "no action").
Saved to `datasets/quick_commerce_screen_recordings/annotations/<video>.json`, validated, with annotator and time.
Labels are never pre-filled automatically. The **AI suggestions** panel lists drafts from `ml/annotation/ai_draft.py`
(OCR + conservative rules: cart-counter changes, "Showing results for", product-page cues, checkout steps,
explicit confirmations). **Check and use** jumps to the frame and fills the form. You check it and save it, so it
becomes a human label that records `from_ai_draft`. **Reject** dismisses it. The gate and the comparison never read
drafts. Per-dataset analysis and the exchange schema: [DATASET_ANNOTATION.md](DATASET_ANNOTATION.md).

## Opt-in training samples from customers' screen recording

My ShopWise → Shopping activity → **Help improve detection** (Off by default · Text only · Text and a small
screenshot). When the desktop assistant saves an add to cart, removal, wishlist, checkout, purchase, payment or
subscription, it posts the moment to `screen_ml_samples`: the detector's prediction and confidences, the redacted OCR
lines and (top level only) a ≤960 px JPEG. The customer's confirm / correct / reject on the detection becomes the label
(`verified` / `rejected`); everything else stays `unverified` and is never used as ground truth. Use only verified,
consented samples for training, and review them first; nothing retrains automatically. Counts:
`GET /admin/ml-samples/stats`.

## Gates (in order; nothing skips ahead)

1. ✅ Datasets integrated and inspected; reports written.
2. ✅ Preprocessing, de-duplication, leakage-free splits, unified taxonomy (`normalize_labels.py`).
3. ✅ Labelling tool (in the app) and opt-in sample capture.
4. ⏳ Element detector: training → held-out evaluation → extraction comparison with the existing detector.
5. ⛔ Activity model: needs human labels (start with test recordings sample_9, 12, 13).
6. ⛔ Existing vs ML detector on the same labelled test recordings (paired, McNemar + Wilson intervals).
7. ⛔ Integration into the recorder as a second detector behind the same rules (sensitive guard, confirmation,
   ledger), existing detector as fallback.
8. ⛔ Flagsmith experiment `screen_activity_model_comparison` (stable per-user assignment), only after 5–7 pass.

