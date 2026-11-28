.PHONY: install db-up migrate seed flagsmith-up bootstrap fresh-experiment backend frontend traffic test test-live ml-install ml-test ml-drafts ml-report ml-eval

USERS ?= 400

install:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
	cd frontend && npm install

db-up:
	docker compose -f docker/docker-compose.yml -p shopwise up -d --wait

migrate:
	cd backend && .venv/bin/alembic upgrade head

seed:
	cd backend && .venv/bin/python -m scripts.seed

flagsmith-up:
	cd ../flagsmith && docker compose up -d

bootstrap:
	cd backend && .venv/bin/python -m scripts.bootstrap_flagsmith

fresh-experiment:
	cd backend && .venv/bin/python -m scripts.bootstrap_flagsmith --fresh

backend:
	cd backend && .venv/bin/uvicorn app.main:create_app --factory --port 8300 --reload --reload-dir app --reload-dir ml

frontend:
	cd frontend && npm run dev -- --port 3000

traffic:
	cd backend && .venv/bin/python -m scripts.simulate_traffic --users $(USERS)

test:
	cd backend && .venv/bin/python -m pytest -q
	cd frontend && npm test && npx tsc --noEmit -p . && npx eslint src
	@if [ -x backend/.venv-ml/bin/python ]; then $(MAKE) ml-test; else echo "ML tests skipped: run make ml-install"; fi

# ---- screen-activity ML pipeline (docs/ML.md); separate virtualenv backend/.venv-ml
ml-install:
	cd backend && python3 -m venv .venv-ml && .venv-ml/bin/pip install -q -r requirements-ml.txt

ml-test:
	cd backend && .venv-ml/bin/python -m pytest -q -p no:cacheprovider ml/tests

ml-drafts:   # OCR of recordings that lack it, then AI suggestions for every recording (never labels)
	cd backend && .venv-ml/bin/python -m ml.annotation.ocr_frames --missing && .venv-ml/bin/python -m ml.annotation.ai_draft --all
	cd backend && PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.annotation.detector_names --all

ml-report:   # annotation-quality gate + consolidated report + exchange-format exports
	cd backend && .venv-ml/bin/python -m ml.annotation.quality && .venv-ml/bin/python -m ml.annotation.consolidated_report
	cd backend && .venv-ml/bin/python -m ml.annotation.exchange export

ml-eval:     # held-out element-detector evaluation + existing-vs-ML extraction comparison
	cd backend && PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.evaluation.evaluate detector --version v1
	cd backend && PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.evaluation.evaluate extraction --version v1 --pages 300

test-live:
	cd backend && .venv/bin/python -m pytest -m live -q
