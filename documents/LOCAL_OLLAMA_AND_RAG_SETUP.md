# Local Ollama and RAG setup (Windows / VS Code)

This guide is for the existing local installation. It assumes the FastAPI backend, PostgreSQL database and frontend already run correctly. Do not rerun database bootstrap or migrations merely to enable Ollama or index documents.

## A. Enable the local language model

1. Install Ollama for Windows from the official Ollama website and make sure its local service is running.
2. Open a new PowerShell window and download the project-configured model:

```powershell
ollama --version
ollama pull qwen3:1.7b
ollama list
```

3. Edit the **root** `.env` file (not `.env.example`) and set:

```dotenv
LLM_PROVIDER=ollama
LLM_MODEL=qwen3:1.7b
OLLAMA_URL=http://localhost:11434
LLM_TIMEOUT_SECONDS=60
LLM_MAX_OUTPUT_TOKENS=300
LLM_CONTEXT_TOKENS=2048
LLM_TEMPERATURE=0.2
EMBEDDING_BACKEND=hashing
```

Keep the existing database URL, secret key, CORS and demo credentials unchanged. Never share `.env` or API keys.

4. Restart the backend process. Open `http://localhost:8000/docs` and inspect `GET /api/agent/status`. A usable local model should report `natural_language.enabled=true`, `natural_language.usable=true`, and the expected model name. If it is false, inspect the `detail` field and verify `ollama list` includes the exact model tag.
5. Test the assistant with a clearly grounded sentence such as “My annual household income has fallen to 2.4 lakh.” The assistant should show a parsed proposal. Verify the old value comes from the saved profile. Confirm only after reviewing it. Check `llm.used` / run trace to establish the LLM was actually called.
6. Also test an ambiguous sentence and an unsupported attribute. The model must ask for clarification or use the structured fallback; it must not invent a value or modify the profile without explicit confirmation.

If the machine cannot run the 1.7B model reliably, try the lower-memory model `qwen3:0.6b` by changing `LLM_MODEL` and running `ollama pull qwen3:0.6b`. Record the model and hardware used in the experiment report; do not compare model results without recording the configuration.

## B. Index selected-scheme catalogue text (smoke test, not official documents)

The project now exposes this admin/researcher endpoint:

`POST http://localhost:8000/api/rag/index-selected-cohort`

Use Swagger (`http://localhost:8000/docs`) while signed in as an admin or researcher. Authorize with the bearer token, then execute the endpoint. It finds schemes tagged `research_cohort_50` and indexes the existing `details`, `benefits`, `eligibility_text`, `application_process` and `documents_text` fields against the recorded scheme source. It is idempotent for unchanged text/model.

Important limitations:
- This indexes existing catalogue fields. It does not download the official source URL or fetch a PDF.
- The source's current review status is preserved (usually candidate/unverified).
- Retrieval from imported catalogue text must display the unverified-catalogue caveat.
- Indexing does not approve an eligibility rule or verify a source.

After indexing, check `GET /api/rag/stats` and ask the APY scheme page a question such as “What documents are mentioned in the catalogue entry?”. The response should cite the indexed passage and clearly label its source status. If the source text does not answer the question, the system must still say it cannot answer rather than guessing.

## C. Ingest an official PDF or official page text

The authenticated Admin-only endpoint is:

`POST /api/rag/sources/{source_id}/documents`

It accepts exactly one of:
- `text`: extracted page text / official source text, plus `media_type` such as `text/plain` or `text/html`;
- `content_base64`: the original PDF bytes encoded as base64, plus `media_type: application/pdf`.

The `source_id` is obtained from the scheme detail response (`GET /api/schemes/{scheme_code}`) under `sources[].id`. The source record must already exist and should point to the correct official source. Use the exact source record for the document being uploaded.

For PDFs, send the original PDF bytes as base64. The backend extracts text, chunks it, creates embeddings and stores page/source metadata. For a web page, use a reviewed text extract rather than having the server fetch arbitrary URLs. This avoids server-side request forgery and keeps source collection under human control.

The endpoint returns a document ID and chunk count. It explicitly does not verify or approve the source. A second team member must inspect the actual official source, compare the extracted passage with the proposed conditions, and update source/rule review status through the admin review process. Only after approval may it support authoritative eligibility evaluation.

## D. What to capture for evaluation

For each model/RAG run, record:
- model and exact tag;
- embedding backend/model;
- indexed document ID, scheme code, source URL, source verification status, and collection date;
- question and retrieved citation snippets;
- whether the answer was supported, declined, or fell back to extractive passages;
- latency and whether the LLM was used.

Never report “RAG works” merely because chunks were indexed. Test retrieval relevance, citation correctness, unsupported questions, unverified source warnings and hallucination refusal.
