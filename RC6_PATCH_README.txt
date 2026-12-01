RC6 Universal Query Intelligence Fix
====================================

This is a targeted patch for the existing RC6 Universal Scheme Assistant release.
It replaces only backend chat/query-intelligence files, focused tests, and the
architecture note. It does NOT contain or replace .env, database files, Python
virtual environments, frontend dependencies, or user data.

APPLY
-----
Extract this ZIP directly into the existing project root:
  Agentic_Temporal_Welfare_RC6_Final_Demo_Release

Allow the 7 existing files under backend/ and docs/ to be overwritten.
Do not extract into the backend/ folder itself; extract into the project root.

No database migration, bootstrap, reseed, or frontend rebuild is required.

VERIFY (PowerShell, from the backend directory)
-----------------------------------------------
.\.venv\Scripts\Activate.ps1
python -m pytest --noconftest --no-cov -q tests\test_query_intelligence.py tests\test_chat_units.py

Expected: 89 passed, 2 skipped (test totals can vary by installed optional
components, but there should be no failures).

The running API started with --reload should reload when the patched Python
files are extracted. If it does not, stop only the backend terminal with
Ctrl+C and start it again from backend with:
  python -m uvicorn app.main:app --reload --port 8000

The frontend can remain running.

WHAT CHANGES
------------
- Separates reviewed-rule coverage questions from personal eligibility checks.
- Reports real-scheme authoritative rules, non-authoritative candidate rules,
  and catalogue-only records; synthetic fixtures are excluded.
- Adds student/education catalogue leads as unverified research leads only.
- Recognizes Aadhaar mandatory/later-submission questions as document questions.
- Requires direct evidence for both Aadhaar propositions; otherwise abstains
  rather than answering from unrelated KYC/eligibility text.
- Exposes per-response `llm` usage and `meta.answer_mode` in the chat API JSON.
- Adds regression tests and updates the architecture document.
