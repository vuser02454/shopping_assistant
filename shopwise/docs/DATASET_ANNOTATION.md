# Dataset analysis and annotation

Every number below was measured from the files (reports in `datasets/reports/`). Nothing is taken from a dataset card
without checking it. Exports in the ShopWise annotation exchange schema are in `datasets/annotations_export/`.

## The annotation exchange schema

Defined, validated and loaded by `backend/ml/annotation/exchange.py`:

```json
{
  "dataset": {"name": "", "source": "", "description": "", "licence": "", "supported_tasks": []},
  "annotations": [{
    "sample_id": "", "frame_number": null, "timestamp_seconds": null, "activity": "UNKNOWN",
    "product": {"name": null, "brand": null, "price": null, "currency": null, "quantity": null,
                "merchant": null, "category": null, "url": null},
    "ui_elements": [{"type": "ADD_TO_CART_BUTTON", "bbox": {"x_min": 0.1, "y_min": 0.4, "x_max": 0.9, "y_max": 0.45}}],
    "evidence": "", "confidence": "LOW", "annotation_source": "AI_GENERATED", "requires_human_review": true
  }]
}
```

Values that are not available are `null`. Bounding boxes are normalised to 0–1 and given only when an image and its
coordinate system exist. Extra keys (for example `end_frame_number`, `dataset_fields`, `review`) are allowed.

`annotation_source` keeps the origin of every label separate:

| Value | Meaning | Ground truth? |
|---|---|---|
| `DATASET_ORIGINAL` | Shipped with the dataset: Klarna analysts' element labels, Synerise logged event types | yes |
| `DERIVED_FROM_ORIGINAL` | Computed deterministically from original fields (normalised box, price parsed from the labelled text); the original is kept beside it | yes |
| `AI_GENERATED` | Drafted by rules over OCR (Quick Commerce videos); always `requires_human_review: true` | **no** |
| `HUMAN` | Saved by a person in Admin → Label recordings | yes |

The training pipeline must read labels through `exchange.training_rows(doc)`. It yields only ground truth and
silently drops AI drafts. A draft a person accepted can be used as an explicitly *weak* label with
`allow_ai_weak=True`, and is then marked `weak_label: true`. The activity-training gate (`ml/annotation/quality.py`)
and the detector comparison read only human labels.

Activity rules applied everywhere:
- a listing is not a product view;
- checkout is not a purchase, and a payment page is not a successful payment;
- a purchase needs explicit confirmation evidence;
- a visible button is not a click;
- anything else is `UNKNOWN`.

---

## 1. Quick Commerce Grocery App Screen Recording Dataset

1. **Description.** 23 MP4 screen recordings (98.4 min) of simulated shopping sessions in Indian quick-commerce
   apps. Source: `huggingface.co/datasets/vvijwal/Quick_Commerce_Grocery_App_Screen_Recording_Dataset`, pinned
   revision `c80e3643`.
   - **Apps seen:** a Zepto-style app (sample_12), a Blinkit/Instamart-style "N items · View Cart" app (sample_9,
     sample_13) and others.
   - **Resolutions:** 380–392×848–864 (18 videos), 576×1280 (1), 1080×2340 (3); 24–104 fps.
   - **Duplicates:** sample_17 is byte-identical to sample_16, leaving 22 sessions. Some recordings share
     near-identical frames: sample_2/7/8/18/22, sample_5/19, sample_10/11 and sample_12/13.
   - **Contents:** some have audio, which is never used. An "XRecorder" watermark appears on some.
2. **Supported tasks.** Temporal shopping-activity recognition (only after human labelling), screen-state
   classification, OCR-based product extraction, and testing whether a Klarna-trained element detector transfers.
3. **Existing labels.** **None.** The repository contains the videos and a README only: no annotations, no timestamps,
   no session or user metadata.
