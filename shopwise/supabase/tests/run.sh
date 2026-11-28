#!/usr/bin/env bash
# Tests the Supabase migration on a throwaway local database (the ShopWise Docker Postgres on :5434):
# auth stub → ShopWise schema (Alembic) + seed → migration → migration again (idempotent) → tests.
# Usage: shopwise/supabase/tests/run.sh   (needs `make db-up`; drops and recreates shopwise_supabase_test)
set -euo pipefail
cd "$(dirname "$0")/../.."
DB=shopwise_supabase_test
export PGHOST=localhost PGPORT=5434 PGUSER=shopwise PGPASSWORD=shopwise
psql -q -d shopwise -c "drop database if exists $DB" -c "create database $DB"
psql -q -v ON_ERROR_STOP=1 -d $DB -f supabase/tests/auth_stub.sql
export DATABASE_URL="postgresql+psycopg://shopwise:shopwise@localhost:5434/$DB"
(cd backend && .venv/bin/alembic upgrade head >/dev/null && .venv/bin/python -m scripts.seed >/dev/null)
export PGOPTIONS='-c client_min_messages=warning'   # hide "already exists, skipping" notices, keep errors
psql -q -v ON_ERROR_STOP=1 -d $DB -f supabase/migrations/20261128120000_accounts_privacy.sql
psql -q -v ON_ERROR_STOP=1 -d $DB -f supabase/migrations/20261128120000_accounts_privacy.sql   # re-run is safe
psql -q -v ON_ERROR_STOP=1 -d $DB -f supabase/migrations/20261128130000_screen_activity.sql
psql -q -v ON_ERROR_STOP=1 -d $DB -f supabase/migrations/20261128130000_screen_activity.sql   # re-run is safe
psql -q -v ON_ERROR_STOP=1 -d $DB -f supabase/migrations/20261128140000_screen_ml_samples.sql
psql -q -v ON_ERROR_STOP=1 -d $DB -f supabase/migrations/20261128140000_screen_ml_samples.sql   # re-run is safe
unset PGOPTIONS
psql -v ON_ERROR_STOP=1 -d $DB -f supabase/tests/rls_test.sql 2>&1 | sed -n 's/.*NOTICE:  //p; /ERROR/p; /ALL CHECKS PASSED/p'
test "${PIPESTATUS[0]}" = 0   # fail the script if any check failed
psql -q -d shopwise -c "drop database $DB"
