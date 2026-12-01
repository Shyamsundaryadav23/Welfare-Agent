import itertools
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.core.enums import (
    AgentRunStatus, EligibilityResult, GroupOperator, Operator, ReviewStatus, TransitionType as T, ValueType,
)
from app.engine.state_schema import EventData
from app.engine.transitions import TRANSITION_MAP, classify_transition
from app.models import (
    AgentRun, CitizenState, EligibilityEvaluation, EligibilityRule, EligibilityTransition, Explanation, RuleCondition,
    RuleGroup, Scheme,
)
from app.services import state_service as svc
from app.services.temporal_pipeline import run_transition_pipeline
from app.services.dependency_service import SchemeScope

E, N, U = "ELIGIBLE", "NOT_ELIGIBLE", "UNKNOWN"


# --- classification table -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("pair,expected", [
    ((N, E), T.NEWLY_ELIGIBLE), ((E, N), T.NO_LONGER_ELIGIBLE), ((E, E), T.REMAINED_ELIGIBLE),
    ((N, N), T.REMAINED_NOT_ELIGIBLE), ((U, E), T.RESOLVED_TO_ELIGIBLE), ((U, N), T.RESOLVED_TO_NOT_ELIGIBLE),
    ((E, U), T.BECAME_UNKNOWN), ((N, U), T.BECAME_UNKNOWN), ((U, U), T.REMAINED_UNKNOWN),
])
def test_every_status_pair_has_an_explicit_mapping(pair, expected):
    assert classify_transition(*pair) is expected


def test_mapping_is_total_over_the_3x3_status_space_and_uses_all_but_the_catch_all():
    assert set(TRANSITION_MAP) == set(itertools.product([E, N, U], repeat=2))
    assert set(TRANSITION_MAP.values()) == set(T) - {T.OTHER_STATUS_CHANGE}


def test_unknown_to_eligible_is_resolution_not_a_proven_change():
    assert classify_transition(U, E) is T.RESOLVED_TO_ELIGIBLE and classify_transition(U, E) is not T.NEWLY_ELIGIBLE
    assert classify_transition(U, N) is T.RESOLVED_TO_NOT_ELIGIBLE


@pytest.mark.parametrize("frm,to", [(None, E), (None, U), ("WEIRD", E), (E, "WEIRD")])
def test_anything_outside_the_table_is_other_status_change(frm, to):
    assert classify_transition(frm, to) is T.OTHER_STATUS_CHANGE


# --- end-to-end pipeline ------------------------------------------------------------------------------------------------------
def apply(db, citizen, etype, changes, days_ago=1.0):
    ev = EventData(etype, datetime.now(timezone.utc) - timedelta(days=days_ago), changes)
    p = svc.propose_event(db, citizen.id, ev)
    event, prev, new = svc.create_new_state(db, p)
    db.commit()
    res = run_transition_pipeline(db, citizen, event, prev, new, scope=SchemeScope())
    db.commit()
    return res


def by_code(db, res):
    codes = {s.id: s.scheme_code for s in db.scalars(select(Scheme))}
    return {codes[t.scheme_id]: t for t in res.transitions}


def income(new, old=None):
    c = {"new": new}
    if old is not None:
        c["old"] = old
    return {"annual_household_income": c}


def test_controlled_example_newly_eligible(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    res = apply(db, c, "income_change", income(240000, 320000))
    assert res.status == "succeeded"
    t = by_code(db, res)["SYN-INCOME-SUPPORT"]
    assert (t.from_result, t.to_result, t.transition_type) == (EligibilityResult.NOT_ELIGIBLE, EligibilityResult.ELIGIBLE, T.NEWLY_ELIGIBLE)
    ev1, ev2 = (db.get(EligibilityEvaluation, i) for i in (t.from_evaluation_id, t.to_evaluation_id))
    inc1 = next(r for r in ev1.reasons if r["attribute"] == "annual_household_income")
    inc2 = next(r for r in ev2.reasons if r["attribute"] == "annual_household_income")
    assert (inc1["outcome"], inc1["actual"], inc1["expected"]) == ("FAILED", 320000, 300000)      # T1 fails
    assert (inc2["outcome"], inc2["actual"], inc2["expected"]) == ("PASSED", 240000, 300000)      # T2 passes
    assert t.from_rule_version == t.to_rule_version == 1 and t.changed_attributes["annual_household_income"]["new"] == 240000


def test_other_failing_mandatory_condition_prevents_newly_eligible(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"age": 16, "annual_household_income": 320000})        # minor: age >= 18 fails
    t = by_code(db, apply(db, c, "income_change", income(240000)))["SYN-INCOME-SUPPORT"]
    assert t.transition_type is T.REMAINED_NOT_ELIGIBLE


