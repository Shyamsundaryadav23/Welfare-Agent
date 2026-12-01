# Agentic Temporal Reasoning for Government Welfare Scheme Eligibility

An **explainable temporal decision-support research prototype with a bounded, general-purpose Scheme Assistant**. It maintains a citizen's history of circumstances, interprets changes, finds affected schemes through explicit dependencies, re-evaluates them with a deterministic rule engine, detects eligibility transitions and answers welfare-domain questions with evidence. The assistant routes requests to the profile, discovery, deterministic eligibility, scheme knowledge, comparison, history or temporal-change capability. It is not an unrestricted chatbot or a replacement for government decisions.

> **RC6 Universal Scheme Assistant enhancement (5 Nov 2026):** the bounded Query Intelligence layer now resolves all 200 demo prompts to the expected selected scheme, keeps named-scheme questions out of broad discovery routing, and uses evidence-validated natural-language synthesis for populated candidate catalogue fields when indexed RAG is absent or incomplete. Read-only offline checks: 326 passed, 3 skipped, 1 DB-mutating test deselected; 200/200 prompt routes and 50/50 alias/record coverage. Full LLM execution for catalogue synthesis, PostgreSQL integration, frontend typecheck/Vitest/build and Docker/Compose still need target-machine verification. **No real-scheme pilot rule is approved yet; candidate and synthetic results are not verified government eligibility decisions.**
> Docs: [`STAGE3_AGENTS_RAG.md`](documents/STAGE3_AGENTS_RAG.md) · [`STAGE2_ENGINE.md`](documents/STAGE2_ENGINE.md) ·
> reports [`STAGE3_REPORT.md`](documents/STAGE3_REPORT.md), [`STAGE2_REPORT.md`](documents/STAGE2_REPORT.md), [`STAGE1_REPORT.md`](documents/STAGE1_REPORT.md).

## Query Intelligence and the Scheme Assistant

The assistant now uses a bounded Query Intelligence layer before its existing chat orchestrator. It recognises profile-summary requests, broad scheme discovery, named-scheme questions, multi-facet requests, selected follow-ups and common welfare-domain misspellings. The LLM classifier is only an enumerated-intent fallback; it cannot select arbitrary tools or decide eligibility.

- **Saved profile:** a least-privilege authenticated tool returns current recorded attributes and state version only. Missing values remain unknown.
- **Scheme discovery / personal eligibility:** calls the deterministic rule engine. Only structured reviewed/approved rules can produce authoritative eligibility states; unsupported or candidate-only schemes are not treated as eligible.
- **Named scheme information:** uses scheme-scoped RAG; if indexed evidence is absent/incomplete, populated stored catalogue fields are passed through the same evidence/citation/numeric/exception validation pipeline for a natural-language explanation. If synthesis is unavailable or rejected, exact candidate/research excerpts remain visible. Missing facets and source status are disclosed.
- **Multi-facet queries:** retain eligibility, benefits, documents and application topics, and use bounded query expansion so one facet does not starve the others.
- **Temporal changes:** remain proposal-first and require explicit confirmation. A request to identify affected schemes is not interpreted as a statement that the citizen receives those schemes.

See [`docs/QUERY_INTELLIGENCE_ARCHITECTURE.md`](docs/QUERY_INTELLIGENCE_ARCHITECTURE.md) and [`data/demo/SCHEME_ASSISTANT_TEACHER_DEMO_GUIDE.md`](data/demo/SCHEME_ASSISTANT_TEACHER_DEMO_GUIDE.md). The selected 50-scheme cohort has 50 aliases and a 200-prompt demonstration bank; this is catalogue coverage, not 50 approved rule sets.
For read-only live answer evaluation against the local database and optional Ollama model, run `python backend/scripts/scheme_assistant_live_eval.py --one-per-scheme` (one real question per selected scheme) or `python backend/scripts/scheme_assistant_live_eval.py` (all 200 prompts). This records answer mode, citations, source status and errors without persisting chat messages. The 200-prompt live run can invoke the local model up to 200 times; start with one per scheme.

