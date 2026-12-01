RC6 test-failure patch bundle

Contents: patched app/ and tests/ directories only. No .env, credentials, virtual environment, or database.

Apply from the Agentic_Temporal_Welfare_RC6_Universal_Final project root:

1. Make a backup of your current backend/app and backend/tests folders.
2. Extract backend_fixes_rc7.zip into the project root, allowing it to merge/overwrite backend/app and backend/tests.
   IMPORTANT: The archive paths are app/ and tests/ (not backend/app); therefore extract into the backend folder.
3. Run from the backend folder:
   python -m pytest -q

Changed files:
- tests/conftest.py: isolate default test LLM settings from developer .env; per-test monkeypatches still work.
- app/api/engine_routes.py: make full dataset the default dependency scope; selected cohort remains explicitly selectable.
- app/services/temporal_pipeline.py: include synthetic fixtures in test environment without enabling demo mode in production.
- app/agents/proposal.py: align missing-effective-date warning with documented wording.
- app/chat/service.py: preserve broad comparison passages and render is_student as student status.
- app/retrieval/store.py: serialize collected_at timestamps in UTC.
- app/retrieval/answer.py: allow a narrowly scoped, verbatim synthetic-fixture disclaimer lookup; this does not produce eligibility decisions.

Static validation: python -m compileall -q app tests passed in the patch workspace.
The full pytest suite was not executable in this Linux patch workspace because the uploaded project does not include/install pgserver; please run it in your Windows backend virtual environment and share the new summary if anything remains failing.
