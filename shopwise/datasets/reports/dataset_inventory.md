# Dataset inventory

Generated 2026-11-28T01:08:41+00:00 by `ml.dataset.inspect_sources`. Every value is measured from the files.

| Source | Licence | Files | Videos | Screenshots | Annotations | Labels | Size |
|---|---|---|---|---|---|---|---|
| klarna_wtl | CC BY-NC-SA 4.0 (NON-COMMERCIAL, share-alike: experiment-only models) | 155103 | 0 | 0 | 252188 | Name, Price, Main picture, Add to cart, Cart | 0.00 GB |
| quick_commerce | CC BY 4.0 (commercial use allowed with attribution) | 24 | 23 | 0 | 0 | none | 1.59 GB |
| synerise | CC BY-NC 4.0 (NON-COMMERCIAL: experiment-only models) | 18 | 0 | 0 | 175637473 | add_to_cart, page_visit, product_buy, remove_from_cart, search_query | 1.71 GB |
| klarna_screenshots | CC BY-NC-SA 4.0 (NON-COMMERCIAL, share-alike: experiment-only models) | 39793 | 0 | 39793 | 0 | none | 9.28 GB |

## klarna_wtl

- Source: https://zenodo.org/records/12605480 (local copy linked, not duplicated)
- Annotation quality: Analyst-labelled, 1 node per label per page. Boxes are page coordinates of the labelled DOM node (verified on samples to match the 375 px screenshots).
- Training use: Supervised element localisation (Model B) for 5 classes: Name, Price, Main picture, Add to cart, Cart. The other 7 requested element types have no labels here.

```json
{
 "source": "https://zenodo.org/records/12605480 (local copy linked, not duplicated)",
 "licence": "CC BY-NC-SA 4.0 (NON-COMMERCIAL, share-alike: experiment-only models)",
 "files": 155103,
 "pages": 51701,
 "videos": 0,
 "screenshots": 0,
 "annotations": 252188,
 "pages_per_split": {
  "train": 36145,
  "test": 15556
 },
 "pages_per_market": {
  "AT": 1316,
  "DE": 16765,
  "FI": 5623,
  "GB": 11144,
  "NL": 132,
  "NO": 852,
  "SE": 4866,
  "US": 11003
 },
 "merchants_per_split": {
  "train": 6291,
  "test": 2757
 },
 "merchant_overlap_train_test": 0,
 "labels_available": [
  "Name",
  "Price",
  "Main picture",
  "Add to cart",
  "Cart"
 ],
 "label_counts": {
  "Cart": 49001,
  "Name": 51589,
  "Add to cart": 51588,
  "Price": 51593,
  "Main picture": 48417
 },
 "labels_per_page": {
  "0": 86,
  "1": 5,
  "2": 6,
  "3": 77,
  "4": 5915,
  "5": 45612
 },
 "boxes_visible_in_screenshot": {
  "Cart": 36434,
  "Name": 39554,
  "Add to cart": 39210,
  "Price": 39430,
  "Main picture": 32921
 },
 "pages_with_screenshot": 39793,
 "pages_with_all_5_visible": 29745,
 "box_problems": {
  "duplicate": 117,
  "empty box": 936
 },
 "label_source": "elements_metadata.json klarna-ai-label attributes (parse_annotations.py)",
 "page_types": {
  "null": 51692,
  "Product Page": 9
 },
 "missing_files": [],
 "missing_count": 0,
 "unreadable_metadata": [],
 "format": "per page: source.html (rendered DOM), page_metadata.json (url, market, labels present), elements_metadata.json (list of DOM nodes: tag, text, location{x,y}, size{width,height} in page px at 375 px viewport width; labelled nodes carry attributes['klarna-ai-label']).",
 "annotation_quality": "Analyst-labelled, 1 node per label per page. Boxes are page coordinates of the labelled DOM node (verified on samples to match the 375 px screenshots).",
 "training_use": "Supervised element localisation (Model B) for 5 classes: Name, Price, Main picture, Add to cart, Cart. The other 7 requested element types have no labels here."
}
```

## quick_commerce

