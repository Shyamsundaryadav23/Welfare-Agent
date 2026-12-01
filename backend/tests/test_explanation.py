import re
from datetime import datetime, timezone

import pytest

from app.core.enums import ReviewStatus as RS
from app.engine.evaluator import evaluate_rule
from app.engine.explanation import describe_condition, explain_transition, format_value
from app.engine.state_schema import compare_states
from app.engine.transitions import classify_transition
from tests.engine_helpers import ADULT, AS_OF, INCOME, NOW, SRC, cond, grp, rule
from types import SimpleNamespace

T1_AT, T2_AT = datetime(2025, 1, 1, tzinfo=timezone.utc), datetime(2025, 5, 1, tzinfo=timezone.utc)


def build(a1, a2, status=RS.APPROVED, extra=(), src=SRC, version=1):
    r = rule(grp("AND", INCOME(300000, source=src, status=status), ADULT(source=src, status=status), *extra), status=status, version=version)
    e1 = evaluate_rule(r, a1, as_of=T1_AT, now=NOW, state_version=1)
    e2 = evaluate_rule(r, a2, as_of=T2_AT, now=NOW, state_version=2)
    s1, s2 = SimpleNamespace(version=1, attributes=a1), SimpleNamespace(version=2, attributes=a2)
    diff = compare_states(s1, s2)
    ttype = classify_transition(e1.status.value, e2.status.value).value
    ex = explain_transition(scheme_name="Demo Income Support", scheme_code="S1", transition_type=ttype, from_eval=e1.to_dict(),
                            to_eval=e2.to_dict(), changes=diff.changes,
                            from_state={"version": 1, "valid_from": T1_AT.isoformat()}, to_state={"version": 2, "valid_from": T2_AT.isoformat()})
    return e1, e2, ex, ttype


def test_controlled_example_text():
    e1, e2, ex, ttype = build({"annual_household_income": 320000, "age": 30}, {"annual_household_income": 240000, "age": 30})
    assert ttype == "NEWLY_ELIGIBLE"
    t = ex.text
    for needle in ("annual household income changed from ₹3,20,000 to ₹2,40,000",
                   "approved rule (version 1) requires annual household income to be at most ₹3,00,000",
                   "This condition failed for T1 and passed for T2",
                   "became eligible", "Overall result: NOT_ELIGIBLE at T1, ELIGIBLE at T2",
                   "https://example.org/rule", "verification status: approved",
                   "remaining mandatory conditions were also satisfied at T2", "at least 18 years"):
        assert needle in t, needle
    assert "uncertain" not in t                                       # a proven result carries no uncertainty claim


def test_every_figure_in_the_text_comes_from_the_records():
    e1, e2, ex, _ = build({"annual_household_income": 320000, "age": 30}, {"annual_household_income": 240000, "age": 30})
    allowed = {format_value(v, "INR/year") for v in (320000, 240000, 300000)}
    assert set(re.findall(r"₹[\d,]+", ex.text)) == allowed
    assert ex.summary == {"transition_type": "NEWLY_ELIGIBLE", "from_status": "NOT_ELIGIBLE", "to_status": "ELIGIBLE",
                          "from_rule_version": 1, "to_rule_version": 1, "authoritative": True}
    assert ex.evidence and ex.evidence[0]["url"] == "https://example.org/rule"


def test_text_never_claims_more_than_the_records_say():
    """Same inputs but another mandatory condition fails: explanation must NOT say 'became eligible'."""
    _, e2, ex, ttype = build({"annual_household_income": 320000, "age": 16}, {"annual_household_income": 240000, "age": 16})
    assert ttype == "REMAINED_NOT_ELIGIBLE" and "became eligible" not in ex.text and "remained not eligible" in ex.text
    assert "ELIGIBLE at T2" not in ex.text.replace("NOT_ELIGIBLE at T2", "")
    assert "failed for T1 and passed for T2" in ex.text                 # income condition itself did flip
    assert e2.status.value == "NOT_ELIGIBLE"


