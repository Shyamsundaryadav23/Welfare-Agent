# RC6 implementation and verification status

**Project:** Agentic Temporal Reasoning for Government Welfare Scheme Eligibility  
**Baseline:** RC5 Full Project  
**Update:** 2 November 2026

## Locked implementation scope

1. Local Ollama event interpretation and bounded citizen-assistant flows.
2. Official-source document collection, extraction, chunking, indexing and evidence-grounded answers.
3. Deterministic eligibility evaluation, immutable temporal states, explicit event confirmation and readable transition history.
4. Researcher experiments and persisted metrics, with dependency-coverage disclosures.
5. Regression checks, environment/security hygiene and release packaging.

No new experimental configurations or unrelated UI redesign are included in this sprint.

## Changes included in RC6

- Added `backend/app/retrieval/fetch.py` for bounded fetching of stored official HTTPS source URLs.
- Added the `python -m app.cli fetch-source-documents` command. It processes source URLs already associated with a scheme; accepts recognised government/regulator hosts; rejects redirects, unsupported content types and documents larger than 5 MB; extracts HTML/text/PDF text using the existing extraction layer; and indexes chunks with source provenance.
- Fetching/indexing does **not** change source verification status, scheme review status or eligibility-rule approval.
- Added automated tests for URL allowlisting, HTML retrieval, PDF signature detection, redirect rejection, unsupported media and size limits.
- Added the large complete- and incomplete-dependency synthetic experiment results captured on 2 November 2026 to `evaluation/research_experiment_log_2026-11-02.md`.
- Added the new fetch test to the fast offline sprint-check script.
- Merged the supplied RAG relevance/grounding/UI patch. See `RC6_RAG_PATCH_MERGE_REPORT.md` and `handover/RC6_RAG_QUALITY_UX_PATCH_NOTES.md`.
- Added missing Hindi attribute labels for seven attributes exposed by the current attribute schema after a focused unit run revealed an incomplete label map.

## Verification performed in this authoring workspace

Command:

```bash
python scripts/run_sprint_checks.py
```

Result:

- Selected cohort: 50/50 matched.
- Catalogue candidates: 3,397.
- Sources: 3,400.
- Candidate rule versions: 4; conditions: 11; dependencies: 8.
- Dataset validation: 0 errors, 0 warnings.
- Backend/script compilation: passed.
- Fast deterministic suite: **202 passed, 1 database-dependent test deliberately deselected**.
- New official-source fetch unit tests: 5 passed.
- Citizen chat unit tests (`python -m pytest --noconftest -q tests/test_chat_units.py`): **51 passed** after adding the missing Hindi attribute labels.
- New patch-specific evidence-overlap unit test: included in the 51 passing chat unit tests.
- CLI help for `fetch-source-documents`: passed.

## Still requires the user's Windows/PostgreSQL/Ollama environment

- Run the new source-fetch command against the local imported database, beginning with APY:

  ```powershell
  cd backend
  python -m app.cli fetch-source-documents --scheme MYS-apy
  ```

- Inspect the command's per-source output. A redirect, blocked host, scanned PDF or unavailable site is reported as a skip; update the stored official URL or manually upload the official document where appropriate.
- Ask APY document-specific questions in the citizen assistant and confirm citations/official source links are shown. No indexed document means no document-grounded answer.
- Confirm the running backend's `/api/chat/status` and `/api/agent/status` report Ollama as usable, then test natural-language change proposal → preview → explicit confirmation → timeline refresh. The model must never write a profile change without confirmation.
- Run full PostgreSQL-backed backend tests against a **separate disposable** `TEST_DATABASE_URL`, frontend `npm ci`, `npm test`, `npm run typecheck`, `npm run build`, and browser smoke tests. The backend test harness truncates every table in `TEST_DATABASE_URL`; never point it at the user's persistent `welfare` database.
- Run the existing LLM evaluation script with the local Ollama model if time permits. The deterministic experiment's `event_interpretation_accuracy` is not an LLM metric.

## Known research and product boundaries

- The selected 50 records are a research cohort, not 50 verified or executable rule sets.
- The three real-scheme pilots (PMJJBY, PMSBY and APY) remain candidate until independent official-source review and administrator approval.
- Seven synthetic demo schemes are fictional and must remain labelled as synthetic.
- LLM output is for interpretation and explanation only. The deterministic rule engine remains the eligibility authority; unknown facts remain `UNKNOWN`.
- This is an academic decision-support prototype, not an official government service or an authoritative eligibility determination.

## RAG relevance and citizen evidence UX patch merged — 2 November 2026

The supplied `RC6_RAG_Quality_UX_Patch.zip` has been merged into this RC6 source tree. The original patch archive and patch notes are retained under `handover/` for provenance.

Files overlaid from the patch:

- `backend/app/chat/guards.py`
- `backend/app/chat/service.py`
- `backend/app/retrieval/store.py`
- `backend/tests/test_rag.py`
- `backend/tests/test_chat_units.py`
- `frontend/src/types/api.ts`
- `frontend/src/components/ChatBubble.tsx`
- `frontend/src/__tests__/safe-markdown.test.tsx`

Patch behaviour:

1. Hashing/lexical retrieval no longer counts scheme-name words as evidence that a paragraph answers the question. It searches a wider candidate set, applies a content-only lexical overlap gate, then ranks surviving passages by content-term coverage and score.
2. Before accepting a generated RAG answer, the backend applies a conservative minimum lexical-overlap check between the answer and its cited passages. This catches grossly unrelated wording, but it is **not** semantic entailment or a proof of factual correctness; it can reject valid paraphrases and still requires human/evaluation testing.
3. Citizen chat source excerpts are collapsed by default, grouped by source URL, and show document title and review status. Caveats are consolidated into a quieter note.
4. Regression coverage was added/expanded for scheme-name-only false matches, unsupported answer wording, and grouped/collapsed supporting-source presentation.

