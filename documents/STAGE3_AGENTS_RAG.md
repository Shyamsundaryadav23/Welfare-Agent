# Stage 3: agentic workflow, local LLM and evidence-grounded RAG

**Principle.** AI is used for *interpreting text* and *retrieving evidence*. Eligibility is decided only by the deterministic engine
from Stage 2. The language model never evaluates a rule, never creates a state and never approves anything.

## 1. Workflow (LangGraph, `backend/app/agents/workflow.py`)
17 nodes in one compiled graph (diagram: [`workflow.mmd`](workflow.mmd)). Two phases are separated by a human confirmation:

```
INTAKE   receive_event -> interpret_event -> validate_proposal -> request_clarification | invalid_event | request_confirmation -> END
         (interpret_event may branch to model_unavailable)
EXECUTE  load_t1 -> commit_event -> identify_changes -> retrieve_dependencies -> select_schemes -> evaluate_states
         -> detect_transitions -> generate_explanations -> persist_trace -> END           (any error -> fail)
```
| Spec component | Node(s) | Uses LLM? |
|---|---|---|
| Event Interpretation Agent | `interpret_event` | **only here**, and only in natural-language mode |
| Attribute & Event Validation | `validate_proposal` (+ Stage 2 `validate_event`) | no |
| Temporal State Service | `load_t1`, `commit_event` | no |
| Dependency Analysis / Affected Scheme Selection | `identify_changes`, `retrieve_dependencies`, `select_schemes` | no |
| Deterministic Evaluation / Transition Detection | `evaluate_states`, `detect_transitions` | no |
| Evidence-Grounded Explanation | `generate_explanations` (templates + retrieved evidence) | no |
| Execution Trace Persistence | `persist_trace` (+ every node records a step) | no |

The shared deterministic steps (`select_schemes`, `evaluate_for_state`, `persist_evaluations_and_transitions`, `generate_explanations`) are the **same functions** the Stage 2
endpoint uses, so the structured path, the natural-language path and the legacy endpoint cannot diverge (tested: identical transitions and evaluations for both input paths).

