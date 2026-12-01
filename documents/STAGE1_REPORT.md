> **Historical implementation-stage report.** This report records checks from an earlier project snapshot and is retained for development history. Its fixture counts and test totals are not the current release-candidate status. For current facts, use `../RELEASE_CANDIDATE_NOTES.md`, `../FRIEND_TEST_GUIDE.md`, and `SPRINT_STATE_2026-11-01.md`. The current demo fixture set contains seven fictional `[SYNTHETIC]` schemes; current fast offline verification is 196 passed, 1 deliberately deselected.

# Stage 1 report

## Verified (actually executed)
| Check | Result |
|---|---|
| Backend tests (pytest, real PostgreSQL 16 via embedded `pgserver`, real Alembic migration) | **54 passed** |
| Same, from a fresh `git clone` + new venv | 54 passed |
| Alembic upgrade → downgrade → upgrade; `alembic check` (no model drift) | OK |
| DB rejects UPDATE/DELETE on `citizen_states` / `citizen_events` | verified (trigger) |
| Dataset: 3,400 raw → 3,397 candidates; validator 0 errors; DB import idempotent (3,401 rows incl. 4 synthetic) | OK |
| Live API over HTTP (uvicorn): health, login, 401/403/404 behaviour, CORS allow/deny, role-scoped lists | OK |
| Frontend: typecheck, 16 Vitest tests, production build (also from clean `npm ci`) | OK |
| Vite dev proxy → API (login, schemes, citizens) | OK |
| Missing `SECRET_KEY` aborts startup with a clear message | OK |

## NOT verified
* **`docker-compose.yml`**: YAML parses, but Docker is unavailable here, so the container, health check and volume were never run.
* **Real-browser rendering**: no headless browser could be installed. UI is covered by jsdom component tests only; layout/appearance is unseen.
* **PowerShell commands** (README, `check_all.ps1`) were written but not run (Linux sandbox).
* Tests ran on embedded PostgreSQL 16.2, not the `pgvector/pgvector:pg16` image; pgvector is not used yet.

## Data facts
541 Central + 2,856 State candidates; **0 verified/approved real schemes**, 0 real structured rules (so every real scheme would evaluate UNKNOWN). 4 fictional `[SYNTHETIC]` fixtures exist in demo mode only.

## Known issues / deferred
No login rate-limit/lockout; JWT in `sessionStorage`; no HTTP endpoints for writing states/events (service layer exists); `state` of State schemes unidentified; source URLs derived from slug, unchecked; raw-data licensing to be confirmed; React Flow, LangGraph, Ollama, Sentence-Transformers, pgvector deliberately not installed; main JS chunk 553 kB (175 kB gzip); TypeScript 7 / Vite 8 / Vitest 5 are very new releases (pinned by lockfile).

## Run
`docker compose up -d db` → `cd backend && alembic upgrade head && uvicorn app.main:app --port 8000` → `cd frontend && npm run dev` (full steps in README).
