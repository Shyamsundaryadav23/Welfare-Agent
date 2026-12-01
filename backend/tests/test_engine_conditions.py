import pytest

from app.engine.conditions import Outcome, evaluate_condition
from app.engine.rule_model import ReasonCode as R
from tests.engine_helpers import AS_OF, cond

P, F, U = Outcome.PASSED, Outcome.FAILED, Outcome.UNKNOWN


def ev(c, attrs):
    return evaluate_condition(c, attrs, AS_OF)


# --- every comparison operator, including both sides of each boundary --------------------------------------------
@pytest.mark.parametrize("op,expected,actual,outcome", [
    ("eq", 30, 30, P), ("eq", 30, 31, F),
    ("ne", 30, 31, P), ("ne", 30, 30, F),
    ("lt", 30, 29, P), ("lt", 30, 30, F), ("lt", 30, 31, F),
    ("lte", 30, 29, P), ("lte", 30, 30, P), ("lte", 30, 31, F),
    ("gt", 30, 31, P), ("gt", 30, 30, F), ("gt", 30, 29, F),
    ("gte", 30, 31, P), ("gte", 30, 30, P), ("gte", 30, 29, F),
])
def test_scalar_numeric_operators(op, expected, actual, outcome):
    r = ev(cond("age", op, expected, "number", "years"), {"age": actual})
    assert r.outcome is outcome
    assert r.reason_code is (R.CONDITION_PASSED if outcome is P else R.CONDITION_FAILED)


@pytest.mark.parametrize("actual,outcome", [(17, F), (18, P), (30, P), (40, P), (41, F)])
def test_between_is_inclusive(actual, outcome):
    assert ev(cond("age", "between", [18, 40], "number_range", "years"), {"age": actual}).outcome is outcome


@pytest.mark.parametrize("op,actual,outcome", [("in", "male", P), ("in", "other", F), ("not_in", "other", P), ("not_in", "male", F)])
def test_in_and_not_in(op, actual, outcome):
    assert ev(cond("gender", op, ["male", "female"], "string_list"), {"gender": actual}).outcome is outcome


def test_in_with_numbers():
    c = cond("household_size", "in", [2, 4], "number_list", "persons")
    assert ev(c, {"household_size": 4}).outcome is P and ev(c, {"household_size": 3}).outcome is F


def test_contains_on_array_attribute():
    c = cond("receiving_schemes", "contains", "SCH-1", "string")
    assert ev(c, {"receiving_schemes": ["SCH-1", "SCH-2"]}).outcome is P
    assert ev(c, {"receiving_schemes": ["SCH-2"]}).outcome is F
    assert ev(c, {"receiving_schemes": []}).outcome is F          # known-empty list is a definite "no"


def test_contains_is_rejected_for_unsupported_types():
    for attr, vt, val in [("gender", "string", "male"), ("age", "number", 3)]:
        assert ev(cond(attr, "contains", val, vt), {attr: val}).reason_code is R.UNSUPPORTED_OPERATOR


def test_ordering_operators_rejected_for_strings_and_booleans():
    assert ev(cond("gender", "gt", 3, "number"), {"gender": "male"}).reason_code is R.UNSUPPORTED_OPERATOR
    assert ev(cond("is_student", "lt", 1, "number"), {"is_student": True}).reason_code is R.UNSUPPORTED_OPERATOR


def test_boolean_and_string_equality_with_normalisation():
    assert ev(cond("is_student", "eq", True, "boolean"), {"is_student": True}).outcome is P
    assert ev(cond("is_student", "eq", True, "boolean"), {"is_student": False}).outcome is F
    assert ev(cond("state_of_residence", "eq", "Maharashtra", "string"), {"state_of_residence": " maharashtra "}).outcome is P
    assert ev(cond("state_of_residence", "ne", "Maharashtra", "string"), {"state_of_residence": "Kerala"}).outcome is P


# --- missing / invalid values never silently pass -------------------------------------------------------------
@pytest.mark.parametrize("attrs", [{}, {"age": None}, {"other": 1}])
def test_missing_value_is_unknown(attrs):
    r = ev(cond("age", "gte", 18, "number", "years"), attrs)
    assert r.outcome is U and r.reason_code is R.MISSING_VALUE


