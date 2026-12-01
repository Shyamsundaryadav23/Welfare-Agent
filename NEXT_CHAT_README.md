# Continue development from this RC6 handover bundle

This bundle is the full RC6 project with the user's RAG Quality & UX patch already merged.

## For the next ChatGPT conversation

1. Upload `Agentic_Temporal_Welfare_RC6_Handover_Merged.zip`.
2. Open `HANDOVER_PROMPT_NEXT_CHAT.md` at the project root (or `handover/HANDOVER_PROMPT_NEXT_CHAT.md`) and paste its full contents as the first user message.
3. Do not upload the original patch separately unless asked; it is already merged and preserved under `handover/patches/`.

## Important local machine state

- The user's Windows RC6 install already has PostgreSQL 18 and Ollama/Qwen3 1.7B.
- PostgreSQL is at Alembic revision `0004 (head)`; no migration was pending at the recorded checkpoint.
- Existing DB records must be preserved; the database is not included in this ZIP.
- User's local `.env` is not included. Copy it locally; never upload/share it.
- APY has 2 indexed source documents and 65 chunks in the local DB; no re-indexing is needed for the merged relevance patch.
- Continue by restarting the patched app and testing: `What documents are required to open an Atal Pension Yojana account?`

## Verification boundary

Fast offline backend sprint checks: 202 passed, 1 database-dependent test deselected. Chat unit tests: 51 passed. Full PostgreSQL-backed tests, frontend Vitest/typecheck/build, and browser QA remain pending. See `RC6_IMPLEMENTATION_STATUS.md` and `HANDOVER_PROMPT_NEXT_CHAT.md`.
