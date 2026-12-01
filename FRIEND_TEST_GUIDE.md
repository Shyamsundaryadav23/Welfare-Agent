# Friend Test Guide — Agentic Temporal Welfare Eligibility

**Purpose:** test the current release candidate and report what works, what fails, what is confusing, and what feels unfinished. This is a research prototype, not an official government eligibility service.

## 1. What to test

The main workflow is:

1. Open a citizen's T1 profile.
2. Report a change in circumstances.
3. Review the interpreted/structured change.
4. Explicitly confirm it.
5. Inspect the newly created T2 state.
6. Inspect changed attributes and affected schemes.
7. Compare T1 and T2 eligibility results.
8. Inspect the transition and evidence/explanation trace.

The catalogue currently contains 3,397 imported MyScheme records. A selected research cohort of 50 is tagged for filtering. Three selected schemes (PMJJBY, PMSBY and APY) have **candidate** structured rules only; they are not approved and should return `UNKNOWN` until their source passages and rules are reviewed. Other selected schemes do not yet have structured rules.

## 2. Recommended setup (native local run in VS Code — no Docker)

Use [`LOCAL_SETUP_VSCODE.md`](LOCAL_SETUP_VSCODE.md). It requires native PostgreSQL 16, Python 3.11 and Node.js, but does not require Docker. The Docker path is intentionally postponed until the local app has been tested.

For the initial run, keep `LLM_PROVIDER=disabled`; Ollama and hosted model APIs are optional.

### Docker setup (later)

The Docker files remain in the repository for later. Do not run Docker for this first local test.


See `LOCAL_SETUP_VSCODE.md` for the local run sequence.

## 3. Accounts for the guided synthetic test

After accepting the demo-seed prompt:

- Citizen: `demo.citizen2@example.com`
- Password: the `DEMO_PASSWORD` value from `.env`
- Admin: `demo.admin@example.com`
- Admin password: the same `DEMO_PASSWORD`

All demo users and schemes are synthetic. Do not use a real person's personal data.

## 4. Guided end-to-end scenario

Sign in as `demo.citizen2@example.com` and locate the citizen profile. Its initial state should include:

- Age: 20
- Annual household income: ₹3,20,000
- Student: yes
- Employment: unemployed

Open **Report a change** and submit an `income_change` from `320000` to `240000` for `annual_household_income`. Review the proposal, then explicitly confirm it.

Expected software behaviour:

- T1 remains immutable; a new T2 state is created.
- `annual_household_income` is in the changed-attribute set.
- Approved dependencies in the synthetic demo scope select the relevant synthetic schemes.
- The fictional `[SYNTHETIC] Demo Student Stipend` and `[SYNTHETIC] Demo Income Support` are expected to transition from `NOT_ELIGIBLE` to `ELIGIBLE` if all their other fixture conditions hold.
- The output must clearly identify the rules as synthetic fixtures and advisory-only.

This test checks application wiring and deterministic temporal logic. It is **not evidence that the same rule applies to a real government scheme**.

## 5. Catalogue and review checks

Sign in as an admin and test:

- Open the Scheme Catalogue and apply the **Selected 50 cohort** filter. It should show 50 records.
- Open PMJJBY (`MYS-pmjjby`), PMSBY (`MYS-pmsby`) and APY (`MYS-apy`). Confirm that their rule versions are marked `candidate`.
- Confirm the source supporting-passage field is blank until a reviewer adds the exact text from the official source.
- Confirm that a candidate rule cannot be approved as an authoritative rule without a verified scheme, verified source passage and matching dependency records.
- Confirm that unmodelled selected schemes show no structured rule / `UNKNOWN`, rather than guessed eligibility.

**Do not approve rules just to make the test display eligible/not eligible.** The pilot rule review requires two independent human checks of the current official wording.

## 6. Other features worth exploring

- Register a new citizen using a new test email and only a few self-reported profile attributes.
- Try a structured event without any LLM configured.
- Submit a change proposal and reject it; verify that T1 does not change.
- Submit a stale proposal after another event is confirmed; it should be rejected as stale.
- Open the citizen timeline and inspect previous/current state versions.
- Open Research / Experiments and note that its existing baseline harness is synthetic. Do not present its current small smoke-run metrics as real-scheme accuracy.
- Open the Citizen Assistant. Without Ollama, it should indicate model unavailability / fallback rather than pretend live LLM generation happened.

## 7. Test checklist

For each item, mark PASS / FAIL / CONFUSING / NOT TESTED.

| Area | What to check | Result |
|---|---|---|
| Startup | Backend API, PostgreSQL readiness and Vite frontend start locally | |
| Login | Admin and demo citizen can sign in/out | |
| Catalogue | Full catalogue loads and searches | |
| Selected 50 | Filter returns exactly 50 records | |
| Scheme detail | Benefits, eligibility prose, sources and review status render | |
| Citizen profile | Demo profile and registration work | |
| Event proposal | Structured income change can be submitted | |
| Confirmation | Change is not applied before confirmation | |
| T1/T2 | Previous state remains unchanged; new version appears | |
| Dependencies | Affected schemes and trigger attributes are visible | |
| Transition | Synthetic income case shows expected status change | |
| Unknown handling | Candidate/unmodelled real schemes do not show authoritative decisions | |
| Admin review | Candidate/source/rule status controls behave safely | |
| Assistant | No-model fallback is clear and usable | |
| Research | Experiments are labelled synthetic; metrics are understandable | |
| Responsive UI | Main pages usable at laptop and phone widths | |

## 8. Bug report format

For every problem, send:

```text
Issue title:
Page / feature:
Exact steps to reproduce:
Expected result:
Actual result:
Error message (copy exact text):
Browser + OS:
Screenshot or short recording:
Severity: blocker / major / minor / cosmetic
Could you reproduce it again? yes / no
```

Do not send `.env`, database passwords, API keys, JWT tokens, or real personal data. Redact email addresses if they belong to real users.

## 9. Known limitations at this release candidate

- Only three selected real schemes have candidate rules; none is approved by default.
- 77 distinct attribute labels occur in the selected-50 metadata; the controlled backend vocabulary covers only a subset. Remaining meanings/units need explicit review/mapping.
- Exact age-boundary semantics for some source wording (for example age-nearest-birthday or eligibility through a precise birthday) need additional rule modelling before approving those pilot conditions.
- Complex rule forms such as 270-day windows, age-at-marriage, multi-branch OR criteria and source-specific domicile definitions are not complete across the selected 50.
- The RAG/assistant model is optional. Live Ollama generation was not validated in the packaging environment.
- Full native PostgreSQL integration/browser tests must be run on the tester's machine; this authoring container did not have a local PostgreSQL service or network access to install missing application dependencies.

The goal of the critique is to find integration and UX problems while keeping these known research limitations explicit.