@pytest.mark.parametrize("bad", ["sixty", True, [30], {"x": 1}])
def test_invalid_citizen_value_is_unknown(bad):
    r = ev(cond("age", "gte", 18, "number", "years"), {"age": bad})
    assert r.outcome is U and r.reason_code is R.INVALID_VALUE


def test_boolean_is_not_a_number_either_way():
    assert ev(cond("age", "eq", True, "boolean"), {"age": 1}).outcome is U               # malformed rule
    assert ev(cond("age", "gte", 1, "number", "years"), {"age": True}).reason_code is R.INVALID_VALUE


def test_array_with_non_strings_is_invalid_value():
    r = ev(cond("receiving_schemes", "contains", "A", "string"), {"receiving_schemes": [1, 2]})
    assert r.outcome is U and r.reason_code is R.INVALID_VALUE


# --- malformed rules: operands, types, units ----------------------------------------------------------------
@pytest.mark.parametrize("op,vt,val,code", [
    ("between", "number_range", [40, 18], R.INVALID_OPERAND),      # low > high
    ("between", "number_range", [18], R.INVALID_OPERAND),
    ("between", "number", 5, R.INVALID_OPERAND),
    ("in", "number_list", [], R.INVALID_OPERAND),                  # empty list
    ("in", "number_list", [1, "a"], R.INVALID_OPERAND),            # heterogeneous
    ("in", "number", 5, R.INVALID_OPERAND),
    ("gte", "string", "18", R.INVALID_OPERAND),
    ("eq", "number_list", [1], R.INVALID_OPERAND),
    ("eq", "string", "x", R.RULE_TYPE_MISMATCH),                   # string expected for a number attribute
])
def test_malformed_operands_are_unknown(op, vt, val, code):
    r = ev(cond("age", op, val, vt, "years"), {"age": 30})
    assert r.outcome is U and r.reason_code is code


def test_unit_must_match_exactly_no_conversion():
    assert ev(cond("annual_household_income", "lte", 300000, "number", "INR/month"), {"annual_household_income": 1}).reason_code is R.UNIT_MISMATCH
    assert ev(cond("annual_household_income", "lte", 300000, "number", None), {"annual_household_income": 1}).reason_code is R.UNIT_MISMATCH
    assert ev(cond("is_student", "eq", True, "boolean", "years"), {"is_student": True}).reason_code is R.UNIT_MISMATCH


def test_unknown_attribute_and_enum_typo_in_rule():
    assert ev(cond("shoe_size", "eq", 9, "number"), {"shoe_size": 9}).reason_code is R.UNKNOWN_ATTRIBUTE
    assert ev(cond("residence_type", "eq", "suburban", "string"), {"residence_type": "rural"}).reason_code is R.INVALID_OPERAND


def test_condition_validity_window():
    from datetime import datetime, timezone
    t = lambda y: datetime(y, 1, 1, tzinfo=timezone.utc)  # noqa: E731
    c = cond("age", "gte", 18, "number", "years", valid_from=t(2026))
    assert ev(c, {"age": 30}).reason_code is R.CONDITION_NOT_VALID_AT_DATE            # AS_OF = 2025-06
    c2 = cond("age", "gte", 18, "number", "years", valid_to=t(2025))
    assert ev(c2, {"age": 30}).reason_code is R.CONDITION_NOT_VALID_AT_DATE
    c3 = cond("age", "gte", 18, "number", "years", valid_from=t(2025), valid_to=t(2026))
    assert ev(c3, {"age": 30}).outcome is P


def test_result_carries_audit_fields():
    c = cond("age", "gte", 18, "number", "years", id="c-audit")
    d = ev(c, {"age": 30}).to_dict()
    assert (d["condition_id"], d["attribute"], d["operator"], d["expected"], d["unit"], d["actual"], d["status"]) == \
        ("c-audit", "age", "gte", 18, "years", 30, "approved")
    assert d["source"]["url"] == "https://example.org/rule" and d["value_type"] == "number"