def test_unverified_rule_is_stated_as_uncertain():
    _, e2, ex, ttype = build({"annual_household_income": 320000, "age": 30}, {"annual_household_income": 240000, "age": 30}, status=RS.CANDIDATE)
    assert ttype == "REMAINED_UNKNOWN"
    assert "candidate rule (version 1)" in ex.text and "The overall eligibility result is uncertain" in ex.text
    assert "the rule has not been approved" in ex.text and "provisional" in ex.text and "would give ELIGIBLE" in ex.text


def test_unresolved_mandatory_condition_keeps_result_uncertain():
    _, _, ex, ttype = build({"annual_household_income": 320000}, {"annual_household_income": 240000})     # age never recorded
    assert ttype == "BECAME_UNKNOWN"
    assert "can no longer be determined" in ex.text and "uncertain" in ex.text and "the value is not recorded (age)" in ex.text


def test_resolution_of_uncertainty_is_worded_differently_from_new_eligibility():
    _, _, ex, ttype = build({"annual_household_income": 240000}, {"annual_household_income": 240000, "age": 30})
    assert ttype == "RESOLVED_TO_ELIGIBLE"
    assert "uncertainty resolved" in ex.text and "not a proven change in circumstances" in ex.text and "became eligible" not in ex.text


def test_change_not_used_by_the_rule_is_called_out():
    _, _, ex, _ = build({"annual_household_income": 240000, "age": 30}, {"annual_household_income": 240000, "age": 30, "gender": "male"})
    assert "gender changed from not recorded to male" in ex.text and "does not use gender" in ex.text


def test_missing_source_is_disclosed():
    _, _, ex, _ = build({"annual_household_income": 320000, "age": 30}, {"annual_household_income": 240000, "age": 30}, src=None)
    assert "No source reference is recorded" in ex.text and ex.evidence == []


def test_rule_version_change_is_disclosed():
    r1 = rule(grp("AND", INCOME(300000)), version=1)
    r2 = rule(grp("AND", INCOME(200000)), version=2)
    a1, a2 = {"annual_household_income": 250000}, {"annual_household_income": 240000}
    e1, e2 = evaluate_rule(r1, a1, as_of=T1_AT, now=NOW), evaluate_rule(r2, a2, as_of=T2_AT, now=NOW)
    ex = explain_transition(scheme_name="S", scheme_code="S1", transition_type="NO_LONGER_ELIGIBLE", from_eval=e1.to_dict(), to_eval=e2.to_dict(),
                            changes=compare_states(SimpleNamespace(version=1, attributes=a1), SimpleNamespace(version=2, attributes=a2)).changes,
                            from_state={"version": 1, "valid_from": T1_AT.isoformat()}, to_state={"version": 2, "valid_from": T2_AT.isoformat()})
    assert "(version 2)" in ex.text and "used different criteria" in ex.text and ex.summary["from_rule_version"] == 1


@pytest.mark.parametrize("value,unit,text", [
    (320000, "INR/year", "₹3,20,000"), (999, "INR/year", "₹999"), (1000, "INR/year", "₹1,000"), (100000, "INR/year", "₹1,00,000"),
    (12345678, "INR/year", "₹1,23,45,678"), (1234.5, "INR/year", "₹1,234.50"), (60, "years", "60 years"), (40, "%", "40%"),
    (True, None, "yes"), (False, None, "no"), (None, None, "not recorded"), (["a", "b"], None, "a, b"), ([], None, "none"),
])
def test_value_formatting(value, unit, text):
    assert format_value(value, unit) == text


def test_condition_descriptions():
    assert describe_condition("age", "between", [18, 40], "years") == "age to be between 18 years and 40 years (inclusive)"
    assert describe_condition("gender", "in", ["male", "female"], None) == "gender to be one of: male, female"
    assert describe_condition("receiving_schemes", "contains", "A", None) == "currently received schemes to include A"
    assert describe_condition("annual_household_income", "lte", 300000, "INR/year") == "annual household income to be at most ₹3,00,000"
