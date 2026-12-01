# RC5 — Citizen eligibility journey timeline

## What changed

The citizen's former **Eligibility changes** page presented a flat list of scheme transition rows. Each row contained a long explanation, so users had to infer which profile update caused it and what the previous and current outcomes were.

RC5 turns that page into **My eligibility journey**:

- Events are displayed chronologically from the original starting profile forward.
- Each confirmed profile event appears once as a timeline entry.
- The entry shows its effective date and the date it was recorded.
- Each changed attribute is displayed as a clear `previous value → new value` pair.
- Profile version is shown beside the event when available.
- Scheme transitions are grouped under the event that triggered them, using the stored `trigger_event_id`.
- Each affected scheme shows `previous outcome → current outcome`, a short plain-language summary, and a link to scheme information.
- Candidate/unknown outcomes remain explicitly uncertain; the view does not convert them into positive or negative decisions.
- Internal rule-version IDs, source URIs, and raw backend explanation strings are not shown in the citizen timeline.
- Historical transitions without an event link are placed in a separate fallback section.

The account-menu link is now **My journey**, and the dashboard action links to the same page.

## Data contract change

`CitizenStateOut` now includes the existing database field `source_event_id`. This is an API-schema-only addition; the database column already existed. No migration is required.

The frontend `Transition` type now includes the existing `trigger_event_id` and `changed_attributes` response fields. The timeline groups scheme transitions by `trigger_event_id` rather than guessing from dates or text.

## Files changed

- `backend/app/schemas/citizen.py`
- `frontend/src/types/api.ts`
- `frontend/src/pages/WorkspacePages.tsx`
- `frontend/src/layouts/AppShell.tsx`
- `frontend/src/utils/citizen-display.ts`
- `frontend/src/__tests__/eligibility-journey.test.tsx` (new)

## Local update instructions

1. Stop the frontend and backend terminals with `Ctrl+C`.
2. Extract the RC5 patch into a temporary folder.
3. Copy the patch contents into the existing RC4 project root and replace the listed files.
4. Do not replace `.env`, `.venv`, `node_modules`, or the database.
5. No Alembic migration or bootstrap rerun is needed.
6. Restart the backend and frontend as usual.

## Manual acceptance test

Use a citizen with at least two profile states and one confirmed income event:

1. Open **My journey** from the account menu.
2. Confirm the starting profile appears first.
3. Confirm the income update appears after it.
4. Confirm the card shows `₹3,20,000 per year → ₹2,40,000 per year` (for the Rahul test record).
5. Confirm each associated scheme is nested under that income update.
6. Confirm each scheme shows the old result, new result, and a plain-language summary.
7. Confirm unknown/unapproved rules remain labelled as needing more information.
8. Confirm the scheme link opens the correct scheme page.
9. Confirm the profile history page still opens separately from the account menu.

## Verification status

- Python source compilation: passed after the API schema update.
- Database migration: not needed; no database schema changed.
- Frontend unit test added for the event-first grouping and plain-language outcomes.
- Full frontend test/build was not run in the authoring environment: its Node runtime was `v22.16.0`, below this project's declared `>=22.22.2` requirement, and dependency installation did not complete. Run `npm ci`, `npm test`, `npm run typecheck`, and `npm run build` on the development PC with the required Node version.