4. **Sample annotations.** AI-generated drafts for sample_9, 12 and 13 (32 drafts). Each draft was checked by eye
   against its frame. **That check was done by the same AI that wrote the drafting rules, so it is not an independent
   evaluation.**
   - **What the check found:**
     - every draft shows the activity it claims;
     - one product view is drafted twice (sample_13, Odomos, the first without a readable name);
     - adds are placed at the first reading of the new item count, with the window since the previous count shown.
   - **Known misses (recall is incomplete):**
     - sample_9: the 3→4 item add;
     - sample_12: several adds, because its pink "View Cart" bubble reads unreliably;
     - adds before the first stable counter reading (marked LOW, quantity unknown);
     - purchases: none of the three recordings shows an order confirmation, so none is drafted.
   - **Example** (sample_13):
     ```json
     {"sample_id": "sample_13#f245", "frame_number": 245, "timestamp_seconds": 122.0, "action_window_start_seconds": 97.5,
      "activity": "ADDED_TO_CART", "product": {"quantity": 1, "name": null, "...": null},
      "evidence": "Cart counter 2 → 3 items between 97.5 s and 122.0 s (each value stable on ≥3 frames).",
      "confidence": "MEDIUM", "annotation_source": "AI_GENERATED", "requires_human_review": true}
     ```
5. **JSON output.** `datasets/quick_commerce_screen_recordings/annotations_ai/<video>.json` (per recording, with
   review state) and `datasets/annotations_export/quick_commerce_recordings.json` (human labels and drafts, each with
   its source).
6. **Missing labels and metadata.**
   - Every activity label.
   - Product identity, except where a product page title is read.
   - Merchant or app name (no reliable on-screen signal; `null`).
   - Category, URL, user or session metadata.
   - Element boxes: only OCR text-line boxes exist (`bbox_source: ocr_text_line`), which cover the text, not the whole
     button.
7. **Limitations.**
   - **Few sessions:** 22, so the recording-level test split has 3 (sample_9, 12, 13) and confidence intervals will be wide.
   - **Simulated sessions** with app-specific UI.
   - **OCR misreads:** at native size the text is about 8 px high, so frames are upscaled 2× for OCR. Even then "₹"
     is read as "¥", "2" or "T", and digits as letters ("Sitems" for "5 items").
   - **Rarely shown:** order confirmations are rare.
   - **Personal data:** the dataset card says data was anonymised, but a phone number is visible in sample_9 at 281 s
     (a Google phone-picker dialog). Drafts redact numbers; the OCR files are git-ignored.
8. **Preprocessing.**
   - `extract_frames` (2 fps, screen changes, redundant frames, exact duplicate videos skipped).
   - `deduplicate quick_commerce`, then `prepare_training_data quick_commerce`. Splits are by recording, with linked
     recordings grouped.
   - `ocr_frames`: non-redundant frames, 2× upscale, the desktop app's Tesseract model.
   - `ai_draft`, then human review in **Admin → Label recordings**, then `quality` (the gate).
