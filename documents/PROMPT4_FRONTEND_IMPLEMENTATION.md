# Prompt 4 frontend implementation notes

## Implemented in this update

- Role-specific navigation for CITIZEN, ADMIN, and RESEARCHER accounts.
- Frontend role gates for admin and researcher routes. Backend authorization remains authoritative.
- Citizen overview backed by real citizen, state, transition, and evaluation APIs.
- Chronological state timeline and transition history with filtering and explicit UNKNOWN handling.
- Admin overview backed by live scheme statistics.
- Catalogue/source review interface wired to existing backend PATCH endpoints. The backend still enforces who may approve a source or scheme.
- Dependency explorer backed by the stored attribute-dependency endpoint, with a readable list alternative and an explicit coverage warning.
- Research overview backed by current catalogue and dependency-coverage APIs.
- Agent trace inspection using the existing run-list endpoint.
- A live catalogue CSV export for the first 100 records; the UI states when additional records are omitted.
- Explicit unavailable states for experiment execution and metric reporting because the backend does not yet provide those capabilities.
- Civic-tech palette updates, wider responsive layout, visible focus styles, and reduced-motion support.

## Known Prompt 4 gaps

- React Flow is not installed; the dependency explorer currently uses a responsive, accessible flow-style layout and list instead of the requested React Flow canvas. Dependency installation could not complete because the npm registry was unreachable in the implementation environment.
- There is no backend profile-update endpoint, so profile editing is intentionally read-only; users can report validated events instead.
- The backend does not yet expose an eligibility explanation detail endpoint or experiment/baseline/metrics persistence APIs. Research experiments and metrics pages therefore disclose unavailability rather than rendering fake results.
- Admin can update scheme/source review status using existing APIs, but a dedicated eligibility-rule condition editor and rule-version authoring API are not present.
- Browser-level responsive and keyboard testing remains to be run in a real browser.

## Verification attempted

- TypeScript/TSX syntax transpilation using the installed global TypeScript compiler: passed with zero syntax diagnostics.
- `npm ci --ignore-scripts --no-audit --no-fund`: could not complete because npm registry requests failed with `EAI_AGAIN`; therefore frontend typecheck, Vitest, and production build could not be run after this change.

## API integrations used

- `GET /api/citizens`, `GET /api/citizens/{id}/states`, `GET /api/citizens/{id}/events`, `GET /api/citizens/{id}/evaluations`, `GET /api/citizens/{id}/transitions`
- `GET /api/schemes`, `GET /api/schemes/stats`, `GET /api/schemes/{scheme_code}`
- `PATCH /api/schemes/{scheme_code}/review-status`, `PATCH /api/schemes/sources/{source_id}`
- `GET /api/agent/status`, `GET /api/agent/runs?citizen_id=...`
- `GET /api/dependencies/{attribute}`, `GET /api/dependency-coverage`
