# Release Candidate Notes

**Project:** Agentic Temporal Reasoning for Government Welfare Scheme Eligibility  
**Release candidate:** First-time onboarding and citizen journey pass, 2 November 2026  
**Canonical base:** Archive A (`agentic-temporal-welfare-llm.zip`)

## Included in this handoff

- React + TypeScript frontend.
- FastAPI backend and PostgreSQL 16 persistence; Docker Compose is retained for later deployment.
- LangGraph-based orchestration and optional Ollama/OpenAI-compatible event interpretation.
- Deterministic eligibility rule engine with condition/group traces and three-valued outcomes.
- Temporal citizen-state history, event proposal/confirmation and T1/T2 processing.
- Dependency-aware scheme selection with coverage disclosure.
- MyScheme catalogue ingestion and selected-50 research cohort.
- Three candidate rule pilots (PMJJBY, PMSBY, APY; APY has two effective-date versions).
- Synthetic demo fixtures and a deterministic research harness.
- Offline sprint-check script and native local bootstrap helper; Docker bootstrap helper is retained for later.
- Public introduction and three-step first-time citizen onboarding (account, core profile, optional additional circumstances).
- Registration gathers the starting profile before invoking the existing account + initial-state transaction; the initial state is T1.
- Citizen overview now explains the full lifecycle from first profile to future changes.
- The global “Report a change” header action is demoted to the profile/account and overview contexts.
- Citizen-facing report-change page explains when natural-language entry is unavailable because the optional model is not enabled.
- `FIRST_TIME_USER_JOURNEY.md` and `LLM_INTEGRATION_STATUS.md` explain the end-user lifecycle and the actual AI integration boundary.

## Safety and research boundaries

- Candidate catalogue text is not an approved rule.
- A real-scheme decision is authoritative only when a rule, its conditions, source passage and matching dependency edges have all been reviewed/approved.
- Pilot rules are shipped as CANDIDATE. Supporting passages are intentionally blank so a reviewer cannot mistake an author paraphrase for an official quotation.
- The 50 selected schemes are a research subset within a larger source catalogue. They are not 50 fully modelled or verified schemes.
- Synthetic demo schemes and their thresholds are fictional. They exist only to demonstrate the software workflow.
- LLM output is not the eligibility authority. The deterministic rule engine decides; missing facts remain UNKNOWN.

## Verification performed in this authoring workspace

- `python scripts/run_sprint_checks.py`: 196 passed, 1 database-dependent test deliberately deselected.
- Selected-50 cohort join: 50/50.
- Processed candidate dataset validation: 0 errors, 0 warnings.
- Python compilation: passed.
- Project ZIP archive integrity: checked.

## Not verified in this workspace

- Docker image build or `docker compose up` (Docker unavailable here).
- PostgreSQL migrations and full database-backed backend suite.
- Frontend `npm ci`, Vitest, typecheck and production build for this RC3 change (npm registry dependencies were not fully available in the authoring workspace; do not treat these UI changes as build-verified yet).
- Browser interaction, accessibility and responsive testing.
- Live Ollama model generation.
- Real-scheme rule approval or eligibility decisions.

This is an **onboarding UX release candidate**, not a claim of production readiness. Run it on the target PC with Node.js >=22.22.2, execute the frontend tests/build, then test registration with a new synthetic email before reusing existing demo accounts. The tester should use `FRIEND_TEST_GUIDE.md` and return the bug report records before the next code freeze.


## Quick test path

For a first-time tester, follow [`LOCAL_SETUP_VSCODE.md`](LOCAL_SETUP_VSCODE.md). The first-run path uses native PostgreSQL 16, Python 3.11 and Node.js directly from VS Code; it does not require Docker. Keep `LLM_PROVIDER=disabled` for the first acceptance pass. Docker Compose is a later packaging step.

## Current release boundaries

- This is a **friend-test release candidate**, not a final production release.
- Selected 50 records are integrated into the catalogue; only three have candidate pilot rule data and none is approved.
- The synthetic demo fixtures are intentionally fictional and must not be described as official scheme rules.
- Native PostgreSQL migration/import, browser acceptance and live LLM generation have not been verified in this authoring environment. Docker deployment is postponed.

## First-time citizen flow and LLM status

The first screen is now a public introduction with sign-in and create-profile actions. A new citizen creates account credentials, enters core circumstances, optionally shares additional attributes, and acknowledges the self-reported/informational nature of the prototype. The backend's existing registration transaction creates the citizen and the initial T1 state, then runs the available baseline assessments. Later updates remain a separate event/confirmation workflow.

LLM integration is implemented in the repository but remains disabled by default (`LLM_PROVIDER=disabled`). Automated provider tests use mocked/scripted models and a stub server; no live model quality or full browser-to-live-Ollama flow has been proven. See `LLM_INTEGRATION_STATUS.md` before enabling a provider.

## RC6 implementation update — 2 November 2026

- Added a bounded official-source URL fetch and indexing command: `python -m app.cli fetch-source-documents --scheme MYS-apy`.
- The command only fetches HTTPS URLs already stored for the scheme and only from recognised government/regulator hosts. It rejects redirects, unsupported media and files above 5 MB. It never marks a source verified or approves a rule.
- Added five unit tests for source-fetch safety and wired them into `scripts/run_sprint_checks.py`.
- Recorded the two larger 50-profile / 1,500-event synthetic comparison runs in `evaluation/research_experiment_log_2026-11-02.md`.
- Offline verification: **202 passed, 1 database-dependent test deliberately deselected**; dataset validation and Python compilation passed.
- Still unverified in this workspace: database-backed API tests, live source fetching against the user's DB, live Ollama end-to-end quality, frontend install/tests/build and browser QA. See `RC6_IMPLEMENTATION_STATUS.md`.


## RAG Quality & UX patch merge addendum — 2 November 2026

The user-supplied `RC6_RAG_Quality_UX_Patch.zip` is merged into this build. It improves lexical retrieval relevance by excluding scheme-name terms from the content evidence gate, adds a conservative answer-to-citation wording-overlap guard, and groups/collapses citizen supporting sources. It does not change schema or stored data and does not require migration or re-indexing. Original patch ZIP and notes are preserved in `handover/`.

Additional local authoring checks after merge: `scripts/run_sprint_checks.py` = 202 passed / 1 deselected; `tests/test_chat_units.py` = 51 passed; Python compilation passed. Full DB-backed RAG tests and full frontend Vitest/typecheck/build remain pending. The user's earlier Windows Vitest output reported nine unhandled worker-start errors; investigate this on the supported Node version.
