# RC6 Query Intelligence and Scheme Assistant Architecture

## Purpose

A bounded, generalized understanding layer for welfare-domain questions. It is not an unrestricted chatbot and not an autonomous agent with arbitrary tool access. It identifies the citizen's intent, entities, topic facets, follow-up references and safe multi-intent combinations, then routes to the existing authoritative capability.

## Request path

```text
Citizen message + authenticated conversation context
                    |
                    v
        Normalize a routing-only copy
        - finite domain typo correction
        - scheme alias resolution
        - prior-scheme reference resolution
                    |
                    v
           Query Intelligence
        - deterministic intent detection
        - finite welfare-domain typo correction used for scheme alias resolution
        - profile/discovery recognition
        - all topic facets (eligibility, benefits, documents, application)
        - bounded sub-question splitting
        - multi-intent plan for supported combinations
                    |
          ambiguous? + no route
             /          \
            v            v
 Enumerated LLM       Deterministic route
 classifier           (no LLM needed)
 (fixed enum only)        |
            \            /
             v          v
              Orchestrator
                    |
     +--------------+------------------+
     |              |                  |
     v              v                  v
 Profile tool   Eligibility tool   Scheme information
 authenticated  deterministic      RAG + catalogue fallback
 read-only       rule engine        citations/provenance
     |              |                  |
     +--------------+------------------+
                    |
          Answer/evidence validation
          - citation bounds
          - numeric and requirement checks
          - material exception checks
          - candidate-source caveats
          - no personal verdict from LLM
                    |
                    v
            Unified citizen response
```

## Supported intent routes

| Intent | Authority | Allowed behavior |
|---|---|---|
| `profile_summary` | `get_citizen_profile` | Read current authenticated profile fields and state version only |
| `eligibility_check` / broad discovery | `request_eligibility_assessment` | Deterministic engine; unknowns remain UNKNOWN |
| `rule_coverage` | Active rule versions + source approval gates used by the deterministic engine | Report real-scheme rule coverage without reading or assessing the citizen profile; exclude synthetic demo fixtures |
| `scheme_info` | RAG retrieval; named-scheme catalogue fallback | Ground claims in retrieved passages or clearly labelled candidate catalogue excerpts |
| `compare_schemes` | RAG/catalogue per named scheme | Compare only available fields and disclose omissions/review state |
| `report_change` | Existing temporal proposal workflow | Propose, clarify, review, explicit confirmation, commit, verify |
| `history` | Existing state/history services | Read saved versions and transitions |
| `missing_info` | Existing assessment tool | Ask for details required by available reviewed rules |
| `explain_previous` | Previous answer only | Rephrase without adding new facts |

## Why use a bounded query planner?

- Deterministic patterns handle obvious intents reliably and cheaply.
- An LLM fallback may select only from a fixed, enumerated intent schema and may provide a bounded search phrase. It cannot call SQL, select arbitrary tools, change profile state or decide eligibility.
- A query can have multiple topics. `topics_of()` retains all recognized facets and `scheme_query_plan()` creates a bounded set of focused retrieval searches, rather than one overlong query that starves documents or application information.
- Questions asking which schemes have reviewed/approved rules use the separate `rule_coverage` route. They must not be interpreted as personal eligibility assessments.
- Student/education wording on a rule-coverage request may add a short list of real catalogue leads, explicitly labelled unreviewed and not eligibility results.
- A targeted Aadhaar mandatory/later-submission question requires direct evidence for both propositions. If retrieval cannot support both, the assistant abstains instead of returning adjacent KYC or eligibility text.
- Supported combinations (profile summary + discovery, personal named-scheme assessment + scheme information) reuse existing flows and combine their responses.
- Ambiguous follow-ups use the stored last scheme or ask the citizen to clarify; the system must not guess a referent.

## Selected-cohort breadth

- The alias map covers all 50 selected scheme slugs. Scheme aliases are resolved against a routing-normalized copy of the message, while the original wording is retained for prompts, display, and audit history. Explicit canonical names/aliases take precedence over generic token overlap so a state-specific scheme is not accidentally paired with another state's similarly named record.
- A processed catalogue record is available for all 50 selected schemes.
- Catalogue fields: details 50/50, eligibility 50/50, benefits 50/50, application 50/50, documents 48/50.
- The 200-question prompt bank contains four prompts per scheme; it is a test prompt bank, not a factual answer key.
- When named-scheme RAG is empty, incomplete across requested facets, or unavailable, populated catalogue fields are converted into candidate evidence passages and sent through the existing grounded natural-language answer validator. Accepted outputs use `catalogue_synthesis`; if synthesis is unavailable or rejected, the assistant displays exact `catalogue_extract` excerpts. If none of the requested fields exists, it returns an explicit `catalogue_missing_fields` response. It does not fill missing text, create rules, or upgrade review status.
- Catalogue excerpts are explicitly marked as research/candidate information and are cited to the stored scheme source where available.
- Chat API responses expose `llm.used`, `llm.calls`, and `meta.answer_mode`, so tests can distinguish `llm_grounded`, `catalogue_extract`, `rule_coverage`, targeted abstention, and deterministic template paths. A healthy LLM endpoint does not imply every deterministic/catalogue response called the model.

## Non-negotiable safety boundaries

1. Only the authenticated user's current profile may be read by personal tools.
2. Chat statements do not silently update saved profile attributes.
3. Eligibility outcomes come from the deterministic rule engine. The LLM may explain but cannot change the status.
4. Candidate catalogue text is not an eligibility rule.
5. Source fetching or indexing never changes source-review status or approves a rule.
6. State-changing operations use proposal → clarification as needed → review → explicit user confirmation → execute → verify.
7. If evidence is missing, show what is available and disclose the gap or abstain. Do not invent amounts, requirements, documents or deadlines.

## Current limitations

- “50-scheme support” means aliases and catalogue information are available for the selected cohort, not that all 50 have independently verified sources or executable approved rules.
- The selected cohort is not the entire 3,404-record catalogue.
- Documents text is absent for two selected records.
- The live PMSBY retrieval diagnostic previously failed to retrieve the complete disability table. The handler deliberately refuses to synthesize a complete benefit table without all required rows.
- Query-intent patterns are a deterministic first pass, not full natural-language understanding. Unclear wording uses a fixed-intent LLM classifier or a clarification response.
- Natural-language temporal change interpretation is still constrained by the finite profile schema. A request to identify affected schemes is not a claim that the citizen receives those schemes; the interpreter now rejects an inferred `receiving_schemes` update unless the citizen explicitly states a receipt fact.
- No system can truthfully answer every question when a source or approved rule is absent.


## Natural-language catalogue fallback

When a citizen names one selected scheme and indexed RAG evidence is absent, incomplete across requested facets, or unavailable, the assistant builds in-memory evidence passages from only the matching scheme's populated catalogue fields. These passages keep the actual scheme/source identifiers, field name, source URL and current review state. The existing answer generator and validators are reused; no catalogue field is promoted to verified status.

- If the model returns a validated answer, the response mode is `catalogue_synthesis` and citations point to the fields used.
- If model synthesis is unavailable or rejected, the assistant falls back to labelled catalogue excerpts (`catalogue_extract`).
- Missing facets are listed explicitly. No absent details are inferred or borrowed from another scheme.
- Candidate catalogue data can explain what is present in the stored record; it cannot decide a citizen's eligibility or establish official policy.

The offline acceptance command `python backend/scripts/scheme_assistant_coverage_smoke.py` runs all 200 demonstration prompts against the real 50-scheme resolver and topic planner. It validates query routing and facet coverage only; live database retrieval and factual answer quality still require separate evaluation.
