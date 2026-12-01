# RC4 Implementation Update and Acceptance Checklist

This release applies the citizen-journey test findings supplied by the team on 2 November 2026. It keeps the existing FastAPI, PostgreSQL, LangGraph and React architecture. It does not recreate the database or change schema migrations.

## Implemented in this code pass

### Registration and initial profile
- Step 2 now requires either date of birth or current age.
- State/UT of residence is required.
- Annual household income must be entered or the user must explicitly choose “I don't know / prefer not to say”.
- Date of birth cannot be in the future; age must be an integer from 0 to 130; income must be a non-negative number.
- Additional circumstances remain optional. Blank values remain unknown; they are not treated as false.
- Registration still uses the existing backend transaction to create the citizen and initial T1 state, with initial assessment.

### Temporal event date handling
- A blank effective date now defaults to the time the event is reported, with an explicit warning in the proposal.
- A date selected as today is converted to the browser's current local instant, then serialized as an ISO timestamp. It is no longer forced to midnight UTC.
- A past date is converted from local midnight with the browser timezone offset preserved.
- Natural-language date-only mentions use the configured India-local interpretation: today means report time; another explicit date means local midnight.
- Genuine backdated events and future-dated events remain subject to backend validation. The history immutability guard is not removed.
- The assistant's structured fallback form now also allows the date to be omitted.

### Eligibility result explanation
- The engine includes the containing AND/OR/NOT group path in each condition trace.
- Citizen-facing eligibility cards, dashboard assessments and citizen profile assessment views explain when a raw condition is inside a NOT or OR group.
- The Demo Livelihood Grant's green status is logically correct for Rahul's profile: its rule is `age 18–40 AND (unemployed OR student) AND NOT (owns agricultural land)`. Rahul's `owns_agricultural_land=false` makes the leaf condition fail, which makes the NOT group pass. The fix is clearer explanation, not changing the rule.

### Catalogue access
- The Selected 50 research cohort filter is hidden from citizen navigation.
- The API rejects attempts by citizen accounts to request `selected_cohort_50=true` (403). Admin and researcher roles may use it.
- The complete catalogue remains the default citizen catalogue.

### Citizen experience and RAG feedback
- Dashboard text now clarifies that it shows only assessments with structured rules; missing/unreviewed rules are not rejections and catalogue entries with no usable rule are not silently counted as assessed.
- The initial `initial_state` event is labelled “Starting profile saved” / “Profile activity”, not a citizen-reported change.
- Both Overview and the account/profile menu can retain an “Update my circumstances” link; both route to the same canonical update workflow.
- When no scheme documents are indexed, the scheme-specific Q&A panel can now show the recorded source links and their review statuses. It must not imply those links have been indexed or verified.
- The assistant no longer adds a generic red “Something went wrong” line on top of a specific `LLM_DISABLED` message.
- New admin/researcher endpoint `POST /api/rag/index-selected-cohort` indexes existing catalogue text for the selected 50. It does not crawl official websites, ingest PDFs, verify sources or approve rules. Indexed catalogue content retains its existing candidate/unverified status and must carry the existing caveat.

## Latest offline verification checkpoint

The cross-platform `python scripts/run_sprint_checks.py` completed successfully:
- Selected cohort: 50 unique records, all matched to raw catalogue records by slug.
- Attribute inventory: 77 labels; six exact backend vocabulary matches and 71 needing explicit semantic mapping/review.
- Candidate pilot data: four versions, 11 conditions, eight dependency rows; zero verified/approved rules.
- Processed catalogue: 3,397 schemes and 3,400 source records; validation reports zero errors and zero warnings.
- Fast deterministic suite: 197 passed, one intentionally deselected.
- Python compilation: passed.

See `documents/RC4_VERIFICATION_OUTPUT.txt` for the recorded run and limitations.

## Important: what is not completed or not verified here

- A real Ollama model has not been launched from this environment. The provider/client code exists; `LLM_PROVIDER=disabled` remains the current safe default.
- Official PDFs/web pages have not been collected and indexed for all selected schemes. The existing `/api/rag/sources/{source_id}/documents` admin endpoint accepts extracted text or base64 document content, but official source collection and human review remain operational tasks.
- The new selected-cohort endpoint indexes existing database catalogue fields only. It is useful for retrieval smoke tests but is not a substitute for official document ingestion.
- The selected 50 do not yet all have independently verified executable rules. Candidate status must remain candidate until two-person source review and approval.
- Full frontend `npm ci`, Vitest, TypeScript build, live PostgreSQL migration/API and real Ollama tests must be run on the team's Windows PC. This authoring environment has no project `node_modules`, no local PostgreSQL service, and pytest's test bootstrap requires the missing `pgserver` package. Do not report those checks as passed on the basis of this ZIP alone.

## Local verification commands

From the project root in PowerShell:

```powershell
# Confirm the required Node line before installing frontend packages
node -v   # use Node >= 22.22.2

cd backend
.\.venv\Scripts\Activate.ps1
python -m compileall -q app migrations tests
# Full pytest needs the project's declared test extras and pgserver test helper.
pytest -q

cd ..\frontend
npm ci
npm test
npm run typecheck
npm run build
```

A running database/application also needs an end-to-end check after the frontend unit/build checks.

## Acceptance scenarios

1. New registration cannot continue from basic circumstances without age or date of birth, state/UT, and an explicit income response (amount or prefer-not-to-say/unknown).
2. Successful registration creates one starting state (T1) and first assessment results.
3. Leave effective date blank: preview uses report time and does not ask for a second date clarification.
4. Select today's date: it serializes to the current local instant and is accepted when after T1.
5. Select a genuinely earlier date: backend still rejects it as historical rewrite where it precedes T1.
6. Confirm an income event: T1 remains immutable and T2 is created; before/after scheme outcomes are compared.
7. Demo Livelihood Grant explains its `NOT (no agricultural land)` logic next to the failed leaf condition.
8. Citizen catalogue has no Selected 50 toggle; admin/researcher can use it; citizen API request receives 403.
9. Scheme Q&A with no indexed documents shows recorded source links as unindexed evidence, without claiming a grounded answer.
10. After indexing catalogue text, RAG answer labels/caveats the content as unverified catalogue text. After official document upload and human review, citations must identify the actual source and review status.
11. With Ollama disabled, assistant gives a clear disabled message and structured change fallback remains available.
12. With Ollama enabled and reachable, agent status reports `natural_language.usable=true`; a natural-language event is converted to a schema-valid proposal, shown for review, and only saved after confirmation.

## User-facing design decision

Keep both “Update my circumstances” entry points (Overview and account/profile menu), but both must route to the same backend proposal/confirmation workflow. Profile viewing must never silently overwrite a state snapshot.