## Ground rules baked into the design
* **Two profile types:** synthetic profiles for reproducible research and self-registered citizen profiles for personal exploration. Registration does not verify legal identity or government eligibility.
* No Aadhaar numbers, bank details, private government databases, or identity-document uploads. Profile attributes are optional and self-reported; missing information must remain unknown.
* **Catalogue ≠ truth.** The 3,397 imported myScheme records are `candidate` (unverified). Nothing is
  verified/approved automatically; approval requires a human admin *and* a verified source.
* **No invented rules.** Free-text eligibility is stored as evidence, never auto-converted to rules.
  A scheme without an approved structured rule must evaluate to `UNKNOWN`.
* **The rule engine is the authority** for eligibility; an LLM may only explain, never decide.
* Synthetic demo fixtures live in `data/demo/` and are labelled `[SYNTHETIC]` everywhere.

## Citizen experience

The citizen experience now starts with a public introduction and a three-step registration/onboarding flow: account, core circumstances, and optional additional circumstances. Registration creates the first saved citizen state (T1) using the existing backend transaction; the citizen overview then explains initial assessments and scheme exploration. Reporting a later change is intentionally a secondary action, not the first screen. See [`FIRST_TIME_USER_JOURNEY.md`](FIRST_TIME_USER_JOURNEY.md), [`CITIZEN_UX_REDESIGN_NOTES.md`](CITIZEN_UX_REDESIGN_NOTES.md), and [`LLM_INTEGRATION_STATUS.md`](LLM_INTEGRATION_STATUS.md).

## Local setup in VS Code — recommended first run (no Docker)

**For an already-configured RC6 machine, see [`UNIVERSAL_SCHEME_ASSISTANT_SETUP.md`](UNIVERSAL_SCHEME_ASSISTANT_SETUP.md).** The full first-run walkthrough is [`LOCAL_SETUP_VSCODE.md`](LOCAL_SETUP_VSCODE.md). It walks through native PostgreSQL setup, `.env` configuration, Python virtual environment creation, backend dependencies, catalogue import, administrator/demo setup, and running the FastAPI backend and React frontend in two VS Code terminals.

Prerequisites: Python 3.11, Node.js 22.22.2 or newer in the Node 22 line, and native PostgreSQL 16. Docker, Ollama, hosted LLM credentials and `pgvector` are not required for the first run. The default retrieval backend is local hashing/in-Python search; the LLM provider stays disabled until explicitly configured.

This is a research prototype, not an official government eligibility service. Catalogue entries are candidates; unapproved/unmodelled schemes must remain `UNKNOWN`. See [`FINAL_RELEASE_MANIFEST.md`](FINAL_RELEASE_MANIFEST.md) and [`RELEASE_CANDIDATE_NOTES.md`](RELEASE_CANDIDATE_NOTES.md) for scope and limitations.

## Docker deployment — later, not for the first run

The repository retains `docker-compose.yml` and `scripts/docker_bootstrap.py` for a later packaging/deployment step. Do not use Docker while first checking the application in VS Code. After the local app is stable, the Docker path can be revisited separately.

## Fast offline sprint checks

After installing the backend development dependencies, run the cross-platform checks from the repository root (Windows PowerShell, macOS, or Linux):

```bash
python scripts/run_sprint_checks.py
```

This validates the existing processed catalogue, compiles the backend, and runs the deterministic unit suite, 200-prompt query-planning benchmark, cohort coverage audit, and RAG answer-quality regression checks. It is read-only by default: it does not rebuild cohort data, seed rules, access PostgreSQL, invoke Ollama, or modify source review status. An explicit `--prepare-selected-cohort` option regenerates local cohort metadata and candidate pilot CSVs; use it only in a throwaway development copy. The checks do not replace PostgreSQL-backed integration tests, frontend tests/build, or live Ollama validation.

## Selected 50-scheme research cohort

The team-selected cohort is stored at `data/raw/selected_50_schemes.csv`. It is a
research subset of the larger catalogue, joined by the stable MyScheme `slug`.
Prepare/validate it and rebuild the candidate CSVs with:

```bash
python scripts/prepare_selected_cohort.py
```

The script validates all 50 IDs/slugs against the raw catalogue (including exact
scheme-name and eligibility-text matches after whitespace normalization), writes
`data/curated/selected_50_manifest.json` and an attribute review worksheet, and
marks cohort records with the `research_cohort_50` tag. The Scheme Catalogue page
can filter to this cohort using **Selected 50 cohort**.

