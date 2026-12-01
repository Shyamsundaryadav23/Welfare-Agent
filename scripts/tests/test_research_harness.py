"""Offline tests for the synthetic research harness; no DB or third-party imports required."""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.evaluation.research import (  # noqa: E402
    _metric, evaluate_rule, generate_dataset, run_experiment,
)


class ResearchHarnessTests(unittest.TestCase):
    def test_generator_is_deterministic_for_same_seed(self):
        a = generate_dataset(42, 2, 10, 3, 1.0)
        b = generate_dataset(42, 2, 10, 3, 1.0)
        self.assertEqual(a, b)

    def test_unknown_rules_never_create_definitive_labels(self):
        profile = {"annual_income": 200000}
        for rule in (
            {"status": "CANDIDATE", "conditions": [{"attribute": "annual_income", "operator": "<=", "value": 300000}]},
            {"status": "APPROVED", "ambiguous": True, "conditions": [{"attribute": "annual_income", "operator": "<=", "value": 300000}]},
            {"status": "APPROVED", "conditions": []},
        ):
            self.assertEqual(evaluate_rule(rule, profile), "UNKNOWN")

    def test_multi_attribute_dependencies_union_and_deduplicate(self):
        dataset = generate_dataset(9, 1, 50, 3, 1.0)
        result = run_experiment(dataset)
        self.assertTrue(any(len(row["changed_attributes"]) >= 2 for row in result["events"]))
        for row in result["events"]:
            self.assertEqual(len(row["selected_scheme_codes"]), len(set(row["selected_scheme_codes"])))
            changed = set(row["changed_attributes"])
            expected = {d["scheme_code"] for d in dataset["dependencies"] if d["attribute"] in changed}
            self.assertEqual(set(row["selected_scheme_codes"]), expected)

    def test_full_coverage_has_no_missing_dependencies(self):
        result = run_experiment(generate_dataset(42, 3, 50, 3, 1.0))
        self.assertEqual(result["counts"]["incomplete_dependency_events"], 0)
        self.assertEqual(result["metrics"]["affected_scheme_precision_recall_f1"]["recall"], 1.0)

    def test_incomplete_coverage_is_reported_and_recall_drops(self):
        result = run_experiment(generate_dataset(42, 3, 50, 3, 0.5))
        self.assertGreater(result["counts"]["incomplete_dependency_events"], 0)
        self.assertLess(result["metrics"]["affected_scheme_precision_recall_f1"]["recall"], 1.0)

    def test_t1_snapshots_are_not_mutated_by_event_updates(self):
        dataset = generate_dataset(17, 1, 10, 3, 1.0)
        original = dict(dataset["profiles"][0]["initial_state"])
        run_experiment(dataset)
        self.assertEqual(dataset["profiles"][0]["initial_state"], original)

    def test_metric_zero_denominators_are_explicit_zero(self):
        self.assertEqual(_metric(0, 0, 0), {"tp": 0, "fp": 0, "fn": 0, "precision": 0.0, "recall": 0.0, "f1": 0.0})

    def test_evaluation_counts_compare_both_snapshots(self):
        result = run_experiment(generate_dataset(42, 2, 10, 2, 1.0))
        expected_full = 2 * 2 * 10 * 2  # events * schemes * T1/T2
        self.assertEqual(result["metrics"]["full_scheme_evaluations"], expected_full)

    def test_mock_event_interpretation_exact_match_is_reported(self):
        result = run_experiment(generate_dataset(42, 2, 20, 3, 1.0))
        self.assertEqual(result["metrics"]["event_interpretation_accuracy"], 1.0)

    def test_explanation_evidence_contains_frozen_rule_versions(self):
        result = run_experiment(generate_dataset(42, 3, 50, 3, 1.0))
        for event in result["events"]:
            for evidence in event["explanation_evidence"]:
                self.assertEqual(evidence["rule_version"], 1)
                self.assertIn(evidence["t1"], ("ELIGIBLE", "NOT_ELIGIBLE"))
                self.assertIn(evidence["t2"], ("ELIGIBLE", "NOT_ELIGIBLE"))
                self.assertNotEqual(evidence["t1"], evidence["t2"])

    def test_acceptance_income_threshold_transition(self):
        rule = {"status": "APPROVED", "ambiguous": False, "logic": "AND", "conditions": [
            {"attribute": "annual_income", "operator": "<=", "value": 300000}]}
        self.assertEqual(evaluate_rule(rule, {"annual_income": 320000}), "NOT_ELIGIBLE")
        self.assertEqual(evaluate_rule(rule, {"annual_income": 240000}), "ELIGIBLE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
