# LLM integration for the citizen assistant

How the existing citizen chatbot ("Citizen assistant") uses a configurable language model, how to set it up on Windows, and what is
and is not guaranteed. The companion document [`LLM_INTEGRATION_REPORT.md`](LLM_INTEGRATION_REPORT.md) states what was actually
verified and what was not.

## 1. Design in one page

The model is **optional and never an authority**. It interprets language and phrases explanations; facts always come from
retrieval, the rule engine and the temporal workflow, and every model output is checked before a citizen sees it.

```
React ──POST /api/chat/messages──▶ FastAPI (JWT identity, rate limit, length limit)
                                     │  language (Devanagari ⇒ hi) + intent (deterministic first; LLM only if ambiguous)
        ┌────────────────────────────┼───────────────────────────────┬──────────────────────────┐
   scheme_info / compare       eligibility_check               report_change            explain_previous
   retrieve (verified first)   existing rule engine            existing temporal        rewrite previous answer
   → LLM answer from passages  (ELIGIBLE/NOT_ELIGIBLE/UNKNOWN) workflow: PROPOSAL only  (no new facts)
   → guards → backend citations → LLM only phrases result     → citizen confirms in UI
                                 → guard vs engine, else        → events → dependencies →
                                   deterministic template         re-evaluation → LLM explains
                                                                  the real before/after
```

Package layout (`backend/app/chat/`): `service.py` (orchestrator) · `intents.py` · `language.py` · `prompts.py` · `guards.py` ·
`tools.py` (controlled tool registry) · `schemes.py` · `text.py` (all deterministic English/Hindi text). Provider code is
`backend/app/agents/llm.py`; routes are `backend/app/api/chat_routes.py`; the UI is `frontend/src/pages/FindSchemesPage.tsx`.

### What the model may and may not do

