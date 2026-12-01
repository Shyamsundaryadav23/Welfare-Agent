# Welfare Eligibility Platform — Sprint State and 1–2 Day Completion Plan

**Project:** Agentic Temporal Reasoning for Government Welfare Scheme Eligibility  
**Working baseline:** Archive A (`agentic-temporal-welfare-llm.zip`)  
**Sprint snapshot:** 1 November 2026

## 1. What is now integrated in this working copy

- The team's `selected_50_schemes.csv` is stored at `data/raw/selected_50_schemes.csv`.
- `scripts/prepare_selected_cohort.py` now runs as one idempotent operation: validates the 50-to-3,397 catalogue join, rebuilds candidate catalogue rows, restores the explicitly authored three-scheme pilot rules and sources, and writes the cohort manifest / attribute inventory.
- The selected-50 cohort can be filtered in the catalogue UI and is now the default scope for non-demo temporal transition runs and dependency coverage. Demo mode keeps synthetic fixtures available.
- Three real-scheme *candidate* rule sets are represented in the processed data: PMJJBY, PMSBY and APY. APY has two rule versions split at 1 October 2022 for the new-account income-tax-payer restriction.
- Every pilot rule, condition, source and dependency remains `candidate`. No real eligibility result is authoritative until the scheme, source passage, rule and matching dependency records pass human review and an administrator approves the rule.
- The evaluator now blocks an otherwise approved rule if a condition's source is missing, no longer verified/approved, has no URL, or has no supporting passage. The result is `UNKNOWN`, not an ungrounded eligibility decision.
- Date of birth and residency start date are supported as raw state values. Completed age and residency years are derived for each snapshot. A structured `clock_tick` event advances the as-of date without letting a user directly edit derived attributes; it is deliberately excluded from the ordinary attribute-change selector.
- Offline tests cover PMJJBY/PMSBY candidate age interval logic, APY's policy-version boundary, missing values, derived time attributes, source-authority blocking, selected-cohort SQL scoping and the data-preparation path.
- Pilot official-source records are now seeded with a blank supporting-passage field. Reviewers must capture the exact official text; a paraphrase is not accepted as evidence.
- APY's 18–40 candidate age interval is not yet day-precise: the current age attribute is completed calendar years, while the PFRDA FAQ states that joining is allowed through the 40th birthday. Do not approve the APY age condition until this is represented and boundary-tested exactly.

## 2. Verified checks in the authoring workspace

Run from the repository root:

```bash
python scripts/run_sprint_checks.py
```

Latest observed result:

- Selected cohort join: 50/50 IDs, slugs, names and eligibility text match the raw catalogue.
- Catalogue: 3,397 unique candidate scheme records.
- Sources: 3,400 source rows (catalogue candidates plus three official-source pilot records).
- Candidate rules: 4 versions, 11 conditions, 8 dependencies across PMJJBY, PMSBY and APY.
- Attribute inventory: 77 distinct labels in the selected-50 metadata; 6 exact key matches with the backend vocabulary; 71 labels still need explicit semantic mapping or review.
- Dataset validation: 0 errors, 0 warnings.
- Python compilation: passed.
- Fast deterministic test set: **196 passed, 1 deliberately deselected** (the deselected case requires database import integration).

The test result above does **not** mean PostgreSQL migrations, database-backed API tests, live Ollama generation, or the frontend production build have passed in this authoring environment.

## 3. What remains blocked or unfinished

### Must complete for a credible real-scheme demonstration

1. Run the project on a team machine with Docker/PostgreSQL and Node.js 22.22.2 or newer.
2. Verify the PMJJBY, PMSBY and APY source page, exact eligibility wording, new-enrolment scope, units/boundaries and effective date with two team members.
3. In the admin review workflow, store the reviewer-approved source passage, mark the source and scheme verified, then have an administrator approve each pilot rule. Do not approve by copying candidate text without checking the live official source.
4. Create synthetic citizen profiles and execute a minimum of four cases: newly eligible, no longer eligible, unchanged, and unknown due to a missing input.
5. Show the changed attributes, affected-scheme set, T1/T2 condition traces, transition class, supporting source and coverage disclosure.

### Important but may be narrowed for the deadline

- Only three of the selected 50 currently have candidate structured rules. The other 47 are not yet modelled. Do not claim all 50 have executable or verified rules.
- The selected CSV has 77 distinct `key_attributes` labels. Only six match backend keys exactly. The other 71 need semantic mapping. Do not perform global string replacement or assume that superficially similar income/residency/land labels are equivalent.
- The roadmap's complex conditions (OR branches, age-at-marriage, 270-day windows, residency-duration thresholds, prior-loan exclusions and clock-derived windows) need additional operators and source-specific modelling. Do not claim they are all implemented merely because basic date-derived age/residency is now supported.
- The existing research experiment harness is synthetic smoke-test infrastructure, not yet a final, representative evaluation on 50 approved real-scheme rules. Extend it only after the rule set is verified and stable.
- Full live LLM evaluation still requires Ollama and a model to be installed and exercised; mocked provider tests do not establish live model accuracy.

## 4. Division of work — recommended

### Project coordinator / you

