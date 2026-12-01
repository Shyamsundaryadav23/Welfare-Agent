# Citizen UX redesign — first focused slice

## Goal
Make the citizen experience coherent and understandable without exposing internal implementation vocabulary, while preserving role-based access and the admin/research workspaces.

## Navigation

- Citizen primary navigation is limited to **Overview**, **Find support**, and **Explore schemes**.
- The citizen no longer gets a separate activity dropdown in the main navbar.
- The top-right account button contains account identity and links to **My profile**, **Profile history**, **Eligibility changes**, and **Update my circumstances**, followed by sign out.
- The global “Report a change” button was removed from the header. Updating circumstances is now a later action from the overview/account menu, not the first thing presented to a new user.
- Admin and researcher navigation remains role-specific; their technical workspaces are not converted into citizen language.

## Profile and privacy presentation

- The citizen overview no longer repeats the full list of profile attributes.
- Personal details, profile history, reported changes and scheme assessments are available through the account/profile area.
- The account profile query uses a cache key scoped by the authenticated user ID.
- The backend `/api/citizens` endpoint returns only the signed-in citizen's profile for the CITIZEN role. Citizen-specific detail routes continue to use the backend ownership check (`get_authorized_citizen`).
- This is a presentation simplification, not a replacement for server-side authorization. Do not weaken the backend access checks.

## Citizen-facing language

- Attribute keys are presented with human-readable labels and values.
- Eligibility outcomes, transition types and event types are mapped to plain-language descriptions.
- Citizen pages do not display rule-version IDs, reason codes, dependency-index details, raw model/provider statuses or agent internals.
- The report-change screen uses ordinary language and does not ask citizens to choose an internal event enum.
- The dashboard explains the complete citizen journey: start with a profile, see what can be checked, explore scheme information, and update the profile when life changes.
- The dashboard clearly shows the saved starting profile version and keeps the later update action secondary.
- The “Eligibility outcome changes” count excludes unchanged outcomes; the total scheme-assessment count remains separate.
- The Report a Change page explains when free-text input is unavailable because the optional language assistant is not enabled.
- The prototype disclaimer remains visible: citizen details are self-reported and scheme assessments are informational, not official government decisions.

## Files changed

- `frontend/src/layouts/AppShell.tsx`
- `frontend/src/pages/LoginPage.tsx` (new public introduction and three-step citizen onboarding)
- `frontend/src/pages/WorkspacePages.tsx`
- `frontend/src/pages/CitizensPage.tsx`
- `frontend/src/pages/ReportChangePage.tsx`
- `frontend/src/__tests__/registration.test.tsx` (updated for first-time onboarding)
- `frontend/src/__tests__/app.test.tsx` (updated service-unavailable copy)
- `frontend/src/components/RunPanel.tsx`
- `frontend/src/components/EligibilityResults.tsx`
- `frontend/src/components/ChatBubble.tsx`
- `frontend/src/pages/FindSchemesPage.tsx`
- `frontend/src/utils/citizen-display.ts` (new)
- `frontend/src/__tests__/citizen-display.test.ts` (new)
- `frontend/src/__tests__/citizen-overview.test.tsx` (updated)

## Validation

- TypeScript transpilation/syntax check passed for all modified TS/TSX and test files.
- Full `npm run typecheck`, `npm test` and production build were not completed in the authoring container because the frontend dependency installation was incomplete and the container Node version is below the project's declared Node engine requirement (`>=22.22.2`).
- Run on the target machine after installing the supported Node 22 release:

  ```powershell
  cd frontend
  npm ci
  npm run typecheck
  npm test
  npm run build
  ```

## Deliberate non-goals for this slice

- No changes to backend rule evaluation, dependency selection, LangGraph orchestration or database schemas.
- No real scheme eligibility rules were invented or approved.
- Admin and researcher diagnostic screens remain technical by design.
- This pass does not implement a new visual design system; it consolidates navigation and citizen-facing content around the existing design language.

## First-time user onboarding (RC3)

- The public entry page now explains the service before account creation.
- Registration is a three-step flow: account details, core circumstances, optional additional circumstances.
- Fields are optional. Date of birth is preferred to current age when supplied because the backend can derive age for later state dates; the form does not submit both. Residency start date is optional so residency duration can also be derived over time.
- The profile intake uses the existing backend attribute vocabulary and does not collect government IDs, bank credentials or document uploads.
- The existing `POST /api/auth/register` transaction still creates the CITIZEN account, citizen profile, initial state (T1) and first available evaluation; no new database migration was introduced.
- The registration acknowledgement is a client-side confirmation only. It is not stored as a formal consent audit record.
- See `FIRST_TIME_USER_JOURNEY.md` for the complete citizen lifecycle and `LLM_INTEGRATION_STATUS.md` for the truthful AI status and live enablement steps.

## Validation note for RC3

- Frontend tests were updated for the new onboarding and overview wording.
- Full `npm ci`, `npm test`, `npm run typecheck` and `npm run build` were **not completed in the authoring environment** because the npm registry dependency cache was incomplete. Do not treat the new UI pass as build-verified until these commands are run on the target PC with the supported Node version (`>=22.22.2`).
- No backend code or database migration was changed in this RC3 slice.
