# Final Acceptance Status — Prompt 5

## Status: Partially tested; full application acceptance is still pending

This project includes the Prompt 5 research harness, authenticated experiment API, frontend research pages, Docker/Compose definitions, deployment guidance, a GitHub Actions workflow, and reproducible synthetic outputs. The offline harness is verified locally. The complete API/database/frontend/cloud stack has **not** been fully tested in this authoring environment.

## Completed and verified locally

- [x] Deterministic synthetic data generation with recorded seed/configuration.
- [x] Static snapshot, independent full-catalogue reevaluation, and dependency-aware baselines.
- [x] Independent frozen-rule reference evaluator; unknown/ambiguous rules do not receive definitive labels.
- [x] Union and deduplication of schemes selected by multiple changed attributes.
- [x] T1 immutability acceptance check.
- [x] Controlled incomplete-dependency experiment with recall loss disclosed.
- [x] Metrics and comparable scheme-state/rule-evaluation counts generated from records.
- [x] Eleven standalone research-harness tests passed.
- [x] Synthetic income-threshold acceptance fixture passed: ₹3,20,000 → ₹2,40,000, condition `annual_income <= 300000`, status `NOT_ELIGIBLE` → `ELIGIBLE`.
- [x] Python source compilation check passed.
- [x] Two experiment runs and their full synthetic snapshots stored under `evaluation/reproducible_runs/`.
- [x] GitHub Actions CI workflow added for PostgreSQL-backed backend tests and frontend test/typecheck/build.

## Latest measured synthetic run

Configuration: seed 42, 3 synthetic profiles, 50 synthetic schemes, 3 events per profile, 9 events, one run.

| Metric | Complete dependency coverage | Incomplete coverage (about 50%) |
|---|---:|---:|
| Full scheme-state evaluations | 900 | 900 |
| Proposed scheme-state evaluations | 240 | 146 |
| Evaluation reduction | 73.33% | 83.78% |
| Affected-scheme precision | 1.000 | 1.000 |
| Affected-scheme recall | 1.000 | 0.608 |
| Transition recall | 1.000 | 0.630 |
| Events with incomplete dependency coverage | 0/9 | 9/9 |

These are synthetic harness results only. The incomplete-coverage result is **not** a successful optimization: it misses relevant schemes. Runtime measurements are machine-dependent and are not production latency claims. See `evaluation/reproducible_runs/verification_report.json` for the recorded result and snapshot hashes.

## Not verified here

- [ ] Full backend test suite and real Alembic migrations against PostgreSQL. The local environment lacks `pgserver` and the PostgreSQL Python driver.
- [ ] Full FastAPI import and endpoint integration. The local environment lacks the declared `langgraph` dependency.
- [ ] Frontend Vitest suite, TypeScript typecheck, and production build. Frontend package installation/build could not be completed in the offline authoring environment; the available `node_modules` are platform-mismatched.
- [ ] Docker Compose build/startup and persistent-volume backup/restore; Docker is unavailable here.
- [ ] Browser accessibility/responsive testing, live Ollama-unavailable behavior, HTTPS reverse proxy, and AWS deployment.
- [ ] A green GitHub Actions run. The workflow is committed but has not been executed by this environment.
- [ ] Real government eligibility decisions for 50 schemes. The experiment's 50 schemes are synthetic and must not be presented as the selected/verified real scheme set.

## Reproducible local commands

From the repository root, Python 3.11+:

```bash
python scripts/verify_prompt5.py
python -m compileall -q backend/app backend/migrations scripts
```

For full acceptance, install the backend with `python -m pip install -e ".[dev]"` from `backend/`, provide a reachable PostgreSQL test database or supported embedded `pgserver`, then run `python -m pytest -q`. From `frontend/`, run `npm ci`, `npm run typecheck`, `npm test`, and `npm run build`. With Docker installed and `.env` configured from `.env.example`, run `docker compose up --build -d` and verify `http://localhost:8080/api/health`.

Do not mark the project fully accepted until the unchecked database, frontend, deployment, and CI checks pass.


## Friend-test release candidate update — 1 November 2026

The canonical working copy is Archive A with a friend-test packaging pass. The latest focused offline sprint check is **196 passed, 1 database-dependent case deliberately deselected**. The check validates the selected-50 join (50/50), processed data (3,397 catalogue rows, 3,400 source rows, 4 candidate rule versions, 11 candidate conditions, 8 candidate dependencies), dataset validation (0 errors, 0 warnings), and Python compilation.

This update does not change the acceptance boundary above: full database/API/frontend/Docker/browser acceptance is still pending. The three pilot rule sets remain candidates; zero verified/approved real schemes are present. Use the repository-root `FRIEND_TEST_GUIDE.md` for the intended recipient test path.