- Own the canonical Archive A working folder and do not merge Archive B wholesale.
- Run the local setup and the commands in Section 5.
- Create one test citizen with a dated profile and run the four demonstration cases.
- Capture screenshots or response JSON for: profile T1, confirmed event, T2, selected dependencies, transitions and source-backed explanation.
- Keep a single issue list; reject unrelated UI work until the main transition path works.

### Reviewer 1 — official-source and rule review

For PMJJBY, PMSBY and APY, independently open the supplied official URL, record the checked date, and confirm each condition and its scope. Note any contradiction between the MyScheme text and the current official scheme page. Paste the exact short supporting passage into the admin review screen.

### Reviewer 2 — independent cross-check

Re-read the official page without relying only on Reviewer 1's notes. Check age boundary inclusivity, individual/single/joint account wording, account type, auto-debit/consent treatment, and APY's 1 October 2022 restriction. Record disagreements instead of silently resolving them.

### Frontend / integration teammate

- Install dependencies with the required Node version.
- Run `npm test`, `npm run typecheck` and `npm run build`.
- Check the selected-50 filter, rule/source review screen, event proposal/confirmation and timeline refresh.
- Report exact failing test names and browser-console errors; do not just say “frontend works.”

## 5. Local setup and acceptance commands

### Windows PowerShell

Use Node.js **22.22.2 or newer** (the lockfile includes dependencies that reject older 22.x versions). Use Python 3.11 or newer.

```powershell
# From repository root
Copy-Item .env.example .env
# Edit .env: set POSTGRES_PASSWORD, DATABASE_URL (same password), and SECRET_KEY (32+ chars)

# Start PostgreSQL 16 (pgvector image)
docker compose up -d db
docker compose ps

# Backend
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic upgrade head
python -m app.cli create-admin --email admin@example.com
python -m app.cli build-data
cd ..
python scripts/prepare_selected_cohort.py
cd backend
python -m app.cli validate-data
python -m app.cli import-data
uvicorn app.main:app --reload --port 8000
```

In a second terminal:

```powershell
cd frontend
npm ci
npm test
npm run typecheck
npm run build
npm run dev
```

The API docs should be at `http://localhost:8000/docs`; the frontend should be at `http://localhost:5173`.

### Full backend tests

Once PostgreSQL/Docker and `pgserver` are installed by `pip install -e ".[dev]"`:

```powershell
cd backend
pytest -q
```

If this fails, retain the complete first traceback and the exact failing test names. Do not reset the database or delete volumes to “fix” tests without checking migration state first.

## 6. Human review sequence in the application

For each pilot scheme:

1. Open the scheme from the **Selected 50 cohort** catalogue filter.
2. Open its official source link in a new tab; compare the current official wording with the candidate rule and the MyScheme eligibility description.
3. In Admin / catalogue review, replace the source note with the exact relevant source passage and set the source to `verified` only after checking it.
4. Set the scheme record to `verified` only after confirming the source represents the correct scheme and jurisdiction.
5. Have an administrator approve the rule version. The API checks that the scheme is verified, every condition has a verified/approved source with a passage, and every rule input has a matching dependency record. Approval updates the rule, conditions and matching dependency edges atomically.
6. Run a test profile. Any missing required citizen fact should result in `UNKNOWN`; never fill missing facts with assumed defaults.

## 7. Required demo scenarios

| Case | Example | Expected transition |
|---|---|---|
| Newly eligible | PMJJBY applicant moves from age 17 to 18, with qualifying account fact present | NOT_ELIGIBLE → ELIGIBLE (new joining eligibility) |
| No longer eligible | PMSBY applicant's age crosses above 70 | ELIGIBLE → NOT_ELIGIBLE (new joining eligibility; not coverage termination) |
| APY policy version | New applicant evaluated immediately before vs on/after 1 Oct 2022 with income-tax-payer flag | Different rule version; after cutoff taxpayer is NOT_ELIGIBLE for a new account |
| Unknown | Required account/citizenship/tax fact is absent | UNKNOWN; no assumed false/true |

These are controlled profile simulations. They do not represent real citizen cases, actual enrolment, policy coverage, claim acceptance or an official government decision.

## 8. Research integrity constraints

- The 50-scheme cohort is a deliberately selected research subset, not the full set of Indian welfare schemes.
- Candidate rule rows are not verified government policy. No pilot scheme should be described as approved until its review metadata actually says so in the database.
- Dependency pruning can only be called exhaustive when the coverage response says `exhaustive: true`. With 47 unmodelled schemes, the overall 50-scheme coverage is not exhaustive.
- Synthetic or provisional logic checks should be labelled as software tests, not measured real-world accuracy.
- Do not publish the raw catalogue unless the source dataset's terms and redistribution conditions have been checked.


## 6. Friend-test release packaging

- `scripts/docker_bootstrap.py` provides a guided Docker Compose setup path. It waits for database/API health, builds and validates the catalogue/cohort, imports it, and optionally creates an administrator and labelled synthetic demo accounts.
- The backend image now includes the raw catalogue and preparation scripts required for first-run data setup.
- `.env.example` defaults `LLM_PROVIDER=disabled`; structured event workflows do not require a live LLM.
- `FRIEND_TEST_GUIDE.md` contains a reproducible synthetic transition scenario, catalogue/review checks, a QA checklist and a bug-report template.
- Docker/PostgreSQL/browser acceptance remains to be run on the recipient's machine; this authoring environment did not have Docker or package-registry access.
