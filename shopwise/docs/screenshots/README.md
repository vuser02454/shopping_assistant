# Screenshots

Real screenshots of the running app, taken on 29 November 2026 with the **seeded demo account "Asha (demo)"**. That
account's purchase history is seed data, not a real customer. Captured at 1440×900 with Playwright against the local
frontend and backend.

| File | Shows | Notes |
|---|---|---|
| `01-landing.png` | Landing film (light theme) | First frame of the video |
| `02-personal-catalogue.png` | Shop → *Your catalogue*, built from Asha's confirmed purchases | Seed data |
| `03-product-intelligence.png` | Product intelligence for a catalogue product | Seed data |
| `04-variant-a-dashboard.png` | Experiment 2 **Variant A**: dashboard without spending views, with Favourites | Forced with `BUDGET_EXPERIMENT_FORCE=shopping` (QA override, no enrolment) |
| `05-variant-b-budget.png` | Experiment 2 **Variant B**: Budget tab | Not enrolled = full experience (B) |
| `06-variant-b-year-to-date.png` | Variant B: year to date | Seed data |
| `07-variant-b-budget-dark.png` | Budget tab, dark theme | |
| `08-admin-experiment-1.png` | Admin: experiment 1 results from Flagsmith | **Simulated shoppers** (`make traffic`): demonstrates the pipeline, not real-customer impact |
| `09-admin-experiment-2.png` | Admin: experiment 2 panel | Created, not started: no results |

## Still to add (need a person and a real environment)

| Suggested file | What | Why it isn't here |
|---|---|---|
| `10-desktop-recording.png` | The desktop sidebar saving an add-to-cart on a real shopping site | Needs the desktop app with macOS Screen Recording permission and a live shop |
| `11-confirmation-card.png` | A pending purchase waiting for confirmation | Same |
| `12-flagsmith-experiment.png` | The Flagsmith dashboard: experiment configuration and metrics | Needs a Flagsmith login |

Don't add mock-ups or edited images as if they were real results.
