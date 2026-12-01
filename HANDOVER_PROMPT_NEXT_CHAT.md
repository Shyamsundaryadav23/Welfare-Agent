# New-chat handover prompt — RC6 merged with RAG Quality & UX Patch

You are continuing an existing software engineering project. I am uploading `Agentic_Temporal_Welfare_RC6_Handover_Merged.zip`. It contains the full RC6 project with the previously supplied `RC6_RAG_Quality_UX_Patch.zip` already merged. The original patch ZIP and its notes are also preserved under `handover/patches/` and `handover/`.

Your job is to continue implementation, diagnose real defects, verify the remaining integrations and eventually produce a genuinely tested final ZIP. Do not restart or redesign the project from scratch.

## 1. Project

**Title:** Agentic Temporal Reasoning for Government Welfare Scheme Eligibility  
**Institution:** Pimpri Chinchwad College of Engineering, Pune  
**Group:** GD-81  
**Academic year:** 2026–27

Central research question: can the system identify which welfare schemes are affected when a citizen's circumstances change without reevaluating every scheme, while maintaining correct and explainable eligibility-transition detection?

This is a temporal eligibility-reasoning platform, not merely a chatbot.

## 2. Source of truth and working method

- Inspect the uploaded merged RC6 archive before changing anything.
- Read `RC6_IMPLEMENTATION_STATUS.md`, `RELEASE_CANDIDATE_NOTES.md`, `LOCAL_SETUP_VSCODE.md`, `LLM_INTEGRATION_STATUS.md`, and the documents under `documents/`.
- The patch is already merged. Do not blindly reapply it or overwrite it with older source files. Review the preserved patch notes and verify each changed file.
- Work directly on this codebase. Prefer targeted fixes and regression tests over rewrites.
- Give me one clear Windows PowerShell action at a time, including exact commands and expected output.
- Do not claim a feature works merely because code exists. Distinguish implemented, demonstrated, tested and still unverified.

## 3. Locked architectural decisions

1. Citizen profile states are immutable and versioned: T1, T2, T3, … Previous versions must remain accessible.
2. The temporal workflow is: citizen event → interpretation → structured proposal → backend validation → explicit human confirmation → state update → changed-attribute detection → dependency analysis → affected-scheme selection → T1/T2 evaluation → transition classification → explanation.
3. Deterministic rule engine is the eligibility authority. LLMs interpret events and help explain information; they never decide eligibility.
4. Missing information remains `UNKNOWN`, never silently false or zero.
5. Unapproved candidate rules and synthetic rules must not be presented as authoritative government eligibility decisions.
6. State-changing operations require propose → confirm → execute → verify → commit.
7. Local-first Windows development: VS Code, PowerShell, PostgreSQL 18, Ollama. Docker is postponed.

## 4. What has already been demonstrated locally

### Citizen workflows

- Citizen registration, authentication and initial profile T1.
- Initial eligibility assessment and missing-information clarification.
- Temporary clarification values are used only for one check and do not alter the saved profile.
- Structured profile-change workflow.
- Ollama/Qwen3 1.7B natural-language income-change interpretation.
- Confirmation preview and explicit save.
- Cancelling an unconfirmed proposal does not create a state.
- Rahul's successive T1 → T2 → T3 states remained visible in the timeline.
- My Journey timeline shows starting state, profile updates, changed attributes and scheme outcome before/after.

### Recorded acceptance tests

- **Test A: multiple temporal updates — passed.** Rahul's T1: income ₹3,20,000, unemployed; T2: income ₹2,40,000, unemployed; T3: income ₹2,40,000, employed. All three remained visible. Fictional Demo Livelihood Grant stayed eligible because the test profile remained a student and the synthetic rule uses an OR condition.
- **Test B: cancel unconfirmed LLM proposal — passed.** Cancellation left T3 as the latest state.
- **Test C: temporary clarification — passed.** Amit supplied temporary assessment values; profile history remained Version 1 and those values did not become permanent profile fields.
- **Test D: citizen separation/UI visibility — passed at UI level.** Amit and Rahul's profile records remained separate; selected 50 cohort checkbox was not available to citizen; Rahul's three versions remained intact. API-level authorization still needs independent verification.
- Researcher login was demonstrated. Overview, Experiments, Results and the research catalogue (including selected 50 cohort filter) were visible. No final proof of server-side role enforcement yet.

## 5. Locked research results — do not rerun or alter

Four persisted experiment records exist. Keep them intact; no more experiments are needed for this sprint.

