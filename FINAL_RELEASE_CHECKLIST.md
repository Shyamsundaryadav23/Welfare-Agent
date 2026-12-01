# RC6 Universal Scheme Assistant — Final Verification and Handoff

**Consolidated:** 5 November 2026

## 1. Verified offline results

Run from the project root:

```powershell
python scripts/run_sprint_checks.py
```

Latest run in the release worktree completed successfully:

| Area | Result |
|---|---:|
| Processed catalogue validation | 0 errors, 0 warnings |
| Backend deterministic unit suite | **326 passed, 3 skipped, 1 deselected** |
| Query Intelligence smoke | 18/18 |
| Selected-cohort prompt benchmark | **200/200** expected scheme resolutions; 0 failures |
| Selected records / aliases | 50/50 / 50/50 |
| Catalogue fields | details, eligibility, benefits, application 50/50; documents 48/50 |
| RAG answer-quality helper checks | 12/12 |
| Decimal-format regressions | 3/3 |
| Python compilation | Passed |

The 3 skipped tests include ChatService/LangGraph-dependent paths because LangGraph is not installed in this packaging environment; the project dependency specification includes `langgraph>=1.0`. One database-mutating review/idempotency test was deliberately deselected. The natural-language catalogue-synthesis integration test is present but must be rerun on the target machine after full backend dependencies are installed.

The 200-prompt script is offline and read-only. It checks all selected scheme aliases, expected scheme resolution, intent routing and topic-facet planning. It does not call Ollama, access PostgreSQL, retrieve live evidence or measure factual answer correctness.

The sprint script is now **read-only by default**. It validates the existing processed catalogue; it does not rebuild cohort data or seed candidate rules. `--prepare-selected-cohort` is an explicit opt-in that rewrites local selected-cohort metadata and candidate pilot CSVs; use it only in a throwaway development copy.

## 2. Minimal setup when reusing the existing RC6 database

Follow [`UNIVERSAL_SCHEME_ASSISTANT_SETUP.md`](UNIVERSAL_SCHEME_ASSISTANT_SETUP.md). In summary:

1. Extract the archive.
2. Copy your private `.env` from your existing RC6 working directory into the new project root.
3. Do not run `local_bootstrap.py`, re-import, or reseed the populated `welfare` database.
4. Create/activate the backend virtual environment, install `.[test]`, run `alembic upgrade head`, start FastAPI.
5. In a second terminal run `npm ci` and `npm run dev` from `frontend`.

## 3. Target-machine frontend checks

Use Node.js 22.22.2 or newer in the Node 22 line, as declared by `frontend/package.json`.

```powershell
Set-Location frontend
npm ci
npm run typecheck
npm test
npm run build
```

These commands were not completed in the packaging environment because it had Node.js 22.16.0 and the dependency install did not complete.

## 4. Database integration safety

Run the complete DB-backed test suite only against a separate disposable PostgreSQL database:

```powershell
Set-Location backend
$env:TEST_DATABASE_URL = "postgresql+psycopg://<user>:<password>@localhost:5433/welfare_test"
python -m pytest -q
Remove-Item Env:TEST_DATABASE_URL
```

Replace the example connection string with your own disposable test database. Some test fixtures truncate their configured test database. **Never point `TEST_DATABASE_URL` at your existing `welfare` development database.**

## 5. Live Scheme Assistant acceptance walkthrough

Use a new or dedicated citizen account and run these independently:

1. `What information do you currently have saved in my profile?` — authenticated profile-summary route; only recorded attributes and version should be shown.
2. `Can you help me find government schemes that might be relevant to my circumstances?` — deterministic discovery over available structured rules; unsupported and candidate-only rules must remain unknown/not approved.
3. `I'm interested in Atal Pension Yojana. What is the joining age and what does the available source say about Aadhaar?` — named scheme and evidence route.
4. `For PM Kisan, explain available eligibility information, benefits, documents and how to apply. Show missing fields and review status.` — broader selected-cohort demonstration; if indexed RAG is incomplete, catalogue synthesis may explain only the populated candidate fields and must retain source caveats.
5. `Compare PMAY Urban and Ujjwala 2.0 using the information currently available for each.` — named multi-scheme comparison, with missing fields disclosed.
6. `Can I submit those documents later?` — follow-up resolution only when a prior scheme context is available; otherwise the assistant should clarify.
7. Report a genuine profile change; review the proposal and only confirm if correct. Then inspect state history and the T1/T2 comparison.

Do not use made-up profile values or pretend an unreviewed catalogue record is an approved eligibility rule. For a controlled temporal change scenario, use the explicitly synthetic seeded demo citizen and label the scenario fictional.

## 6. Multi-scheme demonstration bank

- Teacher walkthrough: `data/demo/SCHEME_ASSISTANT_TEACHER_DEMO_GUIDE.md`.
- 200 prompt forms across the selected cohort: `data/demo/scheme_assistant_demo_queries.json`.
- Alias/field coverage audit: `evaluation/reports/scheme_cohort_coverage_audit.json`.

This tests scheme resolution and catalogue-backed exploration. It is not a verified answer benchmark.

## 7. Live selected-50 answer evaluation (target machine)

With the existing PostgreSQL database configured and Ollama available, run from `backend/`:

```powershell
# First live pass: one prompt per selected scheme (up to 50 LLM requests)
python scripts/scheme_assistant_live_eval.py --one-per-scheme

# Optional complete pass: all 200 prompt-bank questions (up to 200 LLM requests)
python scripts/scheme_assistant_live_eval.py
```

For retrieval/extractive-only diagnostics without LLM generation:

```powershell
python scripts/scheme_assistant_live_eval.py --one-per-scheme --no-llm
```

The evaluator is read-only: it uses the real scheme resolver, scheme-scoped RAG and catalogue fallback, but does not persist chat conversations, modify profile data, alter rules, or change review status. Reports are written under `backend/reports/scheme_assistant_live_eval/` as JSON and CSV. Check `answer_mode`, citations, `citation_statuses`, missing facets and errors. An answer being returned is not proof of factual correctness; manually inspect citations and caveats, especially for candidate catalogue sources.

## 8. Known limits to keep visible

- The 50 selected schemes are catalogue records and aliases, not 50 approved rule sets.
- All imported catalogue rows remain candidates; candidate catalogue text must not generate personal eligibility verdicts.
- Two selected cohort records lack document text.
- PMSBY's total- and partial-disability benefit rows were not returned by the live retrieval diagnostic. The answer handler abstains rather than inventing a full benefit table.
- Full Docker/Compose build/startup and deployment remain unverified. Perform these only after local backend, frontend and disposable-DB checks pass.
- Natural-language catalogue synthesis reuses the grounded answer validator but has not been run against live Ollama from this packaging environment; validate it on the target machine and inspect `meta.answer_mode`.
- The release is an academic research prototype, not an official government eligibility service.


## Verify all 50 selected schemes

From the backend directory, run `python scripts/scheme_assistant_coverage_smoke.py`. This resolves all 200 demonstration prompts against the selected 50 scheme catalogue, validates the intent route and confirms every requested facet is represented in the bounded query plan. It is read-only: it does not access PostgreSQL, invoke Ollama, change source review or modify eligibility rules. It validates routing/planning, not factual response accuracy.
