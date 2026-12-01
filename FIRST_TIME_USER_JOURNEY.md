# First-time citizen journey — intended product flow

This document describes the citizen journey from a completely unknown visitor through the first profile assessment and later temporal updates. It distinguishes implemented backend behaviour from product work still to complete.

## 0. Public entry page

A first-time visitor should understand the purpose before creating an account:

- The platform helps people explore Indian welfare-scheme information using circumstances they choose to share.
- The profile is self-reported; the prototype does not verify identity or connect to private government systems.
- Scheme catalogue entries are not automatically treated as approved eligibility rules.
- Missing information remains unknown; the system must not turn missing values into false answers.
- Later confirmed changes are stored as new profile versions so the user can compare outcomes over time.

The entry page provides sign-in and create-profile actions. It does not lead with the later “report a change” task.

## 1. Create an account

The user provides a display name, email address and password. The backend creates a normal CITIZEN account. The browser never assigns a role; role assignment is controlled by the backend registration endpoint.

## 2. Build the starting profile

The onboarding wizard groups the profile fields by purpose:

### Core circumstances

- Date of birth (preferred when the user is comfortable sharing it) OR current age, not both.
- State/UT of residence.
- Date continuous residence in the current state/area began (optional; duration is derived as time advances).
- Rural/urban residence type.
- Indian citizenship status (optional; self-reported).
- Approximate annual household income.
- Household size.

### Additional circumstances (optional)

- Gender and marital status.
- Student status and education level.
- Employment status.
- Social category.
- Disability percentage.
- BPL-card status.
- Agricultural land ownership.
- Pregnancy/lactation status.

Every profile field is optional. The user may skip details they do not know or do not wish to share. This is a first-release set aligned to the current backend attribute vocabulary, not a claim that it fully covers every attribute in the selected 50 schemes. Additional scheme-specific details should be requested only when a reviewed rule requires them.

Do not collect Aadhaar numbers, bank-account numbers, credentials for other services, identity-document uploads or unrelated sensitive data.

## 3. Create the first saved state (T1)

When the user submits onboarding, the existing `POST /api/auth/register` endpoint:

1. Validates the profile attributes against the backend attribute schema.
2. Creates the user account with the CITIZEN role.
3. Creates the citizen profile.
4. Creates the initial state and initial-state event.
5. Derives age from date of birth when date of birth was supplied.
6. Evaluates the initial state against only available structured rules and persists the assessment.
7. Commits the account, citizen, state and initial assessments together.

That initial state is T1. If some attributes were skipped, they remain absent/unknown. A missing value is not interpreted as “No”.

The current implementation already performs the transactional account + initial-state creation. The new registration interface gathers a broader set of supported attributes before calling it. The UI acknowledgement is not a separately stored consent record; adding a formal consent audit table would require a backend migration and separate design decision.

## 4. First assessment and scheme exploration

After registration, the user should see:

- Confirmation that the starting profile has been saved.
- Which reviewed scheme conditions could be assessed.
- Outcomes and plain-language reasons for each available assessment.
- Which details are missing and why they matter.
- Clear labelling when a scheme record or rule is only a candidate, synthetic or unverified.

The platform should never imply that all catalogue records have executable eligibility rules. If no approved structured rule exists, the result is unavailable/unknown—not an automatic rejection.

The citizen can then use:

- **Explore schemes** to browse catalogue records and inspect source/review status.
- **Find support** to ask questions grounded in retrieved scheme evidence. The assistant is optional and must not decide eligibility.
- **My profile** to view the recorded information and its history.

## 5. Later update (T2, T3, ...)

Only after the starting profile exists does “Update my circumstances” become relevant. A user reports an event, sees a validated preview, and explicitly confirms it. The system appends a new immutable state; it does not overwrite T1.

The temporal workflow then compares the previous and current states, finds affected schemes through the dependency index, evaluates the relevant reviewed rules at both times, classifies the outcome, and explains the change. If dependencies are incomplete or rules are unverified, the system must preserve uncertainty rather than claim that unaffected schemes were ruled out.

## Current implementation boundary

- Account creation + initial state creation + initial evaluation: backend endpoint exists.
- Step-by-step profile intake: added in the onboarding release candidate.
- First-time public explanation: added in the onboarding release candidate.
- Scheme information and citizen assistant APIs/UI: present, subject to source/index availability and the configured LLM mode.
- Verified rules for all selected 50 schemes: not complete.
- Official eligibility determination or government data integration: out of scope.