- Experiment 1, small complete: 3 profiles, 9 events, 50 synthetic schemes; 900 full / 240 proposed evaluations; 73.33% reduction; affected-scheme recall 1.000; transition F1 1.000.
- Experiment 2, small incomplete: 3 profiles, 9 events, 50 synthetic schemes; 900 full / 200 proposed; 77.78% reduction; affected-scheme recall 0.833; transition F1 0.905.
- Experiment 3, large complete: seed 42, 50 profiles, 1,500 events, 50 synthetic schemes; 150,000 full / 39,000 proposed; 74.00% reduction; affected recall 1.000; transition F1 1.000.
- Experiment 4, large incomplete: seed 42, 50 profiles, 1,500 events, 50 synthetic schemes; 150,000 full / 31,272 proposed; 79.15% reduction; affected recall 0.802; transition F1 0.891.

All are synthetic. The experiment event-interpretation accuracy is from a deterministic template parser, **not** a Qwen benchmark. Do not claim performance on real citizens or 50 approved real schemes. Main research finding: incomplete dependencies may improve evaluation reduction but can miss affected schemes; correctness requires sufficient dependency coverage.

## 6. Real catalogue/rule status

- Approximately 3,397 catalogue candidates.
- Selected research cohort: 50 records.
- The selected cohort is not 50 approved executable rule sets.
- Three real pilot schemes have candidate rule sets: Atal Pension Yojana (APY), PMJJBY and PMSBY.
- At the last recorded research overview, approved real schemes = 0.
- Seven synthetic demonstration schemes are fictional and must remain clearly labelled.
- Never mark a source or eligibility rule approved merely because a URL was fetched or text was indexed.

## 7. Current local Windows setup checkpoint

The user is working under a path like:

`C:\Users\yshya\Downloads\Agentic_Temporal_Welfare_RC6_Integration\Agentic_Temporal_Welfare_Local_VSCode`

Services already installed/running:
- PostgreSQL 18 service.
- Ollama with `qwen3:1.7b`.
- Node.js was checked previously; frontend project declares Node `>=22.22.2`.

RC6 backend Alembic check returned:
- `alembic current`: `0004 (head)`
- `alembic heads`: `0004 (head)`

No migration was pending at that point. The user confirmed Rahul's dashboard and researcher portal were intact. Existing PostgreSQL database contains citizen profiles, histories and four persisted experiment records. The database itself is not included in this ZIP.

**Never reset or reseed the user's existing database.** Do not run `local_bootstrap.py`, `seed-demo`, `import-data` or migrations blindly. Inspect migration state first. Preserve `.env`; it is not included in this ZIP.

## 8. APY source ingestion already succeeded

The user ran, from `backend/` with the RC6 virtual environment active:

```powershell
python -m app.cli fetch-source-documents --scheme MYS-apy
```

Observed output:
- `sources_found: 2`
- `documents_indexed: 2`
- `chunks_created: 65`
- `skipped_or_failed: []`
- embedding model `hashing-v2-384`
- `pgvector: False`
- APY source status remained `candidate`.

The existing 65 chunks are in the user's local PostgreSQL database. **Do not re-index unless a concrete issue requires it.**

## 9. IMPORTANT — RAG Quality & UX Patch already merged

The user supplied `RC6_RAG_Quality_UX_Patch.zip` after hitting the chat limit. It has already been merged into this ZIP. The original patch is preserved at `handover/patches/RC6_RAG_Quality_UX_Patch.zip`; notes are at `handover/RC6_RAG_Quality_UX_PATCH_NOTES.md`.

The following eight project files were overlaid:

- `backend/app/chat/guards.py`
- `backend/app/chat/service.py`
- `backend/app/retrieval/store.py`
- `backend/tests/test_rag.py`
- `backend/tests/test_chat_units.py`
- `frontend/src/types/api.ts`
- `frontend/src/components/ChatBubble.tsx`
- `frontend/src/__tests__/safe-markdown.test.tsx`

What it fixes:
1. Lexical/hash retrieval no longer counts words in the scheme name as evidence that a paragraph answers the query. It searches a wider candidate set, gates on chunk content terms only, and ranks surviving passages by content-term coverage plus score.
2. Generated RAG answers must have a minimum lexical wording overlap with their cited passages before being accepted. This is a conservative heuristic, not semantic entailment; it can reject good paraphrases and cannot guarantee truth.
3. Citizen UI supporting information is collapsed by default, grouped by source URL, and displays document title, excerpts and source review status. Caveats are consolidated into a quieter note.
4. Regression tests were added for scheme-name-only false retrieval, unsupported answer wording and collapsed/grouped citations.

Patch safety:
- No database migration.
- No DB reset/bootstrap/reseed.
- No document re-indexing needed; the existing 65 APY chunks should be enough to retest the filter.
- Source remains `candidate`; rules remain unapproved.

Patch author reported Python syntax compilation, grounding guard smoke checks and TypeScript/TSX syntax transpilation passing. During the merge, the patch-specific evidence-overlap test passed. The full chat unit file now passes 51 tests after I filled seven missing Hindi labels in `ATTR_LABEL_HI` for newer schema attributes. The fast offline sprint checks pass: 202 passed, 1 database-dependent test deliberately deselected. Full PostgreSQL-backed RAG integration, frontend typecheck and complete Vitest suite are still pending. Check possible false negatives from the lexical overlap heuristic; do not loosen it without tests and evidence.

