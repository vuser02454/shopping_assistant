# Screen-activity dataset: consolidated report

Generated 2026-11-28T06:33:44+00:00. Verified = saved by a person. AI suggestions are not labels.

## Recordings

- 22 recordings; OCR done 22; AI suggestions drafted 22; fully reviewed by a person 0

## AI suggestions

Total 229 (by confidence: {'LOW': 54, 'MEDIUM': 143, 'HIGH': 32}; add-to-cart timing: {'unknown': 20, 'exact': 59, 'window': 65}).

| Activity | Suggestions |
|---|---|
| PRODUCT_VIEWED | 31 |
| PRODUCT_SEARCHED | 32 |
| ADDED_TO_CART | 140 |
| REMOVED_FROM_CART | 4 |
| WISHLISTED | 0 |
| CHECKOUT_STARTED | 22 |
| PURCHASE_CONFIRMED | 0 |
| SUBSCRIPTION | 0 |
| PAYMENT | 0 |
| UNKNOWN | 0 |

Review: approved 0 · corrected 0 · rejected 0 · pending 229

## Duplicates and missing events

- Product-view segments merged as one viewing: 4; exact duplicates dropped: 0; repeat views flagged (same product, other activity in between): 1
- Frames skipped by the privacy guard (card / OTP / banking text, including price rows that look like card numbers): 91
- Missing events (labels with no suggestion, reviewed recordings only): 0
- False suggestions (no matching label, reviewed recordings only): 0

## Verified examples (human labels in fully reviewed recordings)

| Activity | Train | Val | Test |
|---|---|---|---|
| PRODUCT_VIEWED | 0 | 0 | 0 |
| PRODUCT_SEARCHED | 0 | 0 | 0 |
| ADDED_TO_CART | 0 | 0 | 0 |
| REMOVED_FROM_CART | 0 | 0 | 0 |
| WISHLISTED | 0 | 0 | 0 |
| CHECKOUT_STARTED | 0 | 0 | 0 |
| PURCHASE_CONFIRMED | 0 | 0 | 0 |
| SUBSCRIPTION | 0 | 0 | 0 |
| PAYMENT | 0 | 0 | 0 |
| UNKNOWN | 0 | 0 | 0 |

Dataset ready for activity-model training: **no**

## Detector evaluation (held-out Klarna test merchants)

- mAP@0.5 0.6706, mean top-1 hit rate 0.6899 on 11782 pages; latency median 65.3 ms (p95 80.4 ms, mps); 18,950,729 parameters

| Class | AP@0.5 | Precision@0.5 | Recall@0.5 | Top-1 hit | False-positive rate |
|---|---|---|---|---|---|
| PRODUCT_NAME | 0.7719 | 0.7753 | 0.778 | 0.7629 | 0.6136 |
| PRODUCT_PRICE | 0.535 | 0.6148 | 0.5787 | 0.5532 | 0.2556 |
| PRODUCT_IMAGE | 0.7915 | 0.7355 | 0.8692 | 0.8566 | 0.8354 |
| ADD_TO_CART_BUTTON | 0.7708 | 0.7925 | 0.7811 | 0.7706 | 0.176 |
| CART_ICON | 0.4837 | 0.5782 | 0.5176 | 0.5062 | 0.4923 |

## Existing detector vs ML (product extraction, same pages, same OCR)

300 seeded US/GB Klarna test pages (merchants unseen in training); truth = analysts' labelled name/price text.
- all pages, product_name: existing 0.1667 [0.1288, 0.213] vs ML 0.7167 [0.6632, 0.7647] (n=300, McNemar p=0.0)
- all pages, price: existing 0.2467 [0.2013, 0.2984] vs ML 0.43 [0.3752, 0.4866] (n=300, McNemar p=0.0)
- pages where the existing detector produced a record, name: existing 0.3106 [0.2442, 0.3858] vs ML 0.7019 [0.6272, 0.7671] (n=161, McNemar p=0.0)
- pages where the existing detector produced a record, price: existing 0.4596 [0.3845, 0.5367] vs ML 0.4037 [0.331, 0.4809] (n=161, McNemar p=0.107752)

## Element detector applied to the recordings (transfer, not accuracy)

- 31 drafted product views; detector found a name box with readable text in 26
- where rules and detector both named the product: 18/18 agree
- names filled by the detector where the rules had none: 8; adds named from them: 9
- agreement is consistency between two AI methods, not accuracy; only human labels measure accuracy

## Blockers for activity-model training

- no human labels yet: review the AI suggestions in Admin → Label recordings (test recordings first)
- train has 0 PRODUCT_VIEWED (need ≥20)
- val has 0 PRODUCT_VIEWED (need ≥5)
- test has 0 PRODUCT_VIEWED (need ≥5)
- train has 0 ADDED_TO_CART (need ≥20)
- val has 0 ADDED_TO_CART (need ≥5)
- test has 0 ADDED_TO_CART (need ≥5)
- train has 0 CHECKOUT_STARTED (need ≥20)
- val has 0 CHECKOUT_STARTED (need ≥5)
- test has 0 CHECKOUT_STARTED (need ≥5)
- train has 0 PURCHASE_CONFIRMED (need ≥20)
- val has 0 PURCHASE_CONFIRMED (need ≥5)
- test has 0 PURCHASE_CONFIRMED (need ≥5)
- test recordings not fully reviewed: sample_9, sample_12, sample_13
- no recording in this dataset shows an order confirmation (checked: OCR text of all frames and the final screens of all 22 recordings), so PURCHASE_CONFIRMED cannot reach the gate from this dataset alone; it needs consented recordings that include completed orders

Flagsmith experiment: not created: the activity model is not trained, evaluated or integrated.