def test_unresolved_other_condition_becomes_unknown_not_eligible(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"annual_household_income": 320000})                  # age never recorded
    t = by_code(db, apply(db, c, "income_change", income(240000)))["SYN-INCOME-SUPPORT"]
    assert (t.from_result, t.to_result, t.transition_type) == (EligibilityResult.NOT_ELIGIBLE, EligibilityResult.UNKNOWN, T.BECAME_UNKNOWN)


def test_recording_missing_data_resolves_uncertainty(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"annual_household_income": 240000})                   # income fine, age unknown
    t = by_code(db, apply(db, c, "age_update", {"age": {"new": 30}}))["SYN-INCOME-SUPPORT"]
    assert t.transition_type is T.RESOLVED_TO_ELIGIBLE                              # NOT "NEWLY_ELIGIBLE"
    c2 = make_stateful_citizen({"annual_household_income": 240000})
    t2 = by_code(db, apply(db, c2, "age_update", {"age": {"new": 12}}))["SYN-INCOME-SUPPORT"]
    assert t2.transition_type is T.RESOLVED_TO_NOT_ELIGIBLE


def test_no_longer_eligible_and_remained_eligible(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 240000})
    r = by_code(db, apply(db, c, "income_change", income(280000)))
    assert r["SYN-INCOME-SUPPORT"].transition_type is T.REMAINED_ELIGIBLE
    r = by_code(db, apply(db, c, "income_change", income(350000)))
    assert r["SYN-INCOME-SUPPORT"].transition_type is T.NO_LONGER_ELIGIBLE


