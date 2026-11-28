# shopping_assistant: ShopWise AI

**Understand your interests. Predict your needs. Plan your budget.**

ShopWise AI is a shopping-intelligence demo: a web app with a landing film (video, headlines and soundtrack), a shop, a customer dashboard
and admin analytics, plus a desktop app (macOS and Windows) that opens the website and can record shopping on other sites
from your screen, on your device, only when you start it. An **Ask ShopWise** chat on every page answers questions
from your own shopping data.

It also has a **screen-activity ML pipeline** (`shopwise/backend/ml/`): four datasets inspected and split without
leakage, a shopping-element detector (held-out mAP@0.5 0.67; reads product names 70% vs 31% for the existing
detector) and an event model trained and evaluated, a labelling tool in the app with AI suggestions
(**Admin → Label recordings**), and an opt-in way for customers to share shopping moments from screen recording as
future training data. See [shopwise/docs/ML.md](shopwise/docs/ML.md).

**Full documentation, set-up and troubleshooting: [shopwise/README.md](shopwise/README.md).**

## What's in this repository

| Path | What it is |
|---|---|
| [`shopwise/`](shopwise/) | The application: `frontend/` (Next.js 16), `backend/` (FastAPI + PostgreSQL), `desktop/` (Electron), `docs/`, `Makefile` |
| `flagsmith/` | Self-hosted [Flagsmith](https://github.com/Flagsmith/flagsmith) as a git submodule (pinned version), used for the A/B experiment |
| `kling_20261128_VIDEO_SHOPWISE_A_1601_0.mp4` | Source video for the landing film, with its soundtrack (re-encoded into `shopwise/frontend/public/media/`) |
| `shopwise/backend/ml/` | Screen-activity ML pipeline: dataset tools, labelling, training, evaluation, model registry ([docs/ML.md](shopwise/docs/ML.md)) |
| `shopwise/datasets/` | Dataset manifests, licences and reports (the raw data is downloaded or linked, never committed) |
| `shopping_trends.csv` | Kaggle "Customer Purchase Behavior" dataset (3,900 rows), kept for the planned ML work |
| `archive/` | Archived earlier project (ShipSafe AI); parts of its Flagsmith client are reused |

## Quick start

Needs Docker Desktop, Python 3.11+ and Node 20+.

```bash
git clone --recurse-submodules https://github.com/vuser02454/shopping_assistant.git
cd shopping_assistant                                     # already cloned? run: git submodule update --init
cd shopwise
make install && make db-up && make migrate && make seed   # first time (fill in backend/.env.local first, see the README)
make backend      # API → http://localhost:8300
make frontend     # web → http://localhost:3000
cd desktop && npm start                                    # optional: the desktop app
```

Pages: `/` landing film · `/shop` · `/me` (dashboard and Shopping activity) · `/dashboard` (screen activity) ·
`/admin` · `/admin/labels` (label screen recordings).

ML pipeline (optional, separate virtualenv, see [shopwise/docs/ML.md](shopwise/docs/ML.md)):

```bash
cd shopwise && make ml-install                              # backend/.venv-ml with pinned versions
cd backend && .venv-ml/bin/python -m ml.dataset.fetch_sources all && cd ..   # downloads; Klarna linked from ~/Downloads
make ml-drafts    # OCR + AI suggestions for every recording (never labels)
make ml-report    # annotation gate + consolidated report (datasets/reports/consolidated_report.md)
make ml-eval      # held-out detector evaluation + existing-vs-ML comparison
make ml-test      # ML pipeline tests (also run by make test when .venv-ml exists)
```

## Design

One black-and-white design system (Inter, Inter Tight, Instrument Serif) across the website and the desktop app, with
split black/white sections whose large headlines cross the boundary. Details in
[shopwise/README.md → Look and feel](shopwise/README.md#look-and-feel).
