# Stage 2 report

## Verified (actually executed)
| Check | Result |
|---|---|
| Backend tests (real PostgreSQL 16 via embedded `pgserver`, real Alembic migrations) | **314 passed** = Stage 1 areas 60 (auth/authz 20, immutability 7, schemes API 8, CSV pipeline 25) + Stage 2 254 (conditions 52, evaluator 53, state schema 42, state service 12, dependencies 13, transitions 29, explanation 23, engine API 30) |
| Mutation check: 9 injected engine bugs (AND/OR logic, authority gating, UNKNOWN→NEWLY mapping, `between` bounds, missing-value pass, old-value check, version selection, unapproved dependencies) | **9/9 detected** |
| Migration `0002` on a database holding real Stage-1 data (4 flat rules → 4 explicit AND groups, types/units inferred) | OK; downgrade → upgrade round trip OK; `alembic check` no drift |
| Fresh DB from migrations + real 3,397-scheme import + demo seed + live HTTP run of the controlled example | OK: T1 fails / T2 passes, `NEWLY_ELIGIBLE`, explanation text as specified, 0.16 s with 3,404 schemes loaded |
| Dataset validation (`validate-data`) | 0 errors |
| Frontend typecheck, 18 Vitest tests, production build | OK |

## Controlled example (spec §7)
T1 income ₹3,20,000 / T2 ₹2,40,000 / rule `income <= ₹3,00,000`: T1 fails, T2 passes (tested at engine, DB-pipeline and HTTP level).
`NEWLY_ELIGIBLE` only when the other mandatory condition (age ≥ 18) also holds; with age 16 → `REMAINED_NOT_ELIGIBLE`; with age unrecorded → `BECAME_UNKNOWN`;
income already fine and age later recorded → `RESOLVED_TO_ELIGIBLE` (explicitly *not* `NEWLY_ELIGIBLE`).

## Not verified / not done
* **Docker Compose** still never executed (no Docker here); **no real-browser rendering** check; PowerShell commands unexecuted (as in Stage 1).
* No UI to submit events; no load/concurrency stress test beyond the row-lock + stale-proposal logic (covered by unit tests, not by parallel clients).
* Mutation check was a one-off script (`/tmp`), not part of the repo.

## Real-data status (unchanged and important)
0 verified real schemes, **0 real structured rules**. Real catalogue records therefore always evaluate to `UNKNOWN`/`NO_RULE`, and dependency coverage reports
`exhaustive: false` (3,398 of 3,404 schemes unassessable). All eligibility results shown in demos come from 7 **fictional** schemes with invented thresholds.

## Design decisions worth reviewing
* Final status requires an *approved* rule and *approved* conditions; otherwise `UNKNOWN` with a `provisional_status`.
* Any applicable `conflicting` rule version forces `UNKNOWN` even if an approved version exists (conservative).
* `as_of` = state effective date; T1 and T2 may be evaluated under different rule versions.
* Pipeline runs after the event/state commit; failures are recorded, not rolled back.
* `EligibilityResult.INELIGIBLE` was renamed `NOT_ELIGIBLE` (migrated); operator `exists` was removed and `contains` added to match the spec.
* A latent ORM issue (deleting a `Scheme` nulling child FKs) was found by a test and fixed with `passive_deletes`.

## Known issues
Scheme→scheme prerequisites not propagated; attribute vocabulary/transition edges are a modelling contract not legal definitions; citizen self-reports are trusted after confirmation;
login rate limiting and httpOnly-cookie auth still pending; stale-bytecode caveat if running mutation scripts that preserve file sizes within one second.

## Run
`docker compose up -d db` → `cd backend && alembic upgrade head && python -m app.cli import-data && uvicorn app.main:app --port 8000` → `cd frontend && npm run dev`.
