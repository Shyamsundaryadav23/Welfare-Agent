#!/usr/bin/env bash
# Run every automated check. Requires: backend venv + frontend deps installed, DATABASE_URL reachable
# (or just the dev extras installed: backend tests start an embedded PostgreSQL via pgserver).
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== backend tests";  (cd backend && . .venv/bin/activate && python -m pytest -q)
echo "== dataset validation"; (cd backend && . .venv/bin/activate && python -m app.cli validate-data)
echo "== frontend typecheck/tests/build"
(cd frontend && npm run typecheck && npm test && npm run build)
echo "ALL CHECKS PASSED"
