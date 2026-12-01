# RC6 APY RAG final quality fix

## Problem observed

The PFRDA APY FAQ was present in PostgreSQL (65 APY chunks across two stored sources), and the assistant could retrieve and cite it. However, one generated answer said Aadhaar was compulsory for joining APY, then contradicted itself by saying it was not mandatory at enrolment. The scheme-detail view also listed multiple chunk citations from the same source as separate repeated source entries.

## Changes in this patch

1. **Requirement-polarity validation:** reject an LLM answer when it says an attribute is mandatory/compulsory/required but the cited evidence explicitly says the same attribute is not mandatory/compulsory/required for the same phase. The validator distinguishes enrolment-time claims from later-submission claims.
2. **Acronym-expansion validation:** reject parenthetical acronym expansions unless the expansion is present in the cited evidence. This prevents unsupported expansions such as an invented PFRDA full form.
3. **Verbatim evidence fallback:** when a generated answer fails either guard, show the most question-relevant verbatim sentences from the cited passages, rather than showing the contradictory model answer.
4. **Focused citations:** citation excerpts are selected around question-matching sentences, and adjacent relevant sentences are kept together where they fit. This helps show both "not mandatory at enrolment" and "submit in due course".
5. **Grouped scheme citations:** the scheme-detail Q&A now groups multiple chunks from the same URL under one source entry and displays the relevant excerpts under that source, with one safe HTTP(S) source link.
6. **Citizen assistant parity:** the chat service uses the same requirement-contradiction and acronym-expansion guards.
7. **Regression tests:** added pure-logic tests and a PostgreSQL-backed RAG regression test for the exact Aadhaar contradiction.

## Apply

- Stop the backend (`Ctrl+C`). The frontend, PostgreSQL and Ollama can remain running.
- Extract the patch ZIP into the project root (the folder containing `backend`, `frontend`, `data`, `scripts`), allowing replacement.
- Do not run migrations, bootstrap, seed, fetch documents or re-index. No schema or existing chunk change is needed.
- Restart the backend with the usual Uvicorn command.
- Retest the APY Aadhaar question in both Explore Schemes → APY → Ask about this scheme and Find Support.

## Expected APY behaviour

The answer must not claim Aadhaar is compulsory at enrolment. It should state, using the PFRDA FAQ wording, that Aadhaar is desirable but not mandatory at enrolment, and that details are to be submitted in due course if not provided at enrolment. The cited excerpt should show those lines. The evidence remains labelled candidate/unverified; this Q&A does not approve the source or eligibility rule.

## Verification boundary

- 54 pure chat/guard/citation tests pass in the authoring workspace.
- Python compilation passes.
- A direct mocked answer-path check confirms a contradictory generated answer is rejected and replaced with verbatim evidence excerpts.
- The new PostgreSQL-backed RAG regression test is included but could not be run in this workspace because `pgserver` is not installed and no disposable `TEST_DATABASE_URL` was configured.
- Frontend Vitest/typecheck/build have not been run in this workspace; run them on the Windows development machine after applying.
- Final acceptance still requires the user's live Windows/Ollama retest.
