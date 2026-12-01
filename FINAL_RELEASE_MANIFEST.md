# RC6 Universal Scheme Assistant — Final Release Manifest

**Project:** Agentic Temporal Reasoning for Government Welfare Scheme Eligibility  
**Release:** RC6 Universal Scheme Assistant  
**Consolidated:** 5 November 2026  
**Purpose:** Integrated academic/demo release with broader welfare-domain query understanding, selected-cohort scheme exploration, temporal profile history, and evidence-grounded answers.

## Start here

1. Read [`UNIVERSAL_SCHEME_ASSISTANT_SETUP.md`](UNIVERSAL_SCHEME_ASSISTANT_SETUP.md) if you already have the RC6 PostgreSQL `welfare` database and `.env`; it explains how to reuse them without re-seeding.
2. Read [`LOCAL_SETUP_VSCODE.md`](LOCAL_SETUP_VSCODE.md) only for a genuinely fresh machine/database setup.
3. Read [`docs/QUERY_INTELLIGENCE_ARCHITECTURE.md`](docs/QUERY_INTELLIGENCE_ARCHITECTURE.md) for the new routing and capability design.
4. Follow [`data/demo/SCHEME_ASSISTANT_TEACHER_DEMO_GUIDE.md`](data/demo/SCHEME_ASSISTANT_TEACHER_DEMO_GUIDE.md) for an 8–10 minute demonstration using more than APY/PMJJBY/PMSBY.
5. Use [`FINAL_RELEASE_CHECKLIST.md`](FINAL_RELEASE_CHECKLIST.md) for verified test results, target-machine checks, and deployment boundaries.

## What is implemented

### Query Intelligence layer

- A bounded query-understanding/planning layer runs before the existing chat orchestrator.
- It extracts the primary intent, scheme aliases, topic facets, supported multi-intent combinations, bounded subquestions, follow-up references, profile-summary requests, and broad scheme-discovery requests.
- A finite welfare-domain typo normalizer is used only on a routing/search copy; the original citizen wording remains in history and answer prompts.
- Ambiguous input can use an LLM classifier constrained to a fixed intent enum. The LLM cannot choose arbitrary tools, execute SQL, change saved profile values, or determine eligibility.
- Multi-part and multi-facet scheme questions are decomposed into bounded, focused retrieval requests so one topic is less likely to starve another.

### Existing authoritative capabilities reused

- **Profile summary:** authenticated, least-privilege `get_citizen_profile`; returns saved profile attributes and state version only. It does not expose identity credentials or invent missing values.
- **Scheme discovery/personal eligibility:** deterministic assessment tool and rule engine. Missing conditions remain `UNKNOWN`; only reviewed/approved structured rules may produce authoritative personal eligibility results.
- **Named scheme information/comparison:** scheme-scoped RAG, with a read-only catalogue-excerpt fallback when evidence is unavailable or incomplete. Catalogue fallback is explicitly marked candidate/research material and does not create or approve rules.
- **Temporal profile updates:** existing proposal → clarification (if needed) → review → explicit confirmation → commit → verify workflow. Asking which scheme assessments may be affected does not imply that the citizen is currently receiving those schemes.
- **History:** existing saved state versions and transition services.

### Selected-cohort demonstration breadth

- 50 selected scheme catalogue records have matching aliases in the resolver.
- The processed catalogue has details, eligibility, benefits and application fields for 50/50 selected records; document text is present for 48/50.
- A 200-question prompt bank provides four demo prompt forms per selected scheme.
- `backend/scripts/scheme_assistant_coverage_smoke.py` validates all 200 questions against the 50-scheme resolver, intent planner and requested topic facets without database writes or LLM calls.
- `backend/scripts/scheme_assistant_live_eval.py` provides an opt-in read-only live evaluator for one question per scheme or the complete 200-prompt bank. It records actual answer modes, citations, source statuses, missing facets and runtime failures; it never persists chat messages or changes scheme/profile/rule state.
- The teacher guide covers varied areas: pensions/social protection, agriculture, housing, maternal support, clean cooking, internships, skills, scholarships, and state schemes. Examples include PM Kisan, PMAY-U, PMMVY, Ujjwala 2.0, PM Internship, PM Vishwakarma, PM-USP, NSAP, Ladki Bahin, Lakshmir Bhandar, New Swarnima and Madhu Babu Pension.
- Candidate catalogue data allows broader named-scheme exploration for a demo. It is not evidence that 50 schemes have verified documents or executable approved eligibility rules.

### UI and demonstration experience

- Public introduction and three-step citizen onboarding remain included.
- Citizen overview retains the refreshed profile hero, journey guidance, compact KPIs, saved profile version, scheme assessments, and recent changes.
- Scheme Assistant landing includes starter prompts for saved profile, relevant-scheme discovery, named schemes, comparisons and multi-part questions.
- Additional sector-labelled scheme prompt chips expose more of the selected cohort rather than presenting only APY/PMJJBY/PMSBY.
- Supporting evidence remains grouped and collapsible, with source titles, excerpts, links and candidate/review status.
- Candidate catalogue examples have a visible research-use caveat; the UI does not imply that a catalogue entry is an approved rule.

## 5 November enhancement in this build

- Named-scheme catalogue fallback now uses the same evidence-bounded natural-language answer generator and validation guards as document RAG. Accepted answers are marked `catalogue_synthesis`; if generation is unavailable or rejected, the system displays the exact stored excerpts as `catalogue_extract`.
- If the requested catalogue facet is absent, the assistant now returns an explicit `catalogue_missing_fields` response rather than a generic empty result or an invented answer.
- Scheme resolution prefers explicit aliases/full names over generic token overlap. The 200-query benchmark confirms that each selected prompt resolves to one expected scheme; a regression covers the Haryana/UP Divyang pension name collision.
- The fast sprint runner is read-only by default. Cohort regeneration is available only via an explicit `--prepare-selected-cohort` flag.