def test_unverified_rule_stays_unknown_even_when_logic_flips(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    t = by_code(db, apply(db, c, "income_change", income(240000)))["SYN-UNVERIFIED-SCHEME"]
    assert t.transition_type is T.REMAINED_UNKNOWN and (t.from_result, t.to_result) == (EligibilityResult.UNKNOWN,) * 2
    e2 = db.get(EligibilityEvaluation, t.to_evaluation_id)
    assert e2.provisional_result is EligibilityResult.ELIGIBLE and any(r["code"] == "RULE_UNAPPROVED" for r in e2.reason_codes)
    assert e2.detail["authoritative"] is False


def test_only_dependency_selected_schemes_are_evaluated(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    res = apply(db, c, "income_change", income(240000))
    assert set(by_code(db, res)) == {"SYN-INCOME-SUPPORT", "SYN-SENIOR-ALLOWANCE", "SYN-STUDENT-STIPEND", "SYN-UNVERIFIED-SCHEME"}
    assert res.exhaustive is False and res.coverage["no_approved_rule_count"] == 1     # limitation is disclosed
    run = db.get(AgentRun, res.run_id)
    assert run.status is AgentRunStatus.SUCCEEDED and run.schemes_evaluated == 4 and run.result["llm_used"] is False
    assert [s["step"] for s in run.steps] == ["load_states", "compare_states", "select_affected_schemes", "evaluate_states", "persist_transitions"]
    assert run.steps[2]["selection_method"] == "approved dependency records"
    assert run.transitions_detected == 1                                                 # only INCOME-SUPPORT changed status


def test_change_to_irrelevant_attribute_creates_no_transitions(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "marital_status": "single"})
    res = apply(db, c, "marital_status_change", {"marital_status": {"new": "married"}})
    assert res.status == "succeeded" and res.transitions == []


def test_every_transition_has_a_persisted_explanation_and_evaluations(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    res = apply(db, c, "income_change", income(240000))
    assert len(res.explanations) == len(res.transitions) == 4
    for t in res.transitions:
        ex = db.scalar(select(Explanation).where(Explanation.transition_id == t.id))
        assert ex.text and ex.generated_by.value == "template"
    assert db.scalar(select(func.count()).select_from(EligibilityEvaluation)) == 8        # 4 schemes x (T1, T2)


def test_pipeline_is_idempotent_per_event(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    p = svc.propose_event(db, c.id, EventData("income_change", datetime.now(timezone.utc) - timedelta(days=1), income(240000)))
    event, prev, new = svc.create_new_state(db, p)
    db.commit()
    first = run_transition_pipeline(db, c, event, prev, new, scope=SchemeScope())
    db.commit()
    again = run_transition_pipeline(db, c, event, prev, new, scope=SchemeScope())
    db.commit()
    assert again.status == "already_processed" and {t.id for t in again.transitions} == {t.id for t in first.transitions}
    assert db.scalar(select(func.count()).select_from(EligibilityTransition)) == len(first.transitions)


def test_identical_evaluations_are_reused_across_events(db, demo, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    apply(db, c, "income_change", income(240000))
    n1 = db.scalar(select(func.count()).select_from(EligibilityEvaluation))
    apply(db, c, "income_change", income(200000))
    # second event: T1' == previous T2 (already evaluated) so only the new T2' rows are added
    assert db.scalar(select(func.count()).select_from(EligibilityEvaluation)) == n1 + 4


def test_evaluation_is_reproducible_from_rule_version_and_state(db, demo, make_stateful_citizen):
    from app.services.rule_loader import load_rules
    from app.engine.evaluator import evaluate_scheme
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    res = apply(db, c, "income_change", income(240000))
    t = by_code(db, res)["SYN-INCOME-SUPPORT"]
    stored = db.get(EligibilityEvaluation, t.to_evaluation_id)
    state = db.get(CitizenState, t.to_state_id)
    scheme = demo["SYN-INCOME-SUPPORT"]
    rules = load_rules(db, [scheme.id], {scheme.id: scheme.scheme_code})[scheme.id]
    redo = evaluate_scheme(scheme.scheme_code, rules, state.attributes, as_of=state.valid_from, state_version=state.version)
    assert redo.input_hash == stored.input_hash and redo.status == stored.result and redo.rule_version == stored.rule_version


def _add_rule_v2(db, scheme, threshold, effective_from):
    from app.core.enums import SourceType
    from app.models import SchemeSource

    rule = EligibilityRule(
        scheme_id=scheme.id,
        version=2,
        status=ReviewStatus.APPROVED,
        effective_from=effective_from,
    )
    db.add(rule)
    db.flush()

    source = SchemeSource(
        scheme_id=scheme.id,
        url=f"https://example.org/{scheme.scheme_code}/rule-v2",
        source_type=SourceType.MYSCHEME_PORTAL,
        verification_status=ReviewStatus.APPROVED,
        supporting_passage=(
            "Synthetic approved test evidence for the version 2 eligibility rule."
        ),
        retrieved_at=effective_from,
    )
    db.add(source)
    db.flush()

    root = RuleGroup(
        rule_id=rule.id,
        operator=GroupOperator.AND,
        ordinal=0,
    )
    db.add(root)
    db.flush()

    db.add(
        RuleCondition(
            rule_id=rule.id,
            group_id=root.id,
            ordinal=0,
            attribute="annual_household_income",
            operator=Operator.LTE,
            value=threshold,
            value_type=ValueType.NUMBER,
            unit="INR/year",
            source_id=source.id,
            status=ReviewStatus.APPROVED,
        )
    )

    db.add(
        RuleCondition(
            rule_id=rule.id,
            group_id=root.id,
            ordinal=1,
            attribute="age",
            operator=Operator.GTE,
            value=18,
            value_type=ValueType.NUMBER,
            unit="years",
            source_id=source.id,
            status=ReviewStatus.APPROVED,
        )
    )

    db.commit()


def test_rule_versions_are_applied_by_effective_date(db, demo, make_stateful_citizen):
    _add_rule_v2(db, demo["SYN-INCOME-SUPPORT"], 200000, datetime.now(timezone.utc) - timedelta(days=10))   # stricter, from 10 days ago
    c = make_stateful_citizen({"age": 30, "annual_household_income": 250000}, days_ago=400)
    t = by_code(db, apply(db, c, "income_change", income(240000), days_ago=1))["SYN-INCOME-SUPPORT"]
    assert (t.from_rule_version, t.to_rule_version) == (1, 2)             # T1 (400 d ago) under v1, T2 (1 d ago) under v2
    assert (t.from_result, t.to_result) == (EligibilityResult.ELIGIBLE, EligibilityResult.NOT_ELIGIBLE)
    assert t.transition_type is T.NO_LONGER_ELIGIBLE
    ex = db.scalar(select(Explanation).where(Explanation.transition_id == t.id)).text
    assert "version 2" in ex and "different criteria" in ex


def test_pipeline_failure_is_recorded_and_does_not_undo_the_committed_state(db, demo, make_stateful_citizen, monkeypatch):
    import app.services.temporal_pipeline as tp
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    monkeypatch.setattr(tp, "get_affected_schemes", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("dependency store offline")))
    res = apply(db, c, "income_change", income(240000))
    assert res.status == "failed" and "dependency store offline" in res.error
    run = db.get(AgentRun, res.run_id)
    assert run.status is AgentRunStatus.FAILED and run.steps[-1]["step"] == "failed"
    assert svc.get_current_state(db, c.id).version == 2                               # confirmed state survives
    assert db.scalar(select(func.count()).select_from(EligibilityTransition)) == 0
    monkeypatch.undo()                                                                  # retry succeeds after the failure
    ev = db.scalar(select(AgentRun.trigger_event_id).where(AgentRun.id == res.run_id))
    from app.models import CitizenEvent
    event = db.get(CitizenEvent, ev)
    hist = svc.get_state_history(db, c.id)
    retry = run_transition_pipeline(db, c, event, hist[0], hist[1], scope=SchemeScope())
    db.commit()
    assert retry.status == "succeeded" and len(retry.transitions) == 4
