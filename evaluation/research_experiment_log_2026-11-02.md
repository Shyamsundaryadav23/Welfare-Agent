# Research experiment log — 2 November 2026

This log records the two larger synthetic comparison runs captured in the Researcher workspace. The persisted experiment records in the running PostgreSQL database remain the system of record; this Markdown summary is a portable research note.

## Run A — complete dependency coverage

- Experiment ID: `synthetic-20261102T160727-c1a9e373`
- Seed: 42
- Synthetic profiles: 50
- Events: 1,500
- Schemes: 50
- Rule versions: 1
- Dependency coverage: complete control

| Metric | Result |
|---|---:|
| Evaluation reduction | 74.00% |
| Full scheme-state evaluations | 150,000 |
| Proposed scheme-state evaluations | 39,000 |
| Unnecessary scheme-state evaluations | 0 |
| Affected-scheme precision | 1.000 |
| Affected-scheme recall | 1.000 |
| Affected-scheme F1 | 1.000 |
| Transition precision | 1.000 |
| Transition recall | 1.000 |
| Transition F1 | 1.000 |
| Event interpretation accuracy | 1.000 |
| Events with incomplete dependencies | 0 |
| Mean full reevaluation | 0.158 ms |
| Mean proposed reevaluation | 0.032 ms |

## Run B — incomplete dependency coverage

- Experiment ID: `synthetic-20261102T161121-a6fcb761`
- Seed: 42
- Synthetic profiles: 50
- Events: 1,500
- Schemes: 50
- Rule versions: 1
- Dependency coverage: incomplete (the UI configuration used for this run)

| Metric | Result |
|---|---:|
| Evaluation reduction | 79.15% |
| Full scheme-state evaluations | 150,000 |
| Proposed scheme-state evaluations | 31,272 |
| Unnecessary scheme-state evaluations | 0 |
| Affected-scheme precision | 1.000 |
| Affected-scheme recall | 0.802 |
| Affected-scheme F1 | 0.890 |
| Transition precision | 1.000 |
| Transition recall | 0.803 |
| Transition F1 | 0.891 |
| Event interpretation accuracy | 1.000 |
| Events with incomplete dependencies | 1,500 |
| Mean full reevaluation | 0.154 ms |
| Mean proposed reevaluation | 0.026 ms |

## Interpretation

The complete-coverage run reduced scheme-state evaluations by 74.00% while preserving affected-scheme and transition recall against the synthetic experiment oracle. The incomplete-coverage run reduced evaluations further (79.15%) but lost affected-scheme recall (0.802) and transition recall (0.803). This supports the project's central caution: evaluation reduction alone is not evidence of a safe optimization; dependency coverage and recall must be reported alongside it.

## Limitations and reporting rules

1. These are synthetic profiles, synthetic events and synthetic rule sets. They are not measured eligibility performance on real citizens or 50 verified government schemes.
2. Event interpretation accuracy in these records uses the experiment harness's deterministic template parser. It is **not** a benchmark of Qwen/Ollama accuracy.
3. Timing is machine-dependent and should be treated as indicative, not a hardware-independent performance claim.
4. The 50-scheme count is the experiment harness's synthetic scheme count. In the real catalogue, the selected 50 are a research cohort, not 50 approved executable rule sets.
5. Preserve both runs, including the incomplete-coverage result. Do not select only the better result or silently replace these values in the paper.
