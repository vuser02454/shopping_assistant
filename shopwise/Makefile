.PHONY: install db-up migrate seed flagsmith-up bootstrap fresh-experiment backend frontend traffic test test-live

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

test-live:
	cd backend && .venv/bin/python -m pytest -m live -q