9. **Recommended model.** Once the gate passes:
   - a per-frame encoder (a small pretrained CNN such as MobileNetV3, or the element detector's backbone) plus OCR
     text features (cue words, counter value);
   - a light temporal model over a window of about 8 frames (1-D convolution or GRU), predicting the activity at
     screen changes;
   - the existing purchase rules on top: no purchase without confirmation evidence.

   With 22 sessions, a large video transformer would overfit. Start with this and report it against the rules detector.
10. **Integration.**
    - **Labels:** label in the app, preferably by checking AI suggestions. Uncertain events are saved as "Unsure" and
      count as UNKNOWN.
    - **Gate:** run `.venv-ml/bin/python -m ml.annotation.quality`. Train only when it reports READY.
    - **Loading for training:** read labels from `annotations/<video>.json`, or from the export with
      `exchange.training_rows(load(path))`, which drops AI drafts.

## 2. Synerise RecSys Challenge 2025

1. **Description.** Anonymised real e-commerce logs, 23 Jun – 9 Nov 2022.
   - **Events:** page visits 156,032,014; search queries 10,218,831; add to cart 5,674,064; remove from cart
     1,937,170; product buys 1,775,394.
   - **Products:** 1,260,365 with category id, a price bucket (0–99) and a quantised name embedding.
   - **Splits:** `relevant_clients.npy` (1 M) and target files for 10 Nov – 7 Dec.
   - **Source:** code at `github.com/Synerise/recsys2025` (MIT); data `challenge_dataset.tar.gz` from recsys.synerise.com.
2. **Supported tasks.** Next-event and funnel modelling, churn and propensity prediction, behavioural features for
   recommendations.
3. **Existing labels.** Event types with timestamps, which are reliable logged events; propensity and churn targets.
   No text: product names and queries are only 16-number quantised embeddings, and urls are ids.
4. **Sample annotations.** In `datasets/annotations_export/synerise_recsys2025.sample.json`: the last 25 events of
   3 seeded clients (75 events: 64 page visits → `UNKNOWN`, 5 add, 2 remove, 4 buy), each with `dataset_fields`
   (sku, category id, price bucket, url id).
5. **JSON output.** As above (`DATASET_ORIGINAL`, `requires_human_review: false`).
6. **Missing labels and metadata.**
   - No product names, brands, prices (only buckets) or currency.
   - No page types: a page visit can't be called a product view.
   - No screens, no merchant.
7. **Limitations.**
   - Non-commercial licence.
   - One unknown retailer.
   - Heavily imbalanced: 88% of events are page visits.
   - Says nothing about how a screen looks, so it can't train or test a visual model, and **must never be rendered
     into synthetic screenshots**.
8. **Preprocessing.**
   - Sample clients by hash, split by client (70/15/15), sort events per client.
   - Features: the last 5 event types, log time gaps, counts in the last 20 events, hour of day.
   - All implemented in `ml/training/train_events.py`.
9. **Recommended model.** Gradient boosting on sequence features (done: event-transition-v1); a GRU over event
   sequences if more is needed.
   - **event-transition-v1 measured:** macro-F1 0.373 vs 0.188 for majority and Markov baselines; add-to-cart F1
     0.15; purchase F1 0.28.
   - **Use:** only as a soft plausibility prior for the screen detector, never as evidence of a purchase.
   - **Class name:** its "PRODUCT_VIEWED" class means "page visit".
10. **Integration.** Load the model from `ml/models/metadata/event-transition-v1/` through the registry; it can't be
    promoted (non-commercial). Feed it the sequence of confirmed screen events to score how plausible a new event is.

## 3. Klarna Product Page Dataset — WTL 50k

1. **Description.** 51,701 product pages from 8,175 merchants in 8 markets (DE 16,765; GB 11,144; US 11,003; FI 5,623;
   SE 4,866; AT 1,316; NO 852; NL 132), crawled 2018–19.
   - **Per page:** `source.html` (rendered DOM), `page_metadata.json` (url, market, page type) and
     `elements_metadata.json` (every DOM node: tag, text, `location{x,y}`, `size{width,height}` in page pixels at a
     375 px viewport, styles).
   - **Split:** Klarna's own train/test (36,145 / 15,556 pages), with no merchant in both.
   - **Source:** Zenodo record 12605480; Hotti et al., arXiv:2111.02168.
2. **Supported tasks.** Web element localisation and nomination, product name and price extraction, DOM-structure
   learning.
3. **Existing labels.** Analysts labelled 5 elements with the node attribute `klarna-ai-label`: Name (51,589 nodes),
   Price (51,593), Add to cart (51,588), Cart (49,001) and Main picture (48,417), 252,188 in total.
   - 45,612 pages have all 5 labels and 5,915 have 4.
   - **Labels live only in `elements_metadata.json`.** `page_metadata.json` lists labels for just 9 pages.
   - Problems: 936 empty boxes and 117 duplicate labels.
4. **Sample annotations.** In `datasets/annotations_export/klarna_product_pages.sample.json` (50 seeded pages). Each
   carries the original labels as `ui_elements` (type mapped to the ShopWise taxonomy, `original_label` kept,
   normalised box), the labelled name text, the price parsed from the labelled price text with its currency, and the
   merchant from the folder name. Activity is `UNKNOWN`: a crawler snapshot has no user.
5. **JSON output.** As above. Full conversion: `exchange.klarna_annotation(record)` over
   `processed/annotations.jsonl`.
6. **Missing labels and metadata.**
   - No boxes for quantity selector, remove-from-cart, wishlist, checkout, payment status, order confirmation or
     merchant name.
   - No brand or category.
   - Product URL only in page metadata.
   - No user actions.
7. **Limitations.**
   - Non-commercial, share-alike licence.
   - European and US pages from 2018–19 that look different from Indian quick-commerce apps.
   - Boxes are DOM layout boxes: some are about 10 px off, or cover a wrapper such as a whole image carousel.
8. **Preprocessing.**
   - `parse_annotations`: about 3 minutes with 9 processes.
   - Keep boxes at least half inside the screenshot and clip them (`prepare_training_data klarna`).
   - Validation is 15% of the *train merchants*; Klarna's test split stays the test set.
   - Cross-split near-duplicates dropped: 216.
9. **Recommended model.** A small detector fine-tuned from COCO, which is what is being trained: Faster R-CNN with a
   MobileNetV3-Large FPN backbone, 5 classes, at native 375 px width. A DOM-based classifier (as in the paper) is
   possible, but ShopWise sees screenshots, not DOM.
10. **Integration.** `ml/training/train_elements.py`, `ml/evaluation/evaluate.py detector`, then the registry
    (non-commercial, so experiment-only). In the recorder, its boxes could restrict where OCR reads the name and price.
    The extraction comparison with the existing detector is `evaluate extraction`.

## 4. Klarna Product Page Dataset — Screenshots 50k

1. **Description.** 39,793 PNG screenshots (`first.png`), all exactly 375×2000 px (the top of the page), none corrupt. The
   folder layout matches the WTL dataset; 11,908 WTL pages have no screenshot, because per the card only pages that
   rendered correctly on mobile were kept.
2. **Supported tasks.** Visual element detection (with WTL boxes), page-layout recognition, OCR benchmarking.
3. **Existing labels.** None of their own; labels come from the matching WTL page (all 39,793 have one).
4. **Sample annotations.** Same file as the WTL sample: every annotation names its `image`, and the boxes are
   normalised to that image.
5. **JSON output.** As for WTL.
6. **Missing.** No labels below 2000 px (boxes there are dropped). No product images apart from the page itself.
7. **Limitations.**
   - 26 groups of byte-identical files (28 extra copies).
   - 329 pairs of identical perceptual hashes and 1,410 near-duplicate groups (82 spanning train and test).
   - Mobile layout only.
   - Same licence and domain-gap limits as WTL.
8. **Preprocessing.** `deduplicate klarna` (perceptual hash, Hamming distance ≤ 4); no resizing for the detector
   (native width).
9. **Model.** Combined with WTL as above. Do **not** mix these images with the Quick Commerce frames into one training
   set: different labels (elements vs activities), different domain, different licence.
10. **Integration.** The detector's training data (`processed/{train,val,test}.jsonl`) points at these images through
    the symlinked `raw/` folder, so no copy is made.

---

## How the datasets fit together

| Dataset | Kind | Task in ShopWise | Combined with |
|---|---|---|---|
| Quick Commerce | video | activity recognition (needs human labels), detector comparison | nothing (own domain) |
| Synerise | event logs | event-sequence prior | nothing (no images, never rendered) |
| Klarna WTL | DOM + boxes | element supervision | Klarna screenshots (same pages) |
| Klarna screenshots | images | element detector input | Klarna WTL |

**Transfer, not merging:** the Klarna-trained element detector can be applied to Quick Commerce frames. Its boxes then
become *features* for the activity model, which is trained only on human-labelled Quick Commerce recordings.
