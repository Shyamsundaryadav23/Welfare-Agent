# Open this first — RC6 Universal Scheme Assistant

This archive contains the integrated Query Intelligence layer and broader 50-scheme catalogue demonstration. No separate patch installer is required.

## If you already have the RC6 `welfare` database

1. Read [`UNIVERSAL_SCHEME_ASSISTANT_SETUP.md`](UNIVERSAL_SCHEME_ASSISTANT_SETUP.md).
2. Copy your private `.env` from your existing RC6 project into this extracted project root.
3. Do not bootstrap, reseed or re-import the existing populated `welfare` database.
4. Start the FastAPI backend and React frontend using the setup guide.

## If this is a fresh database/machine

Follow [`LOCAL_SETUP_VSCODE.md`](LOCAL_SETUP_VSCODE.md) end-to-end. Create a new database and environment; do not reuse credentials from someone else's machine.

## Scheme Assistant demonstration

- [`docs/QUERY_INTELLIGENCE_ARCHITECTURE.md`](docs/QUERY_INTELLIGENCE_ARCHITECTURE.md) — how query understanding and routing work.
- [`data/demo/SCHEME_ASSISTANT_TEACHER_DEMO_GUIDE.md`](data/demo/SCHEME_ASSISTANT_TEACHER_DEMO_GUIDE.md) — 8–10 minute demonstration across multiple sectors/schemes.
- [`data/demo/scheme_assistant_demo_queries.json`](data/demo/scheme_assistant_demo_queries.json) — 200 query prompts (four per selected scheme, not a factual answer key).
- [`evaluation/reports/scheme_cohort_coverage_audit.json`](evaluation/reports/scheme_cohort_coverage_audit.json) — selected-50 aliases and catalogue-field audit.

## Final checks and limitations

Use [`FINAL_RELEASE_CHECKLIST.md`](FINAL_RELEASE_CHECKLIST.md) and [`FINAL_RELEASE_MANIFEST.md`](FINAL_RELEASE_MANIFEST.md). The 50-scheme cohort provides catalogue exploration, not 50 approved eligibility rules. Candidate records remain unreviewed; PMSBY disability-table retrieval remains an explicit known limitation. Never present candidate or synthetic results as official government eligibility decisions.

Keep `.env`, passwords, API keys and real citizen data private. Never run DB-backed tests against the existing `welfare` database; use a separate disposable test database.
