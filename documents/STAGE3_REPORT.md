# Stage 3 report

## Verified (actually executed)
| Check | Result |
|---|---|
| Backend tests (real PostgreSQL 16.2 + pgvector 0.6.2 via embedded `pgserver`, real Alembic migrations) | **515 passed, 3 skipped** (the skipped are live-model tests). Stage 1–2 areas 314 + Stage 3: workflow 35, agent API 27, interpretation 25, proposal 24, NLP utils 38, Ollama client 15, RAG 37, live (skipped) 3 |
| Mutation check: 9 injected bugs against the Stage 3 guarantees (confirmation guards, NL self-confirm, ungrounded numbers, unquoted evidence, model-down handling, retrieval term gate, ungrounded RAG figures, `verified_only`, trace persistence) | **9/9 detected** |
| Migration `0003` (document provenance, pgvector column + HNSW index, widened run statuses): upgrade, downgrade→upgrade on real data, `alembic check` | OK, no drift |
| Live HTTP run against the real server + full catalogue: 3,404 schemes → **25,723 chunks, all with pgvector vectors** (~152 s, one-off); RAG query ≈ 50 ms | OK |
| Natural-language flow over real HTTP (client → real sockets → **stand-in Ollama server** speaking the real API): proposal shown with previous value from the recorded state, nothing committed, then explicit confirmation → state v2, `NEWLY_ELIGIBLE`, 13-step trace | OK |
| Model server killed mid-session: status `usable=false`; NL → `interpretation_unavailable` + fallback hint; structured submission on the same server still succeeds; no unhandled errors in the app log | OK |
| Frontend: typecheck, 26 Vitest tests, production build | OK |
| Retrieval quality on 1,963 real catalogue chunks (hashing embedder + scheme-name context + term gate) | recall@5 **0.85**; 3 of 5 out-of-domain questions return no evidence (see below) |

## NOT verified (please read)
* **No real language model was ever run.** Ollama is not installable here. What is verified: client request/response handling (fake transport, 15 tests), grounding/validation of *whatever a model returns* (mocked responses incl. hallucinations, bad JSON, extra fields), and the HTTP path via a **scripted stand-in server** (regex-based, not a model). **Extraction quality of a real model is unmeasured.** `tests/test_live_llm.py` is ready (`OLLAMA_LIVE_TEST=1`) but has never been executed.
* **Neural embeddings** (`sentence-transformers`, Ollama `all-minilm`) are implemented but unrun (Hugging Face / ollama.com unreachable). The verified default is the offline **hashing** embedder, which is *lexical*.
* Docker Compose / the `pgvector/pgvector:pg16` image, real-browser rendering, PowerShell commands, and concurrent-client stress remain unverified (as in earlier stages).

## Defects found and fixed during this stage (by tests/measurement)
Hash-collision noise made a literal term match score 0.0 → switched to unigrams, added scheme-name context and an exact-term gate (recall@5 0.43 → 0.85); a raw cosine threshold was uncalibrated (a true match scored 0.11 < 0.12) → threshold now applies to neural embedders only;
"no documents" vs "no evidence" were conflated; blank documents were accepted; PDF chunks could straddle pages (citations are now one page each); structured `event_type` was silently overridden; the last step of each phase was missing from the persisted trace;
a Stage 1 ORM delete cascade issue (Stage 2) and a wrong default embedding model (768-d vs the 384-d column) were corrected.

## Honest limits of the retrieval
Out-of-domain questions about sports (cricket/football) still return passages, because the real catalogue contains sports schemes: lexical retrieval cannot separate "related" from "answers the question". Without a model the system says so ("cannot judge whether they actually answer it"); with a model, unanswerable questions are declined and any answer must cite passages and use only figures present in them.

## Design decisions worth reviewing
* Natural-language proposals can **never** self-confirm; structured requests may pass `confirm:true`.
* Conflicting previous values → a question, never an override; dates must be fully specified in the user's words (relative dates are asked about).
* Explanation text stays **template-based** (no LLM) so it can be checked mechanically; retrieved passages are attached as clearly-labelled context only.
* The trace stores the user's original text (synthetic citizens only) but never prompts, raw model output or reasoning.
* A failure after the state commit is recorded as `failed_after_commit`; calling `confirm` again resumes without duplicating the state.
* Evidence retrieval and indexing never change verification statuses or rules; the engine modules cannot import retrieval (tested).

## Known issues / not done
No UI for document upload or indexing (API/CLI); English only; no OCR; scheme→scheme prerequisites still not propagated; any user authorised for a citizen may confirm that citizen's run; no LangGraph checkpointer (state persisted in the DB);
real-data status unchanged: **0 verified real schemes and 0 real structured rules**, so real catalogue records remain `UNKNOWN`/`NO_RULE`; research evaluation vs baselines is the remaining stage.

## Run
`docker compose up -d db` → `cd backend && alembic upgrade head && python -m app.cli import-data && python -m app.cli index-documents && uvicorn app.main:app --port 8000` → `cd frontend && npm run dev`. Optional: install Ollama and set `OLLAMA_ENABLED=true` (see `STAGE3_AGENTS_RAG.md`).