| May | May not |
|---|---|
| choose one *enumerated* intent for an ambiguous message | pick or parameterise backend tools, run SQL / code / shell / arbitrary requests |
| word an answer using numbered retrieved passages | state facts outside those passages, write URLs, cite anything itself |
| explain the rule engine's result | decide eligibility, change a status, upgrade `UNKNOWN` |
| extract a *proposed* change (existing interpretation module, grounded in the user's own text) | save a profile change, create an event, bypass the temporal engine |

Tools (`chat/tools.py`) are a closed set of ten named operations with strict Pydantic argument models (`extra="forbid"`, so a
supplied `citizen_id` / `user_id` is rejected). Identity is always the authenticated user. There is no tool that edits rules,
verification status or evidence. Routing is deterministic backend dispatch, not model tool-calling, because a 1.7B model cannot be
trusted to do that reliably.

### Guards (`chat/guards.py`) – what is actually enforced

* **Figures** in a generated answer must appear in the cited passages (or the citizen's own question). Strict: "3 lakh" vs `300000` is
  rejected, which causes a safe fallback rather than a wrong answer.
* **URLs** the model writes must be ones the backend retrieved. In scheme answers any other URL rejects the whole answer.
* **Eligibility verdicts**: a sentence claiming the citizen is / is not eligible must match the engine's status for that scheme;
  `UNKNOWN` can never be stated as eligible or not eligible; verdicts that cannot be attributed to a scheme are rejected when statuses
  are mixed. Scheme answers may not contain any personal ("you are …") verdict at all. On violation the **deterministic template**
  replaces the model's text. *This is a regex heuristic: strict, but a sufficiently paraphrased verdict could evade it. The structured
  engine result is always returned alongside and is the source of truth.*
* **Prompt injection**: user text, history and passages are placed in delimited blocks the system prompt declares to be data; our
  delimiters are stripped from them; passages that contain instruction-like text are excluded from the prompt (and so can never be cited).
* **Language**: a wrong-language answer is retried once, then shown with an explicit notice (never silently).
* **Output hygiene**: control characters, HTML, images and delimiter tags are removed; the UI renders Markdown subset as React elements only
  and never makes model-written links clickable. Only backend citation URLs with an `http(s)` scheme are links.

### Reply states (`status`)

| status | meaning |
|---|---|
| `answered` / `answered_unverified` | answer grounded in retrieved passages; second one = at least one cited source is not verified |
| `no_evidence` | indexed documents exist but nothing supports an answer (or the model declined) |
| `no_documents` | documents for that scheme are not indexed; use `python -m app.cli fetch-source-documents --scheme CODE` for stored official source URLs |
| `retrieval_unavailable` | retrieval/embedding failed (`error.layer = "retrieval"`, retryable) |
| `provider_unavailable` | model timeout / rate limit / connection / busy (`error.layer = "provider"`) |
| `evidence_only` | model disabled or misconfigured: labelled passages are shown, no summary |
| `invalid_model_response` | model output failed validation; passages are shown instead |
| `ambiguous` / `needs_clarification` | question unclear / more information needed |
| `eligibility` | rule-engine result (+ explanation) |
| `proposal` / `change_recorded` / `rejected_change` / `change_failed` / `invalid_change` | temporal workflow stages |

A turn that carries an `error` is **not stored** in history (so Retry does not duplicate the question). `degraded` is used when a
complete deterministic answer exists but the model could not improve it (e.g. eligibility with the model down).

## 2. Setup on Windows (recommended local configuration)

```powershell
# 1. Install Ollama from https://ollama.com/download , then in PowerShell:
ollama pull qwen3:1.7b
ollama run qwen3:1.7b        # type a question, then /bye
ollama list                  # shows the model and its download size
ollama ps                    # shows what is loaded and how much memory it uses
```
If the machine is too slow or runs out of memory: `ollama pull qwen3:0.6b` and set `LLM_MODEL=qwen3:0.6b`.
**Download size is not RAM use.** Runtime memory is larger (weights + context cache) and grows with `LLM_CONTEXT_TOKENS`.
Check `ollama ps` and Task Manager while a question is being answered. Speed and quality depend on your CPU, RAM and context length.

Copy `.env.example` to `.env` (backend reads `.env` / `../.env`) and set:

```dotenv
LLM_PROVIDER=ollama
LLM_MODEL=qwen3:1.7b
OLLAMA_URL=http://localhost:11434
LLM_TIMEOUT_SECONDS=60
LLM_MAX_OUTPUT_TOKENS=300
LLM_CONTEXT_TOKENS=2048
LLM_TEMPERATURE=0.2
LLM_ENABLE_HISTORY=true
```
> **Your existing `.env` may pin an older model.** If it contains `OLLAMA_ENABLED=true` and `OLLAMA_MODEL=llama3.1:8b` (the previous
> default), that model keeps being used. Set `LLM_MODEL=qwen3:1.7b` (it takes precedence over `OLLAMA_MODEL`) or edit the old line. The
> legacy names `OLLAMA_ENABLED`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL` and `OLLAMA_TIMEOUT_SECONDS` still work.

Apply the new migration (adds `conversations` and `conversation_messages`), index documents, run everything:

```powershell
cd backend
alembic upgrade head                      # REQUIRED: migration 0004 adds the chat history tables
python -m app.cli index-documents         # index stored catalogue text (idempotent)
python -m app.cli fetch-source-documents --scheme MYS-apy  # fetch stored official HTTPS page/PDF URLs and index them
uvicorn app.main:app --port 8000
# second terminal
cd frontend; npm ci; npm run dev
```
Verify before blaming the app:

```powershell
curl http://localhost:11434/api/tags                 # Ollama up, model listed?
curl http://localhost:8000/api/health/llm            # {"provider":"ollama","reachable":true,"model_present":true,"usable":true,...}
# signed-in readiness incl. retrieval and limits:  GET /api/chat/status   (no secrets, no URLs)
```
Startup logs a warning per configuration problem (e.g. missing hosted key) without printing any secret value; the app still starts.

### How FastAPI connects to Ollama
`OllamaClient` (in `agents/llm.py`) POSTs to `{OLLAMA_URL}/api/chat` with `stream:false`, `options.num_ctx = LLM_CONTEXT_TOKENS`,
`options.num_predict = LLM_MAX_OUTPUT_TOKENS`, and for `qwen3*` models `think:false` (plus a `/no_think` soft switch in text mode) so the
reasoning phase does not consume the output budget; any `<think>` text is stripped. JSON-mode calls use Ollama's `format` schema at
temperature 0. Health uses `GET /api/tags`. Retries: at most `LLM_MAX_RETRIES` for connection errors and HTTP 429/502/503/504;
timeouts and 4xx are never retried. `LLM_MAX_CONCURRENCY` (default 1) is a process-wide gate; excess requests wait up to the timeout, then get `LLM_BUSY`.

### Optional hosted model (OpenAI-compatible)
Use it if local inference is too slow, does not follow the evidence restrictions, or is weak in Hindi:
```dotenv
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://YOUR-PROVIDER.example/v1     # must serve POST {base}/chat/completions
LLM_MODEL=YOUR-MODEL-ID                           # nothing is assumed to be available to your account
LLM_API_KEY=...                                   # backend only; held as a secret value; never sent to the browser or logged
```
Check your provider's data-retention terms: citizen questions and the evidence in the prompt leave your infrastructure. No code changes
are needed to switch; the chatbot, retrieval and engine only see the common client interface.

## 3. Configuration reference

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `disabled` (`ollama` in `.env.example`) | `ollama` \| `openai_compatible` \| `disabled`; legacy `OLLAMA_ENABLED=true` ⇒ `ollama` |
| `LLM_MODEL` | falls back to `OLLAMA_MODEL` (`qwen3:1.7b`) | |
| `OLLAMA_URL` | `http://localhost:11434` | `OLLAMA_BASE_URL` accepted |
| `LLM_BASE_URL`, `LLM_API_KEY` | – | hosted only |
| `LLM_TIMEOUT_SECONDS` | falls back to `OLLAMA_TIMEOUT_SECONDS` (30); `.env.example` uses 60 | CPU-only machines may need more |
| `LLM_MAX_OUTPUT_TOKENS` | 300 | |
| `LLM_CONTEXT_TOKENS` | 2048 | prompt budget: evidence + history are trimmed to fit |
| `LLM_TEMPERATURE` | 0.2 | free text only; JSON calls use 0 |
| `LLM_ENABLE_HISTORY` | true | false ⇒ nothing persisted, no cross-message context |
| `LLM_MAX_RETRIES` / `LLM_MAX_CONCURRENCY` / `LLM_HISTORY_TURNS` | 2 / 1 / 4 | |
| `CHAT_MAX_MESSAGE_CHARS` / `CHAT_RATE_LIMIT_PER_MINUTE` / `CHAT_MAX_CONVERSATION_MESSAGES` | 1000 / 20 / 200 | rate limit is per user, per process |

`validate_llm_settings()` reports problems (unknown provider, missing hosted key/URL, context too small, …) at startup (logs) and in
`/api/chat/status`; secrets are never included.

## 4. Data, privacy and history

* With `LLM_ENABLE_HISTORY=true` the user's messages and the assistant's replies (text + citation snippets, run ids, model/latency) are stored
  per user; a user can list, read and delete only their own conversations (others get 404). Eligibility *attributes* are not stored in chat history.
* With `false`, no `conversations` rows are written and conversation ids are ignored. The temporal workflow still records its own
  audit (`agent_runs`) when a citizen reports a change; that is not chat history.
* Previous assistant messages are only given to the model as context labelled "not evidence".
* Local inference keeps prompts on your machine, but the database, logs, backups and deployment still need their own protection.
* Logs record intent, status, language, counts and error *codes*; not message text, tokens or profile data.

## 5. Tests and checks

```powershell
cd backend
$env:TEST_DATABASE_URL = "postgresql+psycopg://<user>:<password>@localhost:5433/welfare_test"   # disposable DB: the suite truncates it
python -m pytest -q                                   # mocked model; no Ollama or API key needed
Remove-Item Env:TEST_DATABASE_URL
cd ..\frontend; npm ci; npm test; npm run build
```
Optional **real Ollama** test (auto-skips otherwise): `$env:OLLAMA_LIVE_TEST="1"; python -m pytest tests/test_live_chat_ollama.py -s`.
New backend test files: `test_chat_units.py`, `test_chat_api.py`, `test_chat_tools.py`, `test_llm_providers.py`, `test_chat_ollama_wire.py`
(real HTTP to a *stub* Ollama), `test_live_chat_ollama.py`.

### Measuring the real model (English + Hindi)
```powershell
cd backend
$env:EVAL_PASSWORD = "<DEMO_PASSWORD>"
python ..\scripts\run_llm_eval.py --email demo.citizen1@example.com --scheme "<indexed scheme name>" --other-scheme "<another>"
```
30 cases (12 Hindi) in `evaluation/llm_chat_eval/cases.jsonl`: general info, eligibility conditions, benefits, documents, missing evidence,
follow-ups, personal eligibility, temporal changes needing confirmation, and attempts to make the model invent rules/citations or obey injections.
It checks **objective invariants automatically** (language, citations, URLs, figures, engine consistency, no commit without confirmation),
records latency/tokens and the model memory Ollama reports (`/api/ps`), and writes a transcript with blank human-rating columns for
fluency, faithfulness and Hindi naturalness. Whether Qwen3 1.7B is *good enough* is a judgement you must make from that report.
A case flagged `MODEL_ANSWERED_IN_WRONG_LANGUAGE` means the model failed to answer in Hindi even though the server handled it safely.
If quality is insufficient: set `LLM_MODEL` to a larger model you have pulled, or switch `LLM_PROVIDER=openai_compatible`; no code change.

## 6. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Chat says the model is not enabled (`LLM_DISABLED`) | `LLM_PROVIDER` is `disabled` and `OLLAMA_ENABLED` is not true in the **backend's** `.env`; restart the API |
| `LLM_CONNECTION` | Ollama not running / wrong `OLLAMA_URL`. `ollama ps`; open `http://localhost:11434` |
| `LLM_MODEL_NOT_FOUND` | `ollama pull <LLM_MODEL>`; `ollama list` must show the exact tag |
| `LLM_TIMEOUT` | first request loads the model (slow); raise `LLM_TIMEOUT_SECONDS`, lower `LLM_CONTEXT_TOKENS`, or use `qwen3:0.6b` |
| `LLM_BUSY` | more simultaneous chats than `LLM_MAX_CONCURRENCY`; wait or raise it if the machine can cope |
| `LLM_AUTH` / `LLM_MISCONFIGURED` | hosted key/URL missing or rejected; see `/api/chat/status → config_issues` |
| `no_documents` | scheme text not indexed: `python -m app.cli index-documents [--scheme CODE]`; stored official URLs: `python -m app.cli fetch-source-documents --scheme CODE` |
| `no_evidence` for good questions | the default hashing embedder is lexical (English); name the scheme, or use a neural embedder (`EMBEDDING_BACKEND`, see STAGE3 doc) |
| `retrieval_unavailable` | embedding backend not installed/reachable; `/api/chat/status → retrieval` |
| `invalid_model_response` often | model too small for the JSON/grounding rules; try a larger model or inspect with the evaluation script |
| 500 on `/api/chat/*` after upgrading | `alembic upgrade head` not run (migration 0004) |
| 429 | per-user rate limit (`CHAT_RATE_LIMIT_PER_MINUTE`) |

## 7. Known limitations

* **A 1.7B model is a starting point.** Expect weaker Hindi, occasional non-compliance with the JSON/grounding rules, and poor handling of
  complex multi-step questions. The guards make failures *safe* (fallback or typed error); they do not make the model *good*.
* **Hindi retrieval**: the default offline embedder is lexical and English-only. Hindi questions work when they name a scheme (matched by its
  English catalogue name) or when the model supplies an English search phrase; otherwise the bot asks which scheme is meant. Neural
  multilingual embeddings are implemented in the repository but unverified.
* **Hindi wording** (templates, attribute labels, clarification texts) was written without review by a native-speaker or domain expert; have it
  reviewed before citizen use. Attribute *values* (e.g. employment status) are shown in their English form.
* Scheme-name matching is lexical against English catalogue names. Intent routing uses hand-written English/Hindi patterns plus an LLM fallback;
  unusual phrasings (e.g. Hinglish in Latin script) may need the LLM or a clarification.
* Rate limiting is in-process (per worker); use a gateway for multi-worker deployments. No streaming responses.
* The verdict and figure guards are conservative heuristics (see §1); they can reject correct text and cannot prove absence of every error.
* Eligibility remains limited to schemes with approved structured rules; catalogue text is not a rule. All results are informational,
  not official government approval.
* The eligibility status names are the repository's existing `ELIGIBLE` / `NOT_ELIGIBLE` / `UNKNOWN` (the request text said `INELIGIBLE`; the engine's
  established value was kept so nothing downstream changes).
