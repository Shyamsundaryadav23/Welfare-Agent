from app.evaluation.research import generate_dataset, run_experiment, evaluate_rule


def test_income_acceptance_t1_is_immutable_and_transition_is_definitive():
    rule = {"scheme_code": "TEST", "rule_version": 1, "status": "APPROVED", "logic": "AND",
            "conditions": [{"attribute": "annual_income", "operator": "<=", "value": 300000}]}
    t1 = {"annual_income": 320000}
    original = dict(t1)
    t2 = {**t1, "annual_income": 240000}
    assert evaluate_rule(rule, t1) == "NOT_ELIGIBLE"
    assert evaluate_rule(rule, t2) == "ELIGIBLE"
    assert t1 == original


def test_seed_is_reproducible_and_multi_attribute_events_are_supported():
    a = generate_dataset(seed=9, profiles=2, schemes=10, events_per_profile=3)
    b = generate_dataset(seed=9, profiles=2, schemes=10, events_per_profile=3)
    assert a == b
    assert len(a["profiles"]) == 2
    assert len(a["profiles"][0]["events"]) == 3
    assert any(len(e["expected_changes"]) > 1 for p in a["profiles"] for e in p["events"])
    assert all(e["interpreted_changes"] == e["expected_changes"] for p in a["profiles"] for e in p["events"])


def test_incomplete_dependencies_lower_recall_and_are_disclosed():
    data = generate_dataset(seed=42, profiles=4, schemes=25, events_per_profile=4, dependency_coverage=0.0)
    result = run_experiment(data)
    assert result["counts"]["incomplete_dependency_events"] > 0
    assert result["metrics"]["affected_scheme_precision_recall_f1"]["recall"] < 1.0
    assert result["metrics"]["evaluation_reduction_percent"] >= 0


def test_unapproved_or_ambiguous_rules_return_unknown():
    rule = {"status": "PENDING", "conditions": [{"attribute": "annual_income", "operator": "<=", "value": 300000}]}
    assert evaluate_rule(rule, {"annual_income": 200000}) == "UNKNOWN"
    rule["status"] = "APPROVED"
    rule["ambiguous"] = True
    assert evaluate_rule(rule, {"annual_income": 200000}) == "UNKNOWN"


def test_research_request_validates_experiment_size_limits():
    from pydantic import ValidationError
    from app.api.research import ExperimentRequest
    assert ExperimentRequest(profiles=3, schemes=50, events_per_profile=3).schemes == 50
    try:
        ExperimentRequest(profiles=101)
    except ValidationError:
        pass
    else:
        raise AssertionError("API must reject oversized experiment requests")