Important: `key_attributes` and `temporal_trigger_events` in the selection CSV are
metadata to guide human rule authoring. They are not executable eligibility rules.
All selected records remain `candidate` until official-source review and rule
approval. This command also re-seeds the explicitly authored PMJJBY, PMSBY and APY pilot rules as CANDIDATE records. It does not infer rules for the other 47 schemes and does not approve any source or rule.

## Pilot rules for three central schemes

The cohort preparation command also runs `scripts/seed_pilot_rules.py`. It creates
candidate (not verified/approved) rule versions for PMJJBY, PMSBY and APY, with official
source links and explicit dependency rows. APY has two versions so the income-tax-payer
restriction is applied only to new applications from 1 October 2022. See
`data/curated/pilot_rule_review.md` before reviewing these rules in the admin workspace.

The admin catalogue review screen now exposes rule-version review actions. An admin can
approve a rule only after the scheme is verified, every condition has a verified source
and supporting passage, and matching rule-input dependency records exist. Approval is
atomic across the rule, its conditions and the exact matching dependency edges. This
still requires a second-person check; the seed script deliberately does not mark rules
verified or approved.

## Optional: local language model and retrieval index
```bash
# LLM for the citizen chatbot (optional). Install Ollama (https://ollama.com), then:
ollama pull qwen3:1.7b                       # default local model; low-memory fallback: qwen3:0.6b
# in .env:  LLM_PROVIDER=ollama  LLM_MODEL=qwen3:1.7b  OLLAMA_URL=http://localhost:11434   (see .env.example for all LLM_* settings)
# then apply the new chat tables and restart the API:   alembic upgrade head
# check:  GET /api/health/llm   and (signed in)  GET /api/chat/status

# Evidence retrieval (RAG): index stored catalogue text (idempotent; ~150 s for all 3,397 schemes with the default offline embedder)
python -m app.cli index-documents                # index stored catalogue text
python -m app.cli fetch-source-documents --scheme MYS-apy  # fetch stored official HTTPS pages/PDFs and index them
```
PowerShell: identical commands inside the activated venv. Without a model the chatbot still answers deterministic questions, shows labelled
retrieved evidence, and the **structured form** ("Report a change") remains available. A hosted OpenAI-compatible provider is also supported.
Full setup, configuration, evaluation and limits: [`documents/LLM_CHATBOT_INTEGRATION.md`](documents/LLM_CHATBOT_INTEGRATION.md);
what has and has not been verified: [`documents/LLM_INTEGRATION_REPORT.md`](documents/LLM_INTEGRATION_REPORT.md).

## Demo mode (clearly labelled synthetic data)
Set `DEMO_MODE=true` and `DEMO_PASSWORD=<12+ chars>` in `.env`, then (venv active, in `backend/`):
```bash
python -m app.cli seed-demo
```
This creates 7 fictional `[SYNTHETIC]` schemes (with rules/dependencies), 3 synthetic citizens and
accounts `demo.citizen1|2|3@example.com`, `demo.researcher@example.com`, `demo.admin@example.com`
(all sharing `DEMO_PASSWORD`). A purple banner marks demo mode in the UI. **Never enable demo mode in production.**

## Release-candidate testing

- [`FRIEND_TEST_GUIDE.md`](FRIEND_TEST_GUIDE.md) — tester setup, demo scenario, checklist and bug-report format.
- [`RELEASE_CANDIDATE_NOTES.md`](RELEASE_CANDIDATE_NOTES.md) — included capabilities, safety boundaries and environment checks still required.
- [`documents/SPRINT_STATE_2026-11-01.md`](documents/SPRINT_STATE_2026-11-01.md) — technical sprint state and known gaps.

## Unified citizen assistant
After signing in with a citizen account, open **Citizen assistant**. It is backed by `POST /api/chat/messages`, which detects English or Hindi
(Devanagari), routes the question, and answers in the citizen's language:

* **Scheme questions** (benefits, documents, conditions, how to apply, comparisons): retrieval first (verified sources preferred), then a model
  answer that must be grounded in the retrieved passages; citations and links come from the backend, never from the model. Missing, unindexed,
  unverified, unavailable and invalid-answer cases are reported as distinct states.