- Source: https://huggingface.co/datasets/vvijwal/Quick_Commerce_Grocery_App_Screen_Recording_Dataset @ c80e364309
- Annotation quality: No annotations of any kind. Each video is treated as one recording session.
- Training use: Activity classification (Model C) and screen-state recognition only after human labelling; frames for visual recognition. Unlabelled, it supports frame extraction and transition analysis only.

```json
{
 "source": "https://huggingface.co/datasets/vvijwal/Quick_Commerce_Grocery_App_Screen_Recording_Dataset @ c80e364309",
 "licence": "CC BY 4.0 (commercial use allowed with attribution)",
 "files": 24,
 "videos": 23,
 "screenshots": 0,
 "annotations": 0,
 "non_video_files": [
  "README.md"
 ],
 "labels_available": [],
 "timestamps_available": false,
 "session_ids_available": false,
 "bytes": 1585327976,
 "total_duration_min": 98.4,
 "resolutions": {
  "384x864": 9,
  "382x850": 4,
  "384x848": 1,
  "392x850": 1,
  "380x850": 3,
  "380x848": 1,
  "576x1280": 1,
  "1080x2340": 3
 },
 "corrupted": [],
 "exact_duplicates": [
  [
   "sample_16.mp4",
   "sample_17.mp4"
  ]
 ],
 "annotation_quality": "No annotations of any kind. Each video is treated as one recording session.",
 "training_use": "Activity classification (Model C) and screen-state recognition only after human labelling; frames for visual recognition. Unlabelled, it supports frame extraction and transition analysis only."
}
```

## synerise

- Source: https://github.com/Synerise/recsys2025 (code, MIT) + challenge_dataset.tar.gz (data)
- Annotation quality: Real logged events with timestamps; product names and queries are only quantized embeddings (16 x uint8), prices are 100 quantile buckets. No text, no images, no screens.
- Training use: Structured event modelling only: next-event / funnel transition priors (view → cart → buy, cart → remove). Cannot train any visual model and must not be rendered into fake screens.

```json
{
 "source": "https://github.com/Synerise/recsys2025 (code, MIT) + challenge_dataset.tar.gz (data)",
 "licence": "CC BY-NC 4.0 (NON-COMMERCIAL: experiment-only models)",
 "files": 18,
 "videos": 0,
 "screenshots": 0,
 "annotations": 175637473,
 "event_counts": {
  "add_to_cart": 5674064,
  "page_visit": 156032014,
  "product_buy": 1775394,
  "remove_from_cart": 1937170,
  "search_query": 10218831
 },
 "tables": {
  "add_to_cart": {
   "rows": 5674064,
   "columns": {
    "client_id": "int64",
    "timestamp": "timestamp[ns]",
    "sku": "int64"
   },
   "bytes": 68855469,
   "time_range": [
    "2022-06-23 00:10:20",
    "2022-11-09 23:59:55"
   ],
   "distinct_clients": 1887989,
   "distinct_skus": 1178412,
   "null_cells": 0,
   "path": "input/add_to_cart.parquet"
  },
  "page_visit": {
   "rows": 156032014,
   "columns": {
    "client_id": "int64",
    "timestamp": "timestamp[ns]",
    "url": "int64"
   },
   "bytes": 1185946153,
   "time_range": [
    "2022-06-23 00:10:00",
    "2022-11-09 23:59:59"
   ],
   "path": "input/page_visit.parquet"
  },
  "product_buy": {
   "rows": 1775394,
   "columns": {
    "client_id": "int64",
    "timestamp": "timestamp[ns]",
    "sku": "int64"
   },
   "bytes": 22574514,
   "time_range": [
    "2022-06-23 00:12:15",
    "2022-11-09 23:59:35"
   ],
   "distinct_clients": 744980,
   "distinct_skus": 519606,
   "null_cells": 0,
   "path": "input/product_buy.parquet"
  },
  "remove_from_cart": {
   "rows": 1937170,
   "columns": {
    "client_id": "int64",
    "timestamp": "timestamp[ns]",
    "sku": "int64"
   },
   "bytes": 25307710,
   "time_range": [
    "2022-06-23 00:12:25",
    "2022-11-09 23:59:55"
   ],
   "distinct_clients": 552932,
   "distinct_skus": 650078,
   "null_cells": 0,
   "path": "input/remove_from_cart.parquet"
  },
  "search_query": {
   "rows": 10218831,
   "columns": {
    "client_id": "int64",
    "timestamp": "timestamp[ns]",
    "query": "string"
   },
   "bytes": 309926912,
   "time_range": [
    "2022-06-23 00:10:00",
    "2022-11-09 23:59:59"
   ],
   "distinct_clients": 1288493,
   "null_cells": 0,
   "path": "input/search_query.parquet"
  },
  "product_properties": {
   "rows": 1260365,
   "columns": {
    "sku": "int64",
    "category": "int64",
    "price": "int64",
    "name": "string"
   },
   "bytes": 56540932,
   "distinct_skus": 1260365,
   "null_cells": 0,
   "path": "product_properties.parquet"
  },
  "train_target": {
   "rows": 248059,
   "columns": {
    "client_id": "int64",
    "timestamp": "timestamp[ns]",
    "sku": "int64",
    "category": "int64",
    "price": "int64",
    "name": "string"
   },
   "bytes": 11546443,
   "time_range": [
    "2022-11-10 00:00:25",
    "2022-11-23 23:59:00"
   ],
   "distinct_clients": 118862,
   "distinct_skus": 109685,
   "null_cells": 0,
   "path": "target/train_target.parquet"
  },
  "validation_target": {
   "rows": 295025,
   "columns": {
    "client_id": "int64",
    "timestamp": "timestamp[ns]",
    "sku": "int64",
    "ca
```

