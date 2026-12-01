# 1–2 Day Delivery Sprint — Team Action Board

**Canonical source:** Archive A, this working copy. Archive B is a read-only fallback.  
**Current local verification:** `scripts/run_sprint_checks.py` → 196 passed, 1 deliberately deselected; selected-corpus validation 0 errors/0 warnings; Python compilation passed.

## Non-negotiable rules for the sprint

1. Do not merge Archive B into this repository.
2. Do not approve a candidate scheme rule until two people independently check its current official source and the exact supporting passage is stored.
3. Do not replace missing citizen facts with guessed defaults. Missing facts must remain `UNKNOWN`.
4. Do not claim all 50 schemes have executable rules. Three have candidate pilot rules; none are approved yet.
5. Do not spend time polishing the general chatbot, translation, crawling, document uploads or unrelated dashboards until the temporal transition demo works.

## Work allocation

### Owner / project coordinator

- [ ] Download and extract the sprint ZIP into a clean folder; preserve the two original ZIPs as backups.
- [ ] Install Python 3.11+ and Node.js 22.22.2+; start PostgreSQL 16 using the supplied Docker Compose file.
- [ ] Follow the PowerShell commands in `SPRINT_STATE_2026-11-01.md`.
- [ ] Run `python scripts/run_sprint_checks.py` from the repo root and save terminal output.
- [ ] Run Alembic migrations; start FastAPI and Vite; confirm `/docs`, login and selected-50 catalogue.
- [ ] Create one synthetic citizen and capture four transitions: newly eligible, no longer eligible, unchanged and unknown.
- [ ] Keep a single issue log. Report exact endpoint, request body, response and traceback for failures.

### Reviewer 1 — source verification

- [ ] Open official PMJJBY, PMSBY and APY source links listed in `data/curated/pilot_rule_review.md`.
- [ ] Record the actual date checked, page title, official URL and exact supporting passage for every modelled rule condition.
- [ ] Check scheme scope: new enrolment vs renewal / continued coverage; age inclusivity; eligible account type; participating financial institution; citizenship; tax-payer cutoff for APY.
- [ ] Flag any mismatch between the MyScheme CSV and the current official material. Do not silently rewrite the interpretation.

### Reviewer 2 — independent cross-check

- [ ] Independently read the official sources rather than relying only on Reviewer 1's summary.
- [ ] Recheck boundary values and date-version logic (especially APY on 30 Sep 2022 vs 1 Oct 2022).
- [ ] Compare every condition and source passage against the candidate rule file.
- [ ] Sign off only when rule scope, units, inclusive/exclusive boundaries and evidence all agree. Otherwise leave candidate status unchanged and note the disagreement.

### Frontend / integration owner

- [ ] Install frontend dependencies with supported Node version: `cd frontend; npm ci`.
- [ ] Run `npm test`, `npm run typecheck`, and `npm run build`; save complete output.
- [ ] Verify selected-50 filter and scheme detail routes.
- [ ] Verify proposal → confirmation → timeline refresh and transition result.
- [ ] Verify candidate/unverified rules never appear as authoritative; check visible `UNKNOWN` states.
- [ ] Check API errors, browser console and network panel; fix blockers before visual polish.

### Backend / data owner

- [ ] Run `alembic upgrade head` against a disposable database.
- [ ] Run `python -m app.cli validate-data` then `python -m app.cli import-data`.
- [ ] Verify 50 cohort rows appear in the database and all 50 slugs match the raw catalogue.
- [ ] Confirm only approved rules appear in dependency queries and evaluation results.
- [ ] Run full backend tests against a disposable `TEST_DATABASE_URL`, not the dev or production database.

## Time-boxed sequence

### First 2–3 hours: make it runnable

- Environment and DB setup.
- Migrations and import.
- FastAPI + frontend start.
- Run current tests and capture failures.

**Exit condition:** login works, selected 50 appear, profile can be created, and a change proposal can be submitted and confirmed.

### Next 3–5 hours: source review and one real-rule path

- Review PMJJBY, PMSBY and APY source facts in parallel.
- Add the checked passages in the review UI.
- Verify schemes and approve only those that pass the atomic approval checks.
- Test T1 and T2 manually for boundary and missing-value cases.

**Exit condition:** at least one real-scheme rule is approved through the workflow and yields a trace-backed deterministic result. If source review is incomplete, show candidate-only behavior instead of bypassing the gate.

### Remaining day 1 / day 2: complete the demonstration and evaluation

- Execute newly eligible / no longer eligible / unchanged / unknown cases.
- Capture before/after state, changed attributes, affected/pruned schemes, conditions, transition and explanation.
- Run the research harness; clearly label the existing generated-data smoke test separately from a selected-scheme experiment.
- If there is time, model additional selected schemes in priority order by temporal-event coverage and source clarity. Aim for a defensible small verified subset rather than 50 weak rules.

**Exit condition:** a reproducible, honest end-to-end demo, known limitations, and saved test outputs.

## Priority for any extra selected schemes

1. Prefer rules with direct numeric/enum profile conditions and clear official sources.
2. Next add income, age, employment, education and residence conditions with explicit units.
3. Defer difficult branches, date windows, prior-benefit exclusions and ambiguous discretionary conditions until the operators and tests exist.
4. Every rule gets passing, failing, missing-value and boundary tests before approval.

## Required evidence to show the guide

- Screenshot / JSON of the selected-50 catalogue.
- Reviewer evidence and rule approval state for each approved scheme.
- T1 and T2 snapshots for each demo scenario.
- Changed-attribute list and affected vs pruned scheme IDs.
- Condition-level evaluation trace with source attribution.
- Transition classification and explanation.
- Test command output, frontend build output, migration status and limitations.
