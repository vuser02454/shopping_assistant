# Annotation worklist: recording frames where the detector fires

Source: the 22 Quick Commerce recordings (cached OCR). The current detector produces a record on 452 frames. These are
collapsed into **258 episodes**: consecutive frames (gap ≤ 4) in the same group with similar screen text. Label one
`review_frame` per episode; the label applies to the episode's whole frame range.

Work from `episodes.csv` (sorted by priority; the blank columns on the right are for you) or open each `review_frame` in
Admin → Label recordings (`/admin/labels`). The `entities` column takes semantic roles, for example
`Amul Taaza Toned Milk=CART_PRODUCT; Buy Again=NAVIGATION_ELEMENT`. It matches the `entities` field the annotation
schema now accepts (`backend/ml/annotation/schema.py`).

| Priority | Group | Frames | Episodes | Question |
|---|---|---|---|---|
| 1 | `G2_purchase_cue_on_screen` | 8 | 7 | Was an order actually placed? If yes, which items? If not, what screen is it (e.g. a cart showing policy text)? |
| 1 | `G3_checkout` | 27 | 19 | A checkout step? Which items are in the order? |
| 1 | `G4_cart_change` | 37 | 24 | Did the customer add, remove or wishlist an item here, and which one? |
| 2 | `G5_product_page_name_changed_by_fix` | 108 | 53 | Which product is this page about (or none)? Is the old name, the new name or neither right? |
| 3 | `G6_product_page_title_found` | 133 | 60 | Is the named product the page's product? Give the correct name and price if not. |
| 3 | `G7_no_clear_product_listing_or_home` | 48 | 37 | A home, category or search screen with no single product? Or a product page whose title was missed (give it)? |
| 4 | `G1_sensitive_skipped` | 91 | 58 | Is this really a payment, OTP or password screen? (If not, the privacy guard is too broad, e.g. price rows read as card numbers.) |

- Priority 1 touches money or cart state (false purchases, wrong cart items).
- Priority 2 settles the before/after disagreements of the latest fix. I could only judge these by eye.
- Priority 3 measures name quality on product pages.
- Priority 4 checks that the privacy guard is not skipping ordinary screens.

The groups come from the detector's own output plus simple text checks. They sort the work; they don't judge it.
`G6` ("title found") still contains non-titles such as "Open Box Verification". Your labels are the ground truth.
