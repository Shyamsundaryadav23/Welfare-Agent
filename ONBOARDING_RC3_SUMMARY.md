# Onboarding RC3 summary

## Purpose

The platform previously led with the later “Report a change” action. RC3 corrects the user journey so a completely new visitor first understands the service, creates an account, builds a starting profile and receives an initial assessment. Only after that does reporting changes become a normal next action.

## Frontend changes

- `/login` now gives first-time visitors a plain-language introduction and sign-in/create-profile choices.
- New citizen registration is a three-step wizard:
  1. Account credentials.
  2. Core circumstances (date of birth or age, state, residency start date, residence type, Indian citizenship, household income and household size).
  3. Optional additional details (gender, marital status, student/education/employment, social category, disability, BPL, agricultural land and pregnancy/lactation).
- All welfare profile attributes are optional. Date of birth takes precedence over manually entered age; only one is submitted. The backend derives age and residency duration from raw dates as of each state date.
- The registration acknowledgement explains self-reported/informational use. It is a UI acknowledgement, not a persisted consent audit record.
- The citizen dashboard now explains the full journey and confirms the starting profile version.
- The global header no longer foregrounds “Report a change”. Updating circumstances is available from the overview and account menu.
- The Report a Change page explains why free-text input is not available when the optional language assistant is disabled.

## Backend and database

No backend implementation or database migration was changed in this slice. The existing `/api/auth/register` already creates the citizen, initial state (T1), and first available assessments transactionally. The new UI sends values using the existing attribute contract.

## LLM status

LLM code exists for natural-language event interpretation and citizen Q&A/RAG. The current configuration is `LLM_PROVIDER=disabled`, so free-text event interpretation is unavailable. Live Ollama/hosted-model integration and answer quality are not proven. Read `LLM_INTEGRATION_STATUS.md` before enabling it.

## Validation

- Static contract check: all 18 UI-mapped attribute names exist in the backend attribute schema.
- No backend files or migration files changed.
- Full frontend tests/typecheck/build were not run in the authoring container because package dependencies could not be fetched from npm. Run them on the target PC after upgrading Node to >=22.22.2:

  ```powershell
  cd frontend
  npm ci
  npm run typecheck
  npm test
  npm run build
  ```

- This ZIP does not contain `.env`, `.venv`, `node_modules` or database files.
