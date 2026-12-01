# LLM integration – verification report

Date of the work: 2026-10-28. Environment: Linux sandbox with Python 3.12, Node, `pgserver` (embedded PostgreSQL). **Ollama and Hugging Face
are unreachable from that sandbox (`registry.ollama.ai`, `huggingface.co`, `ollama.com` all refused), so no real language model was ever run.**
Everything below is reported separately, as the task requires. Do not read "tests pass" as "the LLM works".

## 1. Automated test results (all with a mocked / scripted model)

| Suite | Before | After |
|---|---|---|
| Backend `pytest` (`backend/`) | 531 passed, 3 skipped | **673 passed, 4 skipped** (+142 new; the added skip is the optional live-Ollama test) |
| `scripts/tests` (research harness) | – | 11 passed |
| Frontend `vitest` | 35 passed (8 files) | **50 passed (9 files)** |
| `tsc --noEmit` / `npm run build` | – | OK / OK (pre-existing >500 kB chunk warning only) |
| Synthetic research experiment (`run_research_experiment.py --seed 42 …`) | – | ran to completion; explanation_correctness 1.0 |

New backend tests: provider layer (Ollama + OpenAI-compatible wire formats, bounded retries, concurrency gate, Qwen3 1.7B ↔ 0.6B switching,
config validation, secret non-leakage, readiness), chat units (language, intents on the exact English/Hindi examples from the requirements,
guards, templates, rate limiter), chat API (grounded answers, unverified labelling, Hindi, follow-ups with context, multi-scheme, insufficient
evidence states, eligibility vs engine incl. `UNKNOWN`, confirmation workflow, provider timeout / rate-limit / unavailable, malformed output,
prompt injection in the user message and in retrieved documents, cross-citizen access, oversized input / long history, history disabled), tool
registry, and a **wire test where the real `OllamaClient` talks over a real socket to a stub Ollama server** through the actual `get_llm` path.
These tests found several real bugs, all fixed (listed in §7).

Intentional changes to existing tests: `frontend/src/__tests__/find-schemes.test.tsx` was **rewritten** (the page no longer does client-side regex
routing, so the old assertions about that no longer apply); `backend/tests/test_live_llm.py` default model changed to `qwen3:1.7b`. No other
existing test was modified.

## 2. Was the local Ollama service reachable?
**Not tested – not available here.** Verified only: the code's behaviour when Ollama is unreachable (typed `LLM_CONNECTION`, no crash) and
against a stub server speaking Ollama's documented `/api/chat`, `/api/tags` and `/api/ps` shapes. That stub encodes my reading of the API;
if a real Ollama version differs (notably the `think` option, which needs a recent release), the first real run will show it.

## 3. Did the configured model generate a real response?
**No / unverified.** `qwen3:1.7b` was never downloaded or run.

## 4. English and Hindi answer quality
**Not measured.** The 30-case evaluation set and harness (`scripts/run_llm_eval.py`) are ready. The harness itself *was* executed against the
real backend + Postgres + a stub that always answers in English. It correctly flagged every Hindi answer as `MODEL_ANSWERED_IN_WRONG_LANGUAGE`
(and exposed two harness bugs, fixed), which validates the checks; those numbers say nothing about Qwen3.

## 5. Latency and resource use
**Not measured.** Stub latencies (~10–80 ms) are meaningless. Run the harness on the target machine: it records wall-clock and model-reported
latency, token counts, and Ollama's reported model memory (`/api/ps`); also watch Task Manager.

## 6. Complete React → FastAPI → Ollama workflow
**Not executed as a whole.** What was verified, in pieces: React page ↔ *mocked* API (vitest, 50 tests); FastAPI ↔ real HTTP stub Ollama (wire
test); real `uvicorn` + migrated Postgres + `seed-demo` + indexing + evaluation harness over HTTP with a stub model. No browser was launched and
no real model was in any loop.

## 7. Remaining failures and limitations
* **Unverified with a real model (items 2–6 above).** Treat the integration as *complete in code and tests, unproven in practice*.
* Qwen3 1.7B is expected to be marginal for Hindi and for strict JSON/grounding rules. The design makes failures safe (typed errors, evidence-only
  fallback, deterministic templates) but does not make answers good. Decide from the evaluation report; switch to `qwen3:0.6b` (speed) or a larger /
  hosted model (quality) by configuration only.
* Hindi retrieval is limited by the default lexical, English-only embedder (Hindi questions need a named scheme or a model-supplied English search
  phrase). Hindi templates/labels are unreviewed by a native speaker.
* Verdict/figure guards are regex heuristics: conservative (may reject good text) but not a proof. The structured engine result is always returned.
* Rate limiting is per process; no streaming; scheme-name matching is lexical on English names.
* Spec vs repo: the request names the status `INELIGIBLE`; the repository's established value is `NOT_ELIGIBLE`, which I kept.
* Your existing `.env` pins `OLLAMA_MODEL=llama3.1:8b`; it keeps winning until you set `LLM_MODEL` (see the guide). `alembic upgrade head` is required (migration 0004).
* Bugs found and fixed during verification: case-sensitive "you" check in a safety guard; a user without a citizen profile could trigger a 500 on
  confirm/reject (now 404); scheme *codes* matching as bare substrings bypassed the classifier; chat history was not reaching the evidence prompt;
  two evaluation-harness flaws (rate-limit handling, wrong-language notice masking failures).
* The sandbox's `frontend/node_modules` (a Windows install in the zip) was reinstalled for Linux to run the tests; that directory is not part of the deliverable.

## Files changed / added
Backend: `app/agents/llm.py` (rewritten, API-compatible) · `app/core/config.py` · `app/core/ratelimit.py` (new) · `app/chat/*` (new) ·
`app/api/chat_routes.py` (new) · `app/api/{agent_routes,health}.py` · `app/main.py` · `app/models/{conversation.py (new),__init__.py}` ·
`migrations/versions/0004_citizen_chat_conversations.py` (new) · tests: `test_chat_units|api|tools|ollama_wire`, `test_llm_providers`, `test_live_chat_ollama`, `chat_helpers`, `test_live_llm` (default model).
Frontend: `pages/FindSchemesPage.tsx` (rewritten) · `components/{ChatBubble,SafeMarkdown,EligibilityResults}.tsx` (new) · `services/api.ts` · `types/api.ts` · tests `find-schemes` (rewritten), `safe-markdown` (new).
Other: `.env.example` · `docker-compose.yml` · `README.md` · `documents/LLM_CHATBOT_INTEGRATION.md`, `LLM_INTEGRATION_REPORT.md` · `scripts/run_llm_eval.py` · `evaluation/llm_chat_eval/{cases.jsonl,README.md}`.