## klarna_screenshots

- Source: https://zenodo.org/records/12605480 (local copy linked, not duplicated)
- Annotation quality: No labels of their own; labels come from the matching WTL page. Per the dataset card, screenshots exist only for pages that rendered correctly on mobile (manually reviewed).
- Training use: Images for Model B (paired with WTL boxes) and visual page-layout recognition.

```json
{
 "source": "https://zenodo.org/records/12605480 (local copy linked, not duplicated)",
 "licence": "CC BY-NC-SA 4.0 (NON-COMMERCIAL, share-alike: experiment-only models)",
 "files": 39793,
 "videos": 0,
 "screenshots": 39793,
 "annotations": 0,
 "file_names": {
  "first.png": 39793
 },
 "image_sizes": {
  "375x2000": 39793
 },
 "corrupted": [],
 "pages_with_screenshot": 39793,
 "screenshots_with_wtl_record": 39793,
 "exact_duplicate_groups": 26,
 "exact_duplicate_files": 28,
 "exact_duplicate_examples": [
  [
   "test/FI/kauppa.telia.fi/5014/first.png",
   "test/FI/kauppa.telia.fi/6688/first.png"
  ],
  [
   "test/GB/www.fitsperfect.eu/13019/first.png",
   "test/GB/www.fitsperfect.eu/5636/first.png"
  ],
  [
   "test/US/fugitivegame.com/11381/first.png",
   "train/US/fowers-games.myshopify.com/28333/first.png"
  ],
  [
   "train/DE/m.loberon.de/22855/first.png",
   "train/DE/m.loberon.de/23720/first.png"
  ],
  [
   "train/DE/www.dragonspice.de/19930/first.png",
   "train/DE/www.dragonspice.de/24970/first.png",
   "train/DE/www.dragonspice.de/9123/first.png"
  ],
  [
   "train/DE/www.gymcompany.de/12990/first.png",
   "train/DE/www.gymcompany.de/13284/first.png"
  ],
  [
   "train/DE/www.nia24.com/7756/first.png",
   "train/US/www.nia24.com/5415/first.png"
  ],
  [
   "train/DE/www.promondo.de/2905/first.png",
   "train/DE/www.promondo.de/668/first.png"
  ],
  [
   "train/FI/remarkable.com/24224/first.png",
   "train/FI/remarkable.com/27150/first.png"
  ],
  [
   "train/FI/www.l-m-r.se/31459/first.png",
   "train/FI/www.l-m-r.se/32212/first.png"
  ]
 ],
 "labels_available": [],
 "bytes": 9282846496,
 "annotation_quality": "No labels of their own; labels come from the matching WTL page. Per the dataset card, screenshots exist only for pages that rendered correctly on mobile (manually reviewed).",
 "training_use": "Images for Model B (paired with WTL boxes) and visual page-layout recognition."
}
```
