# Prompt 5 implementation and verification report

## Scope and honesty statement

This stage adds a reproducible **synthetic research harness**, a frozen-rule reference evaluator, three baselines, measured metric records, an acceptance fixture, production container definitions, security/deployment guidance, and additional tests. The experiment harness is intentionally separate from the PostgreSQL application API; its generated rules are synthetic and do not claim to represent verified real government rules. The local smoke experiment does not prove the production DB-backed end-to-end flow has passed.

## Baselines

- **Static eligibility:** evaluates every synthetic catalogue rule for the current snapshot; no transition classification.
- **Full reevaluation:** independently evaluates every frozen rule for both T1 and T2 on every event. It never calls dependency selection.
- **Dependency-aware temporal:** selects the union of approved dependency records for changed attributes (deduplicated by scheme), then independently evaluates selected rules for both T1 and T2.
- The reference evaluator is separate from the proposed evaluator implementation. The reference affected-scheme set is independently computed from the frozen rule conditions, not from the dependency table.
- Only approved, unambiguous rules with complete inputs produce definitive labels. `UNKNOWN` is not counted as eligible or ineligible.
- The harness can remove dependency records using `--dependency-coverage` to expose the precision/recall trade-off. An apparent evaluation reduction is not a successful optimization when recall/coverage is incomplete.

## Reproduce the recorded small experiments

From repository root, with Python 3.11+:

```bash
python scripts/run_research_experiment.py --seed 42 --profiles 3 --schemes 50 --events-per-profile 3 --dependency-coverage 1.0 --output evaluation/experiment_complete_coverage
python scripts/run_research_experiment.py --seed 42 --profiles 3 --schemes 50 --events-per-profile 3 --dependency-coverage 0.5 --output evaluation/experiment_incomplete_coverage
python scripts/run_acceptance_demo.py
```

Outputs include `experiment_results.json`, `event_records.csv`, `dataset_snapshot.json` (with a SHA-256 rule/dependency snapshot hash), and `synthetic_dataset_snapshot.json` (the full synthetic profiles, events, rules, and dependency snapshot); the acceptance output is `evaluation/acceptance_demo.json`. Increase `--profiles`, `--schemes`, `--events-per-profile`, or `--runs` for larger runs. Repeating a seed/config gives the same generated profiles, events, and rules; wall-clock timings naturally vary. All generated profiles are synthetic.

## Smoke-run results (measured, not hardcoded)

Configuration: seed 42, 3 synthetic profiles, 50 synthetic schemes, 3 events/profile, 9 events total, one run. This is a small correctness smoke test, not a statistically meaningful benchmark.

With all generated dependencies retained, the recorded run evaluated 900 scheme-state pairs in full reevaluation and 240 in dependency-aware reevaluation (73.33% fewer). Affected-scheme precision/recall/F1 and definitive transition precision/recall/F1 were 1.0 for this controlled fixture. Mock event interpretation exact-match accuracy was 1.0; explanation evidence consistency was 1.0. The latest recorded run measured mean full reevaluation at 0.0623 ms/event and mean selected reevaluation at 0.0111 ms/event on the authoring machine; these are machine-dependent microbenchmarks and not production latency claims. The exact run outputs and dataset snapshots are committed under `evaluation/reproducible_runs/`.

With only about half of dependency records retained, the run reported 83.78% fewer scheme-state evaluations but affected-scheme recall about 0.608, transition recall about 0.630, and incomplete dependency coverage for all 9 events. This is intentionally **not** evidence of a valid optimization; it demonstrates why coverage and recall must be reported alongside reduction.

Metric definitions and zero-denominator behavior are included in the JSON output. Event interpretation is a deterministic regex parser baseline, not a live LLM result. Explanation correctness checks evidence/rule-version consistency, not the quality of prose.

## Acceptance fixture

`python scripts/run_acceptance_demo.py` checks the synthetic approved condition `annual_income <= 300000` for T1 income ₹3,20,000 and T2 income ₹2,40,000. It asserts T1 remains unchanged and the rule changes from `NOT_ELIGIBLE` to `ELIGIBLE` after a simulated validation and confirmation. Evidence is explicitly marked synthetic. This is a unit-style acceptance fixture, not a claim that a real catalogue scheme was verified or that the full web/API/database workflow passed.

## Security and privacy review checklist