## Verification performed in the release worktree

The read-only command `python scripts/run_sprint_checks.py` completed successfully. It validated the existing processed catalogue and did not prepare/reseed data or access PostgreSQL.

| Check | Result |
|---|---:|
| Processed catalogue validation | 0 errors, 0 warnings (3,397 schemes) |
| Fast deterministic backend unit suite | **326 passed, 3 skipped, 1 deselected** |
| Query Intelligence smoke | **18/18** |
| All selected-cohort demo prompts | **200/200** resolved to the expected scheme; 0 failures |
| Selected cohort / aliases | **50/50** catalogue matches and **50/50** aliases |
| Multi-facet prompts in the 200-prompt bank | 103 |
| Topic facets detected | eligibility 106 · benefits 59 · documents 100 · application 100 |
| Catalogue field coverage | details/eligibility/benefits/application 50/50 each; documents 48/50 |
| RAG answer-quality smoke | **12/12** |
| Decimal-formatted amount regressions | **3/3** |
| Python compilation | Passed |

The 3 skipped tests include paths requiring LangGraph; the current packaging environment does not have `langgraph` installed, although the backend dependency specification includes `langgraph>=1.0`. The one deselected test exercises a review-state/idempotency path with database mutation risk. The natural-language catalogue synthesis integration test is present but skipped in this environment because it imports the ChatService/LangGraph stack. Run the focused Query Intelligence tests again after installing the complete backend dependencies on the Windows machine. The live 50/200-prompt evaluator was not run here because this packaging environment does not contain the user's PostgreSQL database or configured Ollama service.

The 200-prompt benchmark validates scheme resolution, intent routing and requested-facet query planning. It does **not** call Ollama, access PostgreSQL, retrieve live passages, or score factual answer correctness. This is evidence of cohort-wide routing/planning coverage, not proof that every live answer is correct or complete.

The natural-language catalogue fallback now works as follows: populated scheme catalogue fields are converted to in-memory candidate evidence passages and passed through the same grounded answer validator as document RAG. Accepted responses use `meta.answer_mode="catalogue_synthesis"`; if the model is unavailable or its answer is rejected, the UI receives `catalogue_extract` source excerpts. If none of the requested fields exists, the assistant returns a clear missing-information response (`catalogue_missing_fields`) rather than inventing an answer. This code path still requires live Ollama/LLM acceptance testing on the target machine.

## Not verified in this packaging environment

- Full frontend `npm ci`, `npm run typecheck`, `npm test`, and `npm run build`. This environment had Node.js 22.16.0; the frontend package declares Node.js `>=22.22.2`.
- Full PostgreSQL-backed backend integration suite and live browser-to-PostgreSQL acceptance. The single DB-dependent test was not run against a real disposable `TEST_DATABASE_URL` here.
- Docker image build, Compose startup, health checks, and deployment.
- Target-machine Ollama/model generation. RAG/helper tests and query orchestration tests do not certify every LLM-generated answer as factually correct.

See [`FINAL_RELEASE_CHECKLIST.md`](FINAL_RELEASE_CHECKLIST.md) for commands to complete these checks on the Windows machine.

## Known limitations — disclose during the demo

1. **50 selected schemes means catalogue and alias coverage, not 50 approved eligibility rule sets.** The selected catalogue records remain candidates. The real APY/PMJJBY/PMSBY pilot rules also remain candidate until independent source review and approval. Do not present their candidate assessments as official eligibility outcomes.
2. The processed catalogue contains 3,397 scheme records in this release. These records are candidate/unverified. The selected cohort is not the entire catalogue.
3. Two selected records lack catalogue document text. The assistant should disclose missing fields.
4. **PMSBY disability table retrieval:** the live diagnostic previously retrieved the death-benefit row but not the total- and partial-disability rows at `k=5` or `k=10`. The deterministic handler correctly abstains from generating a complete benefit table without all rows. Do not invent or manually combine missing amounts.
5. Natural-language catalogue synthesis improves readability of stored candidate fields, but it does not independently verify those fields or make them current official policy. Treat `catalogue_synthesis` and `catalogue_extract` responses as research material; check the issuing authority before relying on terms, dates, amounts or application instructions.
6. The finite typo normalizer is not a universal spell-checker. Unrecognized/ambiguous queries can reach the fixed-intent LLM classifier or a clarification response.
7. The query planner is bounded and welfare-domain focused. It cannot truthfully answer arbitrary off-domain questions or questions for which no adequate evidence/approved rule exists.
8. Temporal changes remain constrained by the finite profile schema and available dependency definitions. It can identify affected existing rules; it cannot infer that a citizen receives a scheme merely because they ask which schemes may be affected.
9. LLM grounding and answer checks are conservative heuristics, not a formal proof of entailment. Abstention is preferable to unsupported claims.

## Database, credentials and release hygiene

- The archive includes `.env.example`, not a private `.env`, API key, password, or database credential.
- Copy the private `.env` from your existing RC6 environment only to your local extracted project. Never upload or share it.
- No `welfare` database dump, citizen data dump, PostgreSQL data directory, SQLite database, private key, virtual environment, or `node_modules` directory is included.
- Do not run bootstrap/reseed commands against the existing populated `welfare` database. Follow the reuse instructions in `UNIVERSAL_SCHEME_ASSISTANT_SETUP.md`.
- DB-backed tests can truncate tables. Use a separate disposable PostgreSQL database in `TEST_DATABASE_URL`; never point it at the existing `welfare` database.
- The system is an academic decision-support research prototype, not an official government service or official eligibility determination.
