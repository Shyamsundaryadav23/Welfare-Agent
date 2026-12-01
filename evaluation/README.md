# Research evaluation harness

This folder contains reproducible, **synthetic-only** experiment records. These are prototype harness results, not performance claims about the production database-backed workflow or verified government schemes.

## Baselines

- Static snapshot: evaluates the whole synthetic catalogue for the current snapshot without temporal transition analysis.
- Full reevaluation: independently evaluates every frozen synthetic rule for both T1 and T2 after each event.
- Dependency-aware temporal reevaluation: unions and deduplicates schemes reached by approved dependencies on changed attributes, then independently evaluates selected schemes at T1 and T2.

The independent reference evaluator computes ground truth from frozen rule conditions. Dependency coverage can be deliberately reduced to verify that recall drops and coverage warnings remain visible. Reduction alone is not considered success.

## Reproduce

From the repository root:

```bash
python scripts/run_research_experiment.py --seed 42 --profiles 3 --schemes 50 --events-per-profile 3 --dependency-coverage 1.0 --output evaluation/experiment_complete_coverage
python scripts/run_research_experiment.py --seed 42 --profiles 3 --schemes 50 --events-per-profile 3 --dependency-coverage 0.5 --output evaluation/experiment_incomplete_coverage
python scripts/run_acceptance_demo.py
```

Each run writes JSON metrics, event-level CSV, a configuration/hash manifest, and a complete synthetic dataset snapshot. `rule_snapshot_sha256` identifies the frozen rule/dependency snapshot. Run time values vary by machine.

The authenticated API is also available to `RESEARCHER` and `ADMIN` roles:

- `POST /api/research/experiments` — execute and persist a bounded synthetic experiment.
- `GET /api/research/experiments` — list persisted experiment configurations.
- `GET /api/research/experiments/{experiment_id}` — read persisted metrics.

The UI surfaces these endpoints under Research → Experiments, Metrics, and Exports.

## Recorded smoke runs

- `experiment_complete_coverage/`: seed 42, 3 profiles, 50 schemes, 3 events/profile (9 events), all 50 dependency records retained. The recorded run used 900 full scheme-state evaluations versus 240 dependency-aware evaluations (73.33% reduction), with affected-scheme precision/recall/F1 = 1.0 and transition precision/recall/F1 = 1.0 in this controlled synthetic fixture.
- `experiment_incomplete_coverage/`: same generated profile/event/rule configuration, 27/50 dependency records retained. It used 900 full scheme-state evaluations versus 146 proposed evaluations (83.78% reduction), but affected-scheme recall was 0.608 and transition recall was 0.630; all 9 events had incomplete dependency coverage. This is **not** a valid optimization result; it is the negative control demonstrating the need to report recall and coverage.

These small tests are only correctness smoke runs. The interpretation metric uses a deterministic template parser, not a live LLM. Explanation correctness checks structured rule/evidence consistency rather than prose quality. Full live API/database integration, production frontend build, and cloud deployment are not yet verified in the authoring environment.
