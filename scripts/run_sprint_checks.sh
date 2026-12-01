#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

printf '\n[1/4] Rebuild and validate selected 50 cohort + candidate pilots\n'
python scripts/prepare_selected_cohort.py

printf '\n[2/4] Validate processed dataset\n'
(cd backend && python -m app.cli validate-data)

printf '\n[3/4] Compile backend and scripts\n'
python -m compileall -q backend/app backend/migrations scripts

printf '\n[4/4] Run fast deterministic unit suite\n'
(cd backend && PYTHONPATH=. pytest --noconftest --no-cov -q \
  tests/test_dependency_scope.py \
  tests/test_transition_scope.py \
  tests/test_temporal_schemas.py \
  tests/test_derived_temporal_attributes.py \
  tests/test_pilot_rule_dataset.py \
  tests/test_engine_conditions.py \
  tests/test_engine_evaluator.py \
  tests/test_state_schema.py \
  tests/test_csv_pipeline.py \
  -k 'not import_is_idempotent_and_preserves_review_state')

printf '\nAll offline sprint checks passed. Run PostgreSQL/API integration tests separately.\n'
