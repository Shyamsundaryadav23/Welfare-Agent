# RC6 RAG Quality & UX Patch — merge report

**Base:** `Agentic_Temporal_Welfare_RC6_Integration.zip` (the exact RC6 Library archive)  
**Patch:** user-uploaded `RC6_RAG_Quality_UX_Patch(1).zip`  
**Merge date:** 2 November 2026

## Files merged (8 project files)

- `backend/app/chat/guards.py`
- `backend/app/chat/service.py`
- `backend/app/retrieval/store.py`
- `backend/tests/test_rag.py`
- `backend/tests/test_chat_units.py`
- `frontend/src/types/api.ts`
- `frontend/src/components/ChatBubble.tsx`
- `frontend/src/__tests__/safe-markdown.test.tsx`

## Main fixes

- Lexical retrieval uses content-only matching, not scheme-name overlap, as the relevance gate.
- Wider lexical candidate search is performed before relevance filtering; surviving chunks are ranked by content-term coverage and lexical score.
- LLM answer wording must overlap with cited evidence above a small threshold; otherwise the response fails closed. This is a heuristic, not semantic verification.
- Citizen supporting-source UI is collapsed by default, groups excerpts by source URL, shows source title and review status, and consolidates caveat presentation.
- API citation type includes `page_end` and `document_title` fields.
- Regression tests cover retrieval and UI behaviours.

## Compatibility and database safety

The patch was inspected against the exact RC6 source archive and overlaid onto matching files. No database model, migration, stored data, or ingestion code was changed. Per the patch notes, no database migration, bootstrap, reseed, reset, or re-index is required. The existing APY 65 chunks should be used for the retest.

## Verification boundary

The patch archive's own notes report Python syntax compilation, a grounding-guard smoke check, and TypeScript/TSX syntax transpilation passing. The full PostgreSQL integration suite and full frontend typecheck/Vitest suite were not run in that patch workspace. This merged handover package does not claim full integration acceptance; the Windows user must run the full tests and verify the APY Q&A behaviour.
