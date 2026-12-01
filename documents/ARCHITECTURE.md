# Architecture notes (Stage 1)

## Data model (PostgreSQL, 19 tables, Alembic revisions `0001`–`0003`)
`users` · `citizens` · `source_documents` · `event_proposals` · `rule_groups` · `citizen_states` · `citizen_events` · `schemes` · `scheme_sources` · `eligibility_rules` ·
`rule_conditions` · `scheme_dependencies` · `eligibility_evaluations` · `eligibility_transitions` ·
`explanations` · `document_chunks` · `agent_runs` · `experiment_configs` · `experiment_results`.

Key decisions
* **Immutable history.** `citizen_states` and `citizen_events` have a `BEFORE UPDATE OR DELETE` trigger that raises,
  so immutability holds even for raw SQL. States are versioned (`UNIQUE(citizen_id, version)`), appended under a row lock.
* **Bitemporal.** `valid_from` / `effective_at` = when true in the world; `recorded_at` = when the system learned it.
* **Rule versioning.** Rules are versioned rows; evaluations store both `rule_id` and a denormalised `rule_version`.
* **Dependencies are explicit edges** (`rule_input`, `exclusion`, `prerequisite`) so Stage 2 can select affected schemes
  from a changed attribute without scanning every scheme.
* **Enums as VARCHAR + CHECK** (not native PG enums) to keep migrations simple.
* **Embeddings** are a JSONB array placeholder; switch to a pgvector column in the retrieval stage.
* `data_origin` separates imported catalogue, synthetic fixtures and manual records.

## Security
Argon2id hashes; JWT (HS256, expiry, `sub` + `exp` required); the user's **role and active flag are re-read from the
database on every request** (token claims are not trusted); constant-work login to blunt user enumeration;
citizen-scoped routes return 404 for unauthorised access; ORM-parameterised queries with LIKE-wildcard escaping;
CORS limited to configured origins; API docs disabled when `ENVIRONMENT=production`; `SECRET_KEY` has no usable default.

## Stage 2 additions
See `STAGE2_ENGINE.md`. Rules are `eligibility_rules` (versions) → `rule_groups` (stored AND/OR/NOT tree) → `rule_conditions` (typed, unit-checked, source-linked).
Migration `0002` converts Stage 1 flat rules into explicit root groups (`ALL`→`AND`, `ANY`→`OR`), preserving data.

## Stage 3 additions
See `STAGE3_AGENTS_RAG.md`. `source_documents` + enriched `document_chunks` (provenance, page/char spans, optional pgvector `embedding_vec vector(384)` + HNSW, created by raw SQL in migration `0003` and deliberately unmapped);
`agent_runs` gained mode, proposal link, initiator, LLM info, duration and the statuses `awaiting_clarification`, `awaiting_confirmation`, `interpretation_unavailable`, `invalid`, `rejected`.

## Planned (not built)
Research evaluation against baselines (e.g. LLM-only and RAG-only eligibility answers) on synthetic citizens and verified schemes.