- Passwords are hashed with Argon2; JWT expiry is configured by `ACCESS_TOKEN_EXPIRE_MINUTES`; the application rejects short/missing `SECRET_KEY` values.
- API role checks and citizen ownership checks are enforced by backend dependencies; see `backend/tests/test_authorization.py` and `backend/tests/test_health_and_auth.py`.
- Pydantic request schemas validate incoming API payloads; SQL access uses SQLAlchemy expressions/parameters.
- CORS is an explicit allowlist via `CORS_ORIGINS`; production reverse proxy should terminate HTTPS.
- Compose exposes PostgreSQL only on loopback port 5433; the API is internal to the Compose network and frontend is bound to loopback port 8080 by default.
- `.env` is ignored by Git and intentionally excluded from the deliverable ZIP. Use `.env.example` as a template; never commit secrets.
- Do not put real citizen data into the synthetic experiment harness. Avoid Aadhaar or other unnecessary identifiers.
- Remaining hardening: rate limiting/lockout, moving JWT from `sessionStorage` to secure HttpOnly cookies, security headers/CSP tuning, automated secret scanning, and a dedicated production secret manager are not implemented by this stage.

## Local Docker deployment

1. Copy `.env.example` to `.env`; set a URL-safe `POSTGRES_PASSWORD` and a random `SECRET_KEY` of at least 32 characters.
2. Run `docker compose up --build -d`.
3. Check `docker compose ps` and `docker compose logs --tail=100 api web db`.
4. Open `http://localhost:8080`; backend readiness is `http://localhost:8080/api/health` (through Nginx). The database port is bound to `127.0.0.1:5433` only.
5. The API container applies `alembic upgrade head` before Uvicorn starts. Development API docs remain available when running the backend with `ENVIRONMENT=development` at `http://localhost:8000/docs`; production configuration disables docs in FastAPI.

### Backup and restore

Create a logical backup (run from repository root; use a protected location for the output):

```bash
docker compose exec -T db pg_dump -U welfare -d welfare --format=custom > welfare-backup.dump
```

Restore into a clean target database after confirming the target and backup are correct:

```bash
docker compose exec -T db createdb -U welfare welfare_restore
cat welfare-backup.dump | docker compose exec -T db pg_restore -U welfare -d welfare_restore --clean --if-exists
```

Do not overwrite the live database as a first restore test. Test restore and migrations in a staging environment and encrypt backups at rest.

For a host-run backend, set `DATABASE_URL` to `postgresql+psycopg://welfare:<URL_SAFE_PASSWORD>@localhost:5433/welfare`, then from `backend/` run `alembic upgrade head` and `uvicorn app.main:app --reload --port 8000`. For a host-run frontend, from `frontend/` run `npm ci`, `npm test`, `npm run typecheck`, and `npm run build`.

## AWS EC2 / S3 guidance

- For EC2, restrict inbound security group rules to HTTPS (443) from intended clients; do not expose PostgreSQL 5432/5433 publicly. Use an HTTPS reverse proxy (for example Nginx + managed certificate), persistent encrypted storage, automated backups, and a secrets manager or protected environment injection. Keep the DB on a private network.
- Build and run Compose only after staging validation; use a pinned image digest for production, not an unpinned tag. Configure log rotation, OS patching, backup restore drills, and health monitoring.
- S3 static hosting is optional. Since the app uses client-side routes and a relative `/api` path, configure the S3/CloudFront origin fallback to `index.html` and route `/api/*` to the HTTPS API origin. Do not put secrets in frontend build variables. S3 website endpoints alone do not provide HTTPS; prefer CloudFront with TLS.
- Cloud deployment was not executed or verified as part of this work.

## Test status and remaining gaps

Eleven offline research-harness tests pass. They cover deterministic seed reproducibility, the income threshold transition, immutable T1, unknown handling for unapproved/ambiguous/incomplete rules, multi-attribute dependency union and deduplication, comparable two-snapshot evaluation counts, zero-denominator metric behavior, and dependency-coverage recall disclosure. `python scripts/verify_prompt5.py` reruns these tests, the acceptance fixture, and both coverage experiments, then writes `evaluation/reproducible_runs/verification_report.json`. The repository also contains API/auth, engine, RAG, and frontend tests. The research experiment is now available through authenticated researcher/admin API endpoints and the frontend Research Experiments/Metrics/Exports pages; metrics are persisted in the existing experiment tables. In this authoring environment, the 11 standalone research-harness tests pass. The full backend test suite could not start because the optional `pgserver` test dependency is missing; importing the whole API app is blocked by the missing `langgraph` dependency. Frontend test/typecheck/build could not be run because `npm ci` timed out and the available Node v22.16 is below some locked package engine requirements. Docker/Compose and PostgreSQL client tools are not installed here, so migration/deployment verification remains outstanding. The complete backend suite, real database migrations, frontend tests/build, Docker build, browser accessibility, Ollama outage, and production deployment must be run in the target environment before claiming full acceptance. See README for exact commands.


## CI verification

A GitHub Actions workflow is provided at `.github/workflows/ci.yml`. It starts PostgreSQL 16 for the backend suite, applies the real Alembic migrations through the test fixture, runs the Prompt 5 offline verification harness, then installs frontend dependencies and runs frontend type checking, tests, and production build. The workflow has been authored but not executed by this local environment; a green CI run is still required for full acceptance.