* **Personal eligibility**: always computed by the deterministic rule engine on the signed-in citizen's saved profile (`ELIGIBLE` / `NOT_ELIGIBLE` /
  `UNKNOWN`). The model may only explain the result; contradictions are replaced by a deterministic summary. Missing fields can be answered for one
  assessment only and are never saved.
* **Reported changes** ("my income dropped"): the existing temporal workflow produces a *proposal*; nothing is saved until the citizen confirms in
  the UI. Confirmation records the event, re-evaluates affected schemes and the model explains the real before/after.
* Conversations are stored per user when `LLM_ENABLE_HISTORY=true` (private to the owner; can be deleted); per-user rate limits apply.

The legacy endpoints (`/api/eligibility/me`, `/api/rag/ask`, `/api/agent/*`) are unchanged and still available.

## Repository map
`backend/app/{api,core,database,models,schemas,services,engine,agents,retrieval,evaluation}` contains the API, persistence, temporal and deterministic eligibility workflows, optional interpretation/retrieval, and research tooling. `frontend/src/` contains the registration/login, citizen workspace, assistant, event proposal, timeline, transition, and scheme-review experiences. See [`data/README.md`](data/README.md) and [`documents/ARCHITECTURE.md`](documents/ARCHITECTURE.md).

## Try the workflow (demo mode, after `seed-demo`)
```bash
# log in as demo.citizen2@example.com, then POST an income change (₹3,20,000 -> ₹2,40,000) with confirm=true:
curl -X POST localhost:8000/api/citizens/<citizen_id>/events -H "Authorization: Bearer <token>" -H 'content-type: application/json' \
  -d '{"event_type":"income_change","effective_at":"<ISO time in the past>","changes":{"annual_household_income":{"old":320000,"new":240000}},"confirm":true}'
```
(Stage 2 endpoint. The Stage 3 equivalent is `POST /api/agent/events` — structured or natural language — followed by `POST /api/agent/runs/{id}/confirm`.)
The response contains the new immutable state, the affected schemes (selected via approved dependency records), each T1→T2 transition
(e.g. `NEWLY_ELIGIBLE` for the fictional *Demo Income Support*) and its explanation. Interactive docs: `http://localhost:8000/docs`.

## Security and known limitations

- Login and registration do not currently have application-level rate limiting or account lockout (the chat endpoints have a per-user, per-process limit); deploy behind an appropriately configured rate-limiting gateway.
- Access tokens are short-lived JWTs stored in browser `sessionStorage`; refresh-token rotation and server-side token revocation are not implemented.
- Citizens submit optional profile attributes as self-reported information. No identity verification or document verification is performed.
- Change reports are validated, presented for confirmation, and then recorded as immutable state versions. Eligibility transitions are computed by the deterministic rule engine, not by the language model.
- Catalogue entries and rules without approved, sufficiently verified provenance are not authoritative eligibility results.
- PostgreSQL is required for the backend test suite. On Windows, create a dedicated disposable database and set `TEST_DATABASE_URL` before running tests; the suite truncates every table in that database. Never point it at the development or production database. Without `TEST_DATABASE_URL`, the Windows test setup fails immediately with instructions rather than attempting an unsupported embedded server or using the application database.
- React Flow / Sentence-Transformers is an optional extra (`pip install '.[embeddings]'`).

Windows backend test example (replace the database credentials with values for your local PostgreSQL test instance):
```powershell
Set-Location backend
$env:TEST_DATABASE_URL = "postgresql+psycopg://<user>:<password>@localhost:5433/welfare_test"
python -m pytest -q
Remove-Item Env:TEST_DATABASE_URL
```


## Current handover and patch status

This RC6 handover build includes the merged RAG relevance and citizen evidence UX patch. See [`HANDOVER_PROMPT_NEXT_CHAT.md`](HANDOVER_PROMPT_NEXT_CHAT.md), [`RC6_RAG_PATCH_MERGE_REPORT.md`](RC6_RAG_PATCH_MERGE_REPORT.md), and [`RC6_IMPLEMENTATION_STATUS.md`](RC6_IMPLEMENTATION_STATUS.md) before continuing development. The user's real `.env` and PostgreSQL database are not included.
