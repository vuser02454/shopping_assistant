# Dataset compatibility

Generated 2026-11-27T23:55:34+00:00.

| | Quick Commerce videos | Synerise events | Klarna WTL | Klarna screenshots |
|---|---|---|---|---|
| Modality | mobile screen video | event logs (IDs, embeddings) | DOM + boxes | page images (375 px wide) |
| Ground-truth labels | none | event types | 5 element boxes | via WTL |
| Licence | CC BY 4.0 | CC BY-NC 4.0 | CC BY-NC-SA 4.0 | CC BY-NC-SA 4.0 |
| Commercial production use | yes (attribution) | no | no | no |

**Combine:** Klarna WTL + Klarna screenshots (same folder structure, same pages; boxes are in screenshot pixels).
This pair trains the element detector (Model B).

**Keep separate:**
* Synerise is structured events with anonymised IDs and no screens. It can only give event-transition priors; it is
  never converted into images and never mixed into a visual training set.
* Quick Commerce videos are unlabelled. Their frames are not merged with Klarna for supervised training until a human
  labels them; their UI (Indian quick-commerce apps) also differs from Klarna's 2018-19 European/US product pages,
  so they are kept as a separate domain and used to test how well a Klarna-trained detector transfers.

**Licensing consequence:** ShopWise may become commercial, so every model trained on Klarna or Synerise is
registered as `non-commercial / experiment-only` and cannot be promoted to production.