## 10. Immediate next task — verify the merged patch against APY

1. Extract this merged ZIP to a **new** folder or copy the merged files to the active RC6 folder without touching `.env` or the database.
2. Restart backend and frontend so patched code is loaded.
3. Log in as a citizen and ask exactly:

   `What documents are required to open an Atal Pension Yojana account?`

4. Check whether retrieved excerpts actually discuss required documents. The answer must cite only relevant chunks.
5. Check the source panel: it should be collapsed initially; expand it to see grouped excerpts, title, review status and official link.
6. If evidence is insufficient, it should say it cannot verify the requirements rather than inventing them. This is an acceptable safe outcome; investigate chunk content and retrieval score before changing anything.
7. Send the user one precise next action at a time and ask for screenshot/terminal output.

Do not approve APY's rule or source during this RAG test.

## 11. Remaining implementation/acceptance priorities

1. Finish APY RAG retrieval and citations, then test PMJJBY/PMSBY official-source ingestion if appropriate.
2. Verify Qwen chat end-to-end, multi-turn context, natural-language event interpretation, ambiguity clarification, invalid input, model unavailable fallback, and confirmation/cancel paths.
3. Verify temporal regression: same-day update, backdated rejection, multiple changed attributes, event-specific transitions, AND/OR/NOT and UNKNOWN.
4. Verify citizen ownership and researcher/admin role enforcement server-side, not just hidden UI.
5. Refine known UX: hide research/synthetic selector from citizens; replace raw JSON dependency data with readable metrics; separate changed outcomes from unchanged assessments; clarify registration required/optional fields.
6. Resolve Windows Vitest worker errors (previous run reported nine unhandled worker-start errors, including a fork worker failure in `find-schemes.test.tsx`). Determine if Windows worker configuration is the issue or tests fail. Do not hide tests.
7. Run complete backend PostgreSQL tests, frontend Vitest, TypeScript typecheck, production build and browser smoke tests.
8. Create the final source ZIP only after all critical checks pass; exclude `.env`, `.venv`, `node_modules`, local database files and caches.

## 12. Non-negotiable safeguards

- Do not reset PostgreSQL or lose Rahul/Amit histories.
- Do not modify the four locked experiment records.
- Do not fabricate experiment metrics, citations or eligibility decisions.
- Do not use an LLM as the eligibility authority.
- Do not claim 50 real schemes are approved.
- Do not expose credentials or package `.env`.
- Do not switch to Docker or paid/cloud models unless explicitly requested.
- Preserve synthetic/real distinction and source verification labels.

## 13. Definition of done

A final release is only ready when the APY RAG question returns relevant evidence/citations or a correct no-evidence response, the local LLM and fallback paths are verified, temporal state workflows pass, API permissions are tested, full backend/frontend QA passes, and the project can be installed from the Windows setup guide without damaging the existing database. If something remains unverified, state it clearly rather than declaring the platform complete.

**Start by inspecting the merged RC6 archive and verifying the RAG patch, then guide me through the APY question test. Do not rebuild the whole project.**


### Test database safety

The backend `tests/conftest.py` truncates every table in the configured `TEST_DATABASE_URL`. Never point it at the user's persistent `welfare` database. Create a separate disposable test database and use it only for full backend/PostgreSQL integration tests.


### Environment template

A safe root `.env.example` template is included in this archive. The real `.env` is deliberately excluded. On the user's machine, retain the existing `.env`; do not replace it or share it.

---

## 3 November 2026 — APY RAG final quality hardening

The latest APY retest showed retrieved PFRDA evidence but an LLM contradiction: it called Aadhaar compulsory for joining APY and then said not mandatory at enrolment. A final quality patch is now included in the current handover tree:

- Rejects requirement-polarity claims that conflict with cited text, while distinguishing enrolment-time from later-submission phases.
- Rejects unsupported acronym expansions (e.g. an ungrounded expansion of PFRDA).
- Falls back to question-focused verbatim source sentences when the LLM draft is rejected.
- Focuses citation excerpts on query-matching sentences and groups repeated source URLs in scheme-specific Q&A.
- Applies the same contradiction/acronym checks to the main citizen-chat RAG path.

No migration/re-indexing is required. Existing APY chunks remain intact. Offline chat/guard/citation tests: 54 passed; Python compile passed; direct mocked answer-path check passed. Still required: apply/run the patch in the user's Windows project; run PostgreSQL-backed RAG tests against a disposable test DB; run frontend tests/typecheck/build; retest APY live and ensure candidate/unverified caveat remains visible.
