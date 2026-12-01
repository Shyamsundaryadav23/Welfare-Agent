# Pilot rule review notes — S16 to S18

These three rule sets are machine-readable CANDIDATE proposals, not approved eligibility determinations.
A researcher and a second reviewer must verify each condition against the linked official source and record approval in the admin workflow before the engine may return authoritative ELIGIBLE / NOT_ELIGIBLE results.

## S16 — Pradhan Mantri Jeevan Jyoti Bima Yojana
- MyScheme slug: `pmjjby`
- Official source: https://financialservices.gov.in/pmjjby
- Scope note: New enrolment eligibility only. Auto-debit consent and one-account restriction are enrolment/administrative checks not represented as profile eligibility predicates in this pilot.
- Supporting passage: NOT YET CAPTURED — reviewer must paste the exact official wording in the review UI.
- Selected dataset text: The age of the applicant must be between 18 to 50 Years. The applicant must hold an individual bank / post office account.

## S17 — Pradhan Mantri Suraksha Bima Yojana
- MyScheme slug: `pmsby`
- Official source: https://financialservices.gov.in/pmsby
- Scope note: New enrolment eligibility only. Auto-debit consent and the one-account restriction are enrolment checks; renewal/coverage termination is not modelled in this pilot rule.
- Supporting passage: NOT YET CAPTURED — reviewer must paste the exact official wording in the review UI.
- Selected dataset text: Individual bank account holders of participating banks aged between 18 years (completed) and 70 years (age nearer birthday) who give their consent to join / enable auto-debit, will be enrolled into the scheme.

## S18 — Atal Pension Yojana
- MyScheme slug: `apy`
- Official source: https://www.pfrda.org.in/w/faqs/atal-pension-yojana
- Scope note: Scope is a new APY applicant. Version 1 models eligibility before 1 October 2022. Version 2 adds the income-tax-payer exclusion for new applications from 1 October 2022; existing subscribers are outside that exclusion's new-account scope.
- Supporting passage: NOT YET CAPTURED — reviewer must paste the exact official wording in the review UI.
- Selected dataset text: Age of joining and contribution period The minimum age of joining APY is 18 years and maximum is 40 years. The age of exit and start of pension is 60 years. Subscriber contribution to APY shall be made through the facility of ‘auto-debit’ of the prescribed contribution amount from the savings bank account of the subscriber on monthly, quarterly or half-yearly basis. The subscribers are required to contribute the prescribed contribution amount from the age of joining APY till the age of 60 years.

## Important interpretation boundaries
- The current `age` attribute is completed calendar years. Before approving an age condition, verify the source's exact rule for age at entry/nearest birthday and boundary dates. The present pilot age ranges are candidates, not a substitute for that check.
- APY's official FAQ specifies that joining is allowed through the 40th birthday. The current completed-years `age between 18 and 40` candidate does not yet represent the one-day-after-40th-birthday boundary precisely; do not approve APY until a date-precise age predicate or equivalent tested rule is implemented.
- PMJJBY/PMSBY: the modelled decision is eligibility to join/enrol, not current insurance coverage, renewal, claim acceptance, or cover termination.
- PMJJBY/PMSBY auto-debit consent and one-account restrictions are enrolment/process checks. They are disclosed but not silently inferred from the profile.
- APY: the income-tax-payer exclusion is represented by a separate rule version effective 1 October 2022, for new account openings. Existing subscriber treatment is not modelled as new-account eligibility.
- These three schemes are a pilot slice, not completion of all 50. Other selected schemes remain unmodelled until separately sourced and reviewed.