### Explicit branches
| Situation | Behaviour (run status) |
|---|---|
| Invalid event (unsupported attribute, type, transition, no-op, bad date…) | stopped before any proposal (`invalid`) |
| Missing data (no date, nothing recognised) | clarification question (`awaiting_clarification`) |
| Conflicting values (user's stated previous value ≠ recorded value; several dates) | clarification; recorded history is never silently overridden |
| Model output invalid twice | clarification suggesting the structured form (`awaiting_clarification`, warning recorded) |
| Model unavailable / disabled | `interpretation_unavailable` with the fallback hint; **nothing else is affected** |
| No approved dependency records for the change | state is still committed; run succeeds with a `NO_DEPENDENCIES` warning ("does not prove no scheme is affected") |
| Incomplete dependency metadata | `INCOMPLETE_DEPENDENCY_METADATA` warning with coverage counts |
| Unverified / missing rules | `UNVERIFIED_OR_MISSING_RULES` warning; those schemes are `UNKNOWN` |
| Database failure | rolled back, `DATABASE_ERROR` (no internals leaked). Before commit: nothing created. After commit: run `failed_after_commit`; **`confirm` again resumes** without creating a second state |
| Stale proposal (state changed meanwhile) | `STALE_PROPOSAL`, nothing created |

### Confirmation is enforced in code, not only by routing
T2 can only be created by `commit_event`, which (a) is reachable only from the execute phase, (b) re-checks `confirmed` itself, (c) requires a still-`PROPOSED`
proposal whose base state is still current, (d) runs the Stage 2 atomic SAVEPOINT. Natural-language requests can never self-confirm (`confirm` is rejected); the structured path may set `confirm:true`.
Tests cover: unconfirmed execute phase, direct call of the commit guard, double confirmation, rejection, another citizen's run, stale proposals.

## 2. Natural-language interpretation (`interpretation.py`, `proposal.py`, `nlp_utils.py`)
Example: *"I lost my job, and my annual family income decreased from ₹3.5 lakh to ₹2 lakh on 2025-03-12."* The model proposes `{attribute, old_value, new_value, evidence}` via a JSON-schema
constrained call. **Deterministic code accepts a change only if**: the attribute exists in the schema; the value has the right type/range/enum; the `evidence` is a verbatim quotation from the message;
and every numeric value appears in the user's own text (lakh/crore expanded; digits of dates are excluded). Otherwise it becomes a clarification question.
* **Previous values come from the stored state**, never from the model. A user-stated previous value that disagrees with the record triggers a question; one stated when nothing is recorded is ignored with a warning.
* **Dates are never taken from the model**: only fully specified dates in the user's text (`2025-03-12`, `12/03/2025` day-first, `12 March 2025`…); relative/partial dates ("last month") are not guessed; several dates → ask.
* The event type is derived deterministically from the attributes. Output with extra fields (e.g. a smuggled date) is rejected; one repair retry with the validation error, then failure → clarification.
* Raw model output and prompts are **not stored**; the trace keeps only the validated structured result, model name, attempts and prompt version.

## 3. Local model setup (Ollama) — optional
Not verified live in the authoring environment (no Ollama available): the client is tested against a fake HTTP transport, mocked models and a stand-in server speaking the same API.
1. Install Ollama (https://ollama.com/download — Windows installer, macOS app, or `curl -fsSL https://ollama.com/install.sh | sh` on Linux).
2. Download a model that supports JSON-schema structured output, e.g. `ollama pull llama3.1:8b` (smaller: `llama3.2:3b`; alternative: `qwen2.5:7b-instruct`). Check with `ollama list`.
3. In `.env`: `OLLAMA_ENABLED=true`, `OLLAMA_MODEL=<name>`, optionally `OLLAMA_BASE_URL` / `OLLAMA_TIMEOUT_SECONDS`; restart the API.
4. `GET /api/agent/status` (or the "Report a change" page) shows whether the model is reachable and downloaded.
Without Ollama everything works; the natural-language tab explains that the structured form is available. Live tests: `OLLAMA_LIVE_TEST=1 pytest tests/test_live_llm.py` (skipped by default; check invariants, not wording).

## 4. Retrieval-augmented generation (`backend/app/retrieval/`)
Pipeline: stored/uploaded document → **extraction** (txt/md/html/PDF via pypdf; encrypted, scanned-image and empty documents are refused) → **chunking** (≈800 chars, sentence-aware, offsets preserved; chunks never cross a PDF page)
→ **embedding** → PostgreSQL (`document_chunks`, pgvector `vector(384)` + HNSW index when the extension exists, exact in-Python cosine otherwise) → **grounded answer with citations**.
Provenance kept per chunk: scheme, source id, URL, source type, **live** verification status, collection date (NULL = unknown, never guessed), document title, field, page, character span, embedding model.
* Retrieval cites evidence; it **never** verifies a source, edits a rule or changes an eligibility result (tested: statuses/rules unchanged after indexing + asking; engine modules cannot import retrieval; a rule condition can only cite a reviewed `scheme_sources` row, never a chunk).
* Evidence only supports active eligibility computation after the existing human process: reviewer verifies the source → rule row cites it → admin approves. Unverified text is labelled `candidate` in every citation and answer caveat.
* **Uncertainty**: no passage passes retrieval → explicit "documents do not contain enough evidence" (`NO_EVIDENCE`) or "no documents indexed" (`NO_DOCUMENTS`); the LLM is not even called.
* **LLM answers** (optional) are accepted only if they cite valid passage numbers and every figure in the answer appears in the cited text; otherwise the deterministic extractive answer (verbatim passages, honestly labelled as unjudged) is returned.

### Embedding backends and their honest quality
| Backend | Status |
|---|---|
| `hashing` (default) | Offline, deterministic, **lexical** (shared words, no stemming, no paraphrase). Retrieval additionally requires ≥2 exact query words (when the query has ≥2) in the passage or scheme name, because 384 hash buckets produce noisy similarities (out-of-domain queries scored ≈0.2 vs random text). |
| `sentence-transformers` (`pip install '.[embeddings]'`) | Implemented, **not verified** here (model download blocked). |
| `ollama` (`OLLAMA_EMBEDDING_MODEL=all-minilm`, 384-d) | Implemented, **not verified** live; dimension mismatch is detected and refused. |

Measured on 1,963 real catalogue chunks (query = 4 random content words of a chunk): unigrams+bigrams 0.43 recall@5 → unigrams 0.73 → unigrams + scheme-name context + term gate **0.85**.
Out-of-domain questions ("capital of australia", "how to bake sourdough bread", "quantum chromodynamics") return no evidence; sports questions do return cricket/football scheme passages, because the real catalogue contains such schemes —
lexical retrieval cannot tell "related" from "answers the question", and the extractive answer says so. Full catalogue: 3,404 schemes → 25,723 chunks, indexed in ~150 s (hashing); a query takes ~50 ms with pgvector.
Changing `EMBEDDING_DIM` requires a new migration (the vector column is fixed at 384); indexing under a different embedding model replaces that document's stale vectors.

## 5. Execution trace (`agent_runs`)
`GET /api/agent/runs/{id}` returns the summary plus `trace`: `execution_id`; `mode`; `input` (original text/structured payload and clarification answers); `llm` {used, model, attempts, status, prompt_version};
`interpretation` (validated structured result); `proposal` (event type, effective date, changes, previous/new display values, evidence quotes); `validation` {status, issues}; `confirmation` {status, by, at, via};
`states` {previous_version, current_version}; `event_id`, `state_committed`; `changed_attributes`; `dependencies_found` (per attribute: scheme, type, dependency id); `affected_schemes` with selection reasons;
`counts` {schemes_in_scope, schemes_selected, schemes_evaluated, status_changes}; `coverage`; `evaluations` (T1/T2 status, rule versions, rule status, input hash, reason codes); `transitions`; `evidence_refs`
(rule sources and retrieved passages, each with verification status); `warnings`; `errors`; `duration_ms`; `completion_status`; and `steps` (name, timestamp, duration, status, summary, error code).
No prompts, raw model output or reasoning are stored.

## 6. API
| Endpoint | Purpose |
|---|---|
| `POST /api/agent/events` | `{citizen_id, text}` **or** `{citizen_id, structured:{event_type?,changes,note?}, effective_at?, confirm?}`. → run (`awaiting_confirmation`, `awaiting_clarification`, `invalid`, `interpretation_unavailable`, or `succeeded` for structured+confirm). |
| `POST /api/agent/runs/{id}/clarify` | `{text?, effective_at?, ignore_unsupported?, structured?}` — continue after questions. |
| `POST /api/agent/runs/{id}/confirm` · `/reject` | The explicit confirmation (also resumes a run that failed after commit) / cancel. |
| `GET /api/agent/runs/{id}` · `GET /api/agent/runs?citizen_id=` | Trace / list. |
| `GET /api/agent/status` | Model availability, embedding backend, pgvector, attribute schema (no secrets). |
| `POST /api/rag/ask` | `{question, scheme_code?, verified_only?}` → grounded answer + citations + caveats, or uncertainty. |
| `POST /api/rag/index` (admin/researcher) · `POST /api/rag/sources/{id}/documents` (admin) · `GET /api/rag/stats` | Index catalogue text / add a document (text or base64, ≤5 MB) / counts. |
CLI: `python -m app.cli index-documents [--scheme CODE] [--limit N]`. Authorization mirrors Stage 2 (404 for citizens you may not access).

## 7. Threat model notes
The only untrusted text reaching the model is the user's message (and, for RAG answers, indexed documents). The model has **no tools and no write access**; its output is schema-validated and grounded
by deterministic code, and nothing it says can change state without a separate human confirmation. A prompt-injection attempt can at worst produce a proposal the user must still confirm, or a rejected/extractive answer.

## 8. Limitations
Live LLM and neural-embedding behaviour unverified here; English only; dates must be fully specified; extraction quality depends on the chosen model; hashing retrieval is lexical;
no OCR; no UI for uploading documents or indexing (API/CLI only); graph state is persisted via the database (no LangGraph checkpointer), so a crash mid-phase resumes only through `confirm`;
any user authorized for a citizen may confirm that citizen's run; LLM interpretation is not offered for non-English input.
