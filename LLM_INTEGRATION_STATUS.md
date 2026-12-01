# LLM integration — actual status and next verification steps

## Executive status

The LLM integration is **implemented in code but disabled in the current local configuration and not yet verified against a real model**. It is not accurate to say that there is no LLM integration. It is equally inaccurate to say that live LLM functionality has been proven end to end.

The current `.env.example` and the previously configured local `.env` use:

```dotenv
LLM_PROVIDER=disabled
EMBEDDING_BACKEND=hashing
```

With `LLM_PROVIDER=disabled`, no model generation is performed. The structured event form and deterministic eligibility engine continue to work.

## Where the LLM is used

### 1. Natural-language event interpretation

`backend/app/agents/interpretation.py` uses the configured LLM to convert a sentence such as “My annual household income has fallen to ₹2.4 lakh” into proposed typed changes.

The output is constrained by a JSON schema and then checked by deterministic code:

- Attribute must exist in the backend attribute catalogue.
- Value must have the expected type, range or enum value.
- Supporting evidence must be a verbatim quote from the user's own message.
- Numeric values must be grounded in the user's message.
- Unsupported, ambiguous or contradictory values are rejected or sent for clarification.

The LLM does not save an event, change the citizen state, choose a scheme's eligibility result or bypass explicit confirmation. The deterministic temporal workflow and rule engine remain authoritative.

The standalone “Describe in your own words” option on `ReportChangePage` is displayed only when `/api/agent/status` reports the configured model as usable. With the current disabled provider, that option is intentionally unavailable.

### 2. Citizen assistant and scheme Q&A

`backend/app/chat/service.py` routes questions to bounded flows:

- Scheme information/comparison: retrieve passages from indexed scheme documents; the LLM may phrase an answer using those passages.
- Eligibility questions: the deterministic rule engine supplies the result; model wording is guarded against contradicting it.
- Report a change: creates a proposal in the existing temporal workflow; saving still requires explicit user confirmation.
- Explain previous answer: rephrases a previous response without introducing new facts.

Citations and evidence are constructed by the backend. The model is not allowed to make official eligibility decisions, create arbitrary backend tool calls, execute code/SQL or edit scheme rules.

With the model disabled, some deterministic/evidence-only fallback paths remain available. This does not mean natural-language event interpretation or fluent generated RAG answers are active.

### 3. Supported providers

The provider layer in `backend/app/agents/llm.py` supports:

- `ollama` for a local model service.
- `openai_compatible` for a hosted OpenAI-compatible chat-completions service.
- `disabled` for no model.

Credentials for hosted providers are read by the backend only and are not returned to the browser. Secrets must never be placed in frontend environment variables.

## Retrieval is separate from generation

`EMBEDDING_BACKEND=hashing` is an offline lexical embedding/search mode; it is not a neural embedding model. The repository also contains optional Sentence Transformers and Ollama embedding paths, but they require separate installation/model availability and must be tested. The existing report notes that default Hindi retrieval is limited; Hindi wording and answers must be human-reviewed.

## What has and has not been verified

The repository's `documents/LLM_INTEGRATION_REPORT.md` records:

- Provider interfaces, validation and fallback logic have automated tests using mocked/scripted responses and a stub HTTP server.
- The full test report included 673 backend tests and 50 frontend tests at the time the report was written.
- A real Ollama model was not downloaded or executed in that environment.
- English/Hindi response quality, real latency and memory consumption were not measured with a live model.
- A full browser React → FastAPI → real Ollama workflow was not executed.

Therefore the remaining task is **live integration validation**, not writing the provider layer from scratch.

## How to enable a local Ollama test later

Only do this after the local application and structured temporal workflow are stable:

1. Install and start Ollama on the backend machine.
2. Pull a model supported by the machine, initially the configured small model if resources allow:

   ```powershell
   ollama pull qwen3:1.7b
   ollama list
   ```

3. In the backend project's root `.env`, set:

   ```dotenv
   LLM_PROVIDER=ollama
   LLM_MODEL=qwen3:1.7b
   OLLAMA_URL=http://localhost:11434
   LLM_TIMEOUT_SECONDS=60
   LLM_MAX_OUTPUT_TOKENS=300
   LLM_CONTEXT_TOKENS=2048
   LLM_TEMPERATURE=0.2
   LLM_MAX_CONCURRENCY=1
   ```

4. Restart FastAPI. Check the authenticated `/api/agent/status` or `/api/chat/status` endpoint. `natural_language.usable` must be true before testing free-text event submission.
5. Test a harmless natural-language event. Inspect the proposed structured change and ensure it is not committed until the user confirms.
6. Run `scripts/run_llm_eval.py` using the documented synthetic evaluation cases. Record language correctness, citations, unsupported figures, latency, tokens and human ratings. Do not claim model quality based on mocked tests.

If the local device cannot run the model comfortably, keep `LLM_PROVIDER=disabled` for the demonstration and use the structured form. A disabled LLM is safer than a slow or unreliable model that has not been evaluated.