**Database impact:** none. No migration, reset, bootstrap, reseed or document re-indexing is required. The patch is designed to improve retrieval against the existing 65 APY chunks. The source status remains `candidate`; the patch does not verify or approve the scheme.

**Patch verification reported by its author:** Python syntax compilation, grounding-guard smoke checks and TypeScript/TSX syntax transpilation passed. The patch author did not run the full PostgreSQL integration suite or full frontend typecheck/Vitest suite. The complete local QA remains pending.

## Current Windows integration checkpoint

The user has already started the RC6 application locally using the existing PostgreSQL database and Ollama installation. Database Alembic state was `0004 (head)` and RC6 head was also `0004 (head)`, so no migration was pending at that checkpoint. Rahul's dashboard and researcher portal were intact.

The following APY source-ingestion command succeeded before this UX/relevance patch was applied:

```powershell
python -m app.cli fetch-source-documents --scheme MYS-apy
```

Observed output: 2 stored sources found, 2 documents indexed, 65 new chunks, 0 skipped/failed. Embedding backend was `hashing-v2-384`; `pgvector` was `False`; source verification status remained `candidate`. The patch notes explicitly say the new relevance filter works against these existing chunks and no re-indexing is required.

**Immediate next acceptance test:** with the patched RC6 backend/frontend restarted, ask the citizen assistant: `What documents are required to open an Atal Pension Yojana account?` Inspect answer, citation passages, source links and review-status labels. If the retrieval gate correctly finds no relevant supporting paragraph, the assistant should say it cannot verify the requirement rather than inventing one. Inspect retrieval/API logs and stored chunk content before changing the threshold.

## Additional verification and issue found during patch merge

- The patch-specific chat unit test `test_rag_answer_requires_wording_overlap_with_its_cited_evidence` passed.
- Running the chat unit file initially exposed a pre-existing mismatch: seven newer schema attributes were missing from `ATTR_LABEL_HI`. The merged build now includes Hindi labels for `date_of_birth`, `residency_since`, `residency_years`, `has_participating_bank_or_post_office_account`, `has_savings_bank_or_post_office_savings_account`, `is_indian_citizen`, and `is_or_has_been_income_tax_payer`. The full chat unit file now passes: 51 passed.
- RAG database tests were not run with `--noconftest`, because that deliberately disables the `db` fixture; they must be run with the full conftest and a disposable PostgreSQL test database.
- A prior Windows `npm test` output from the user reported nine Vitest unhandled worker-start errors (including a fork worker failure for `find-schemes.test.tsx`). This remains an open frontend QA issue. Do not treat the warning about Vite's `__dirname` as the cause without investigating.

## Final APY RAG quality hardening addendum

**Update: 3 November 2026**

The live APY Q&A retest showed the PFRDA passages were being retrieved, but Qwen could still combine a false enrolment-time claim (`Aadhaar is compulsory`) with the source's explicit `not mandatory at enrolment` statement. Repeated chunk citations from the same URL were also hard to inspect in the scheme-detail view.

The latest RAG quality patch adds:
- Requirement-polarity conflict detection with a distinction between enrolment-time and later-submission phases.
- Rejection of acronym expansions unless the expansion is present in cited evidence.
- Verbatim, question-focused evidence excerpts when those checks reject an LLM draft.
- Query-focused citation excerpts and inclusion of an adjacent relevant qualifier when it fits.
- Grouping of repeated source URLs in scheme-specific Q&A, with excerpts shown under one source entry.
- The same requirement/acronym guards in the citizen assistant's RAG answer path.

No database migration, re-indexing, bootstrap or seed operation is required. Existing APY chunks/embeddings remain unchanged.

**Authoring-workspace verification:** 54 pure chat/guard/citation tests passed; Python compilation passed; direct mocked APY answer-path check rejected the contradictory model draft and returned the exact FAQ sentences. PostgreSQL-backed APY regression test was added but not run here because this environment has no `pgserver` and no disposable `TEST_DATABASE_URL`. Windows frontend/Vitest/build and the user's live re-test remain pending.


## Universal Scheme Assistant consolidation — 3 November 2026

Integrated a bounded Query Intelligence planner with profile-summary, broad discovery, named-scheme catalogue/RAG, multi-facet retrieval and safe multi-intent routing. Added finite typo normalization for scheme alias resolution, 50-cohort alias tests, 200 prompts (4/scheme), sector-labelled teacher-demo chips, catalogue fallback disclosures, and a temporal interpreter safeguard so "which schemes might be affected" is not recorded as `receiving_schemes` without an explicit receipt statement.

Verified by `python scripts/run_sprint_checks.py`: 315 fast deterministic tests passed, 2 skipped, 1 database-dependent test deselected; 18 query-intelligence smoke checks; 12 RAG answer-quality checks; 3 decimal amount checks; 50/50 selected cohort alias/data audit; zero processed-dataset errors/warnings; Python compilation passes. Full frontend dependency/typecheck/test/build, PostgreSQL-backed integration, browser smoke and Docker remain target-machine tasks. See `FINAL_RELEASE_MANIFEST.md` and `docs/QUERY_INTELLIGENCE_ARCHITECTURE.md`.
