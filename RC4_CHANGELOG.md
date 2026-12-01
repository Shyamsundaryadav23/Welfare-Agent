# RC4 change log

Based on the team's first-time-citizen test report and subsequent screenshots.

## Core fixes
- Effective-date handling: optional date now defaults to report time; selecting today serializes the current local instant rather than UTC midnight; past dates preserve local timezone semantics.
- Registration: requires DOB or age, State/UT, and an income amount or explicit unknown/prefer-not-to-say choice; validates dates/numbers before advancing.
- Research cohort: Selected 50 filter is researcher/admin-only in the UI and protected by a backend 403 for citizens.
- Rule explanation: AND/OR/NOT group context is attached to condition traces and explained in citizen assessment cards. Demo Livelihood Grant is correct under its NOT-group rule; the presentation now explains this.
- Profile activity: initial_state is labelled as the starting profile, not a user-reported change.
- Assistant: optional date in structured fallback; specific disabled-model explanation replaces generic error text.
- Scheme Q&A: if no documents are indexed, the UI shows existing recorded scheme source links and their review status without implying that they are indexed/verified.
- RAG: added admin/researcher `POST /api/rag/index-selected-cohort` for indexing the existing catalogue fields from the selected research cohort. It does not fetch official documents or approve sources/rules.
- Dashboard: more precise assessment-scope wording and outcome-change metric.

## Verification performed in this authoring environment
- Python `compileall` passes for backend app, migrations and tests.
- Direct Python checks pass for optional-date defaulting, India-local date-only interpretation, and AND/OR/NOT evaluation of the synthetic livelihood rule.
- Full pytest could not start because `pgserver` is unavailable in this authoring environment; this is an environment blocker, not a test pass.
- Frontend dependencies are not installed in this authoring environment; Vitest, TypeScript and production build have not been run here.
- Live PostgreSQL, real Ollama inference and browser end-to-end behaviour must be checked on the team's Windows machine.

See `documents/RC4_IMPLEMENTATION_AND_ACCEPTANCE.md` and `documents/LOCAL_OLLAMA_AND_RAG_SETUP.md` for the full acceptance list and local verification steps.
