import itertools
from datetime import datetime, timezone

import pytest

from app.core.enums import EligibilityResult as ER, ReviewStatus as RS
from app.engine.evaluator import evaluate_rule, evaluate_scheme, select_rule
from app.engine.rule_model import ReasonCode as R
from tests.engine_helpers import ADULT, AS_OF, INCOME, NOW, SRC, cond, grp, rule

# Three conditions whose outcome is fixed by ATTRS: T passes, F fails, U is unknown (attribute missing).
ATTRS = {"is_student": True, "has_bpl_card": False}
MAKE = {"T": lambda: cond("is_student", "eq", True, "boolean"),
        "F": lambda: cond("has_bpl_card", "eq", True, "boolean"),
        "U": lambda: cond("owns_agricultural_land", "eq", True, "boolean")}
FINAL = {"T": ER.ELIGIBLE, "F": ER.NOT_ELIGIBLE, "U": ER.UNKNOWN}


def run(root, attrs=ATTRS, **kw):
    return evaluate_rule(rule(root, **kw), attrs, as_of=AS_OF, now=NOW)


# --- Kleene truth tables: explicit literals, then exhaustively against an independent reference ---------------
@pytest.mark.parametrize("op,vals,expected", [
    ("AND", "TT", "T"), ("AND", "TF", "F"), ("AND", "TU", "U"), ("AND", "FU", "F"), ("AND", "UU", "U"), ("AND", "FF", "F"),
    ("OR", "TT", "T"), ("OR", "TF", "T"), ("OR", "TU", "T"), ("OR", "FU", "U"), ("OR", "UU", "U"), ("OR", "FF", "F"),
])
def test_binary_truth_tables(op, vals, expected):
    assert run(grp(op, *[MAKE[v]() for v in vals])).status is FINAL[expected]


@pytest.mark.parametrize("v,expected", [("T", "F"), ("F", "T"), ("U", "U")])
def test_not_truth_table(v, expected):
    assert run(grp("NOT", MAKE[v]())).status is FINAL[expected]


def _ref(op, vals):  # independent reference implementation of Kleene logic
    if op == "AND":
        return "F" if "F" in vals else ("U" if "U" in vals else "T")
    return "T" if "T" in vals else ("U" if "U" in vals else "F")


@pytest.mark.parametrize("op", ["AND", "OR"])
@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_exhaustive_nary_groups(op, n):
    for combo in itertools.product("TFU", repeat=n):
        assert run(grp(op, *[MAKE[v]() for v in combo])).status is FINAL[_ref(op, combo)], (op, combo)


def test_unknown_does_not_mask_a_definite_failure_in_and():
    r = run(grp("AND", MAKE["U"](), MAKE["F"]()))
    assert r.status is ER.NOT_ELIGIBLE and len(r.failed) == 1 and len(r.unknown) == 1


def test_unknown_does_not_block_a_definite_success_in_or():
    assert run(grp("OR", MAKE["U"](), MAKE["T"]())).status is ER.ELIGIBLE


# --- nested logic & alternative groups -----------------------------------------------------------------------------
def livelihood():
    return grp("AND",
               cond("age", "between", [18, 40], "number_range", "years"),
               grp("OR", cond("employment_status", "eq", "unemployed", "string"), cond("is_student", "eq", True, "boolean")),
               grp("NOT", cond("owns_agricultural_land", "eq", True, "boolean")))


@pytest.mark.parametrize("attrs,status", [
    ({"age": 25, "employment_status": "unemployed", "is_student": False, "owns_agricultural_land": False}, ER.ELIGIBLE),
    ({"age": 25, "employment_status": "employed", "is_student": True, "owns_agricultural_land": False}, ER.ELIGIBLE),   # 2nd alternative
    ({"age": 25, "employment_status": "employed", "is_student": False, "owns_agricultural_land": False}, ER.NOT_ELIGIBLE),  # no alternative
    ({"age": 25, "employment_status": "unemployed", "is_student": False, "owns_agricultural_land": True}, ER.NOT_ELIGIBLE),  # NOT violated
    ({"age": 45, "employment_status": "unemployed", "is_student": True, "owns_agricultural_land": False}, ER.NOT_ELIGIBLE),
    ({"age": 25, "employment_status": "unemployed", "is_student": False}, ER.UNKNOWN),   # land ownership missing
    ({"age": 25, "is_student": True, "owns_agricultural_land": False}, ER.ELIGIBLE),     # OR(U,T)=T
    ({"age": 25, "is_student": False, "owns_agricultural_land": False}, ER.UNKNOWN),     # OR(U,F)=U
])
def test_nested_alternative_groups(attrs, status):
    assert run(livelihood(), attrs).status is status


def test_stored_operator_is_honoured_not_assumed():
    conds = lambda: (MAKE["T"](), MAKE["F"]())  # noqa: E731
    assert run(grp("AND", *conds())).status is ER.NOT_ELIGIBLE
    assert run(grp("OR", *conds())).status is ER.ELIGIBLE
    assert run(grp("AND", grp("OR", *conds()), MAKE["T"]())).status is ER.ELIGIBLE


def test_group_results_are_reported_per_group():
    inner = grp("OR", MAKE["F"](), MAKE["T"](), id="inner")
    r = run(grp("AND", inner, MAKE["T"](), id="outer"))
    assert {g.group_id: (g.operator, g.outcome) for g in r.groups} == {"inner": ("OR", "TRUE"), "outer": ("AND", "TRUE")}


def test_malformed_structure_is_unknown_never_passes():
    assert run(grp("AND")).status is ER.UNKNOWN                                                   # empty group
    r = run(grp("NOT", MAKE["T"](), MAKE["T"]()))                                                 # NOT arity != 1
    assert r.status is ER.UNKNOWN and any(c["code"] == "INVALID_NOT_ARITY" for c in r.reason_codes)
    assert run(grp("AND", MAKE["T"](), grp("OR"))).status is ER.UNKNOWN


# --- authority gating -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("status", [RS.CANDIDATE, RS.PENDING_REVIEW, RS.VERIFIED])
def test_unapproved_rule_is_never_a_definitive_result(status):
    r = run(grp("AND", MAKE["T"]()), status=status)
    assert r.status is ER.UNKNOWN and r.provisional_status is ER.ELIGIBLE and not r.authoritative
    assert any(c["code"] == "RULE_UNAPPROVED" for c in r.reason_codes)
    f = run(grp("AND", MAKE["F"]()), status=status)
    assert f.status is ER.UNKNOWN and f.provisional_status is ER.NOT_ELIGIBLE        # NOT_ELIGIBLE also needs approval


def test_conflicting_rule_is_unknown():
    r = run(grp("AND", MAKE["T"]()), status=RS.CONFLICTING)
    assert r.status is ER.UNKNOWN and any(c["code"] == "RULE_CONFLICT" for c in r.reason_codes)


def test_unapproved_or_conflicting_condition_taints_an_approved_rule():
    r = run(grp("AND", MAKE["T"](), cond("has_bpl_card", "eq", False, "boolean", status=RS.CANDIDATE)))
    assert r.status is ER.UNKNOWN and any(c["code"] == "CONDITION_UNAPPROVED" for c in r.reason_codes)
    r = run(grp("AND", MAKE["T"](), cond("has_bpl_card", "eq", False, "boolean", status=RS.CONFLICTING)))
    assert r.status is ER.UNKNOWN and any(c["code"] == "CONDITION_CONFLICT" for c in r.reason_codes)


def test_unsupported_operator_condition_blocks_eligibility_but_not_a_proven_failure():
    bad = cond("gender", "gt", 3, "number")  # unsupported -> UNKNOWN
    assert run(grp("AND", MAKE["T"](), bad)).status is ER.UNKNOWN
    assert run(grp("AND", MAKE["F"](), bad)).status is ER.NOT_ELIGIBLE


# --- the controlled example from the specification ------------------------------------------------------------------
def test_controlled_income_example():
    r_ = lambda inc, age=30: run(grp("AND", INCOME(300000, id="inc"), ADULT(id="adult")),  # noqa: E731
                                 {"annual_household_income": inc, "age": age})
    t1, t2 = r_(320000), r_(240000)
    assert t1.failed == ["inc"] and t2.passed == ["adult", "inc"] or t2.passed == ["inc", "adult"]
    assert (t1.status, t2.status) == (ER.NOT_ELIGIBLE, ER.ELIGIBLE)
    # another mandatory condition failing => the income change alone does not make the citizen eligible
    assert r_(240000, age=16).status is ER.NOT_ELIGIBLE
    # another mandatory condition unresolved => not eligible-proven either
    assert run(grp("AND", INCOME(id="inc"), ADULT(id="adult")), {"annual_household_income": 240000}).status is ER.UNKNOWN
    boundary = run(grp("AND", INCOME(id="inc")), {"annual_household_income": 300000})
    assert boundary.status is ER.ELIGIBLE                                           # <= is inclusive


# --- result contents -------------------------------------------------------------------------------------------------
def test_result_contains_all_required_fields():
    r = evaluate_rule(rule(grp("AND", INCOME(id="a"), ADULT(id="b"), MAKE["U"]()), rule_id="rule-9", version=7),
                      {"annual_household_income": 1, "age": 5}, as_of=AS_OF, now=NOW, state_version=3)
    d = r.to_dict()
    assert d["status"] == "NOT_ELIGIBLE" and d["rule_id"] == "rule-9" and d["rule_version"] == 7 and d["state_version"] == 3
    assert d["passed_conditions"] == ["a"] and d["failed_conditions"] == ["b"] and len(d["unknown_conditions"]) == 1
    assert d["sources"] == [SRC.to_dict()] and d["evaluated_at"] == NOW.isoformat() and d["as_of"] == AS_OF.isoformat()
    assert {c["code"] for c in d["reason_codes"]} >= {"RULE_LOGIC_UNSATISFIED"} and len(d["conditions"]) == 3
    assert all(c["reason_code"] for c in d["conditions"]) and d["input_hash"]


def test_eligible_result_has_structured_reason():
    r = run(grp("AND", INCOME()), {"annual_household_income": 1})
    assert [c["code"] for c in r.reason_codes] == ["ALL_REQUIRED_CONDITIONS_SATISFIED"]


# --- rule version / validity selection --------------------------------------------------------------------------------
def d(y, m=1):
    return datetime(y, m, 1, tzinfo=timezone.utc)


def test_highest_approved_version_wins_and_unapproved_never_preferred():
    v1, v2 = rule(grp("AND", INCOME()), version=1), rule(grp("AND", INCOME()), version=2, rule_id="r2")
    v3 = rule(grp("AND", INCOME()), version=3, status=RS.CANDIDATE, rule_id="r3")
    chosen, notes = select_rule([v1, v3, v2], AS_OF)
    assert chosen.version == 2 and notes == []


def test_effective_windows_select_version_by_date():
    v1 = rule(grp("AND", INCOME(300000)), version=1, effective_to=d(2025))
    v2 = rule(grp("AND", INCOME(200000)), version=2, rule_id="r2", effective_from=d(2025))
    assert select_rule([v1, v2], d(2024))[0].version == 1
    assert select_rule([v1, v2], d(2025))[0].version == 2          # boundaries: from inclusive, to exclusive
    assert select_rule([v1, v2], d(2026))[0].version == 2
    inc = {"annual_household_income": 250000}
    assert evaluate_scheme("S1", [v1, v2], inc, as_of=d(2024), now=NOW).status is ER.ELIGIBLE
    assert evaluate_scheme("S1", [v1, v2], inc, as_of=d(2026), now=NOW).status is ER.NOT_ELIGIBLE


def test_no_rule_and_not_yet_effective_are_unknown():
    r = evaluate_scheme("S1", [], {}, as_of=AS_OF, now=NOW)
    assert r.status is ER.UNKNOWN and r.rule_id is None and r.reason_codes == [{"code": "NO_RULE"}]
    future = rule(grp("AND", INCOME()), effective_from=d(2030))
    assert evaluate_scheme("S1", [future], {"annual_household_income": 1}, as_of=AS_OF, now=NOW).status is ER.UNKNOWN


def test_conflicting_version_makes_scheme_unknown_even_with_approved_version():
    ok = rule(grp("AND", INCOME()), version=1)
    bad = rule(grp("AND", INCOME()), version=2, status=RS.CONFLICTING, rule_id="r2")
    r = evaluate_scheme("S1", [ok, bad], {"annual_household_income": 1}, as_of=AS_OF, now=NOW)
    assert r.status is ER.UNKNOWN and any(c["code"] == "RULE_CONFLICT" for c in r.reason_codes)


def test_only_unapproved_rule_gives_provisional_unknown():
    r = evaluate_scheme("S1", [rule(grp("AND", INCOME()), status=RS.CANDIDATE)], {"annual_household_income": 1},
                        as_of=AS_OF, now=NOW)
    assert r.status is ER.UNKNOWN and r.provisional_status is ER.ELIGIBLE


# --- reproducibility -----------------------------------------------------------------------------------------------------
def test_same_rule_and_input_reproduce_identical_result():
    mk = lambda: rule(grp("AND", INCOME(id="i"), ADULT(id="a"), id="root"))  # noqa: E731
    attrs = {"annual_household_income": 240000, "age": 30, "unrelated": 1}
    a = evaluate_rule(mk(), attrs, as_of=AS_OF, now=NOW)
    b = evaluate_rule(mk(), dict(reversed(list(attrs.items()))), as_of=AS_OF, now=NOW)
    assert a.to_dict() == b.to_dict()


def test_input_hash_tracks_exactly_the_inputs_that_matter():
    mk = lambda thr=300000: rule(grp("AND", INCOME(thr, id="i"), id="root"))  # noqa: E731
    base = evaluate_rule(mk(), {"annual_household_income": 1, "age": 5}, as_of=AS_OF, now=NOW).input_hash
    assert evaluate_rule(mk(), {"annual_household_income": 1, "age": 99}, as_of=AS_OF, now=NOW).input_hash == base   # unused attr
    assert evaluate_rule(mk(), {"annual_household_income": 2}, as_of=AS_OF, now=NOW).input_hash != base             # used attr
    assert evaluate_rule(mk(200000), {"annual_household_income": 1}, as_of=AS_OF, now=NOW).input_hash != base      # rule change
    assert evaluate_rule(mk(), {"annual_household_income": 1}, as_of=d(2030), now=NOW).input_hash != base          # as_of


def test_evaluation_does_not_mutate_inputs():
    attrs = {"annual_household_income": 1, "receiving_schemes": ["A"]}
    snapshot = {"annual_household_income": 1, "receiving_schemes": ["A"]}
    run(grp("AND", INCOME(), cond("receiving_schemes", "contains", "A", "string")), attrs)
    assert attrs == snapshot


def test_approved_rule_is_blocked_when_source_is_not_verified():
    from app.engine.rule_model import SourceRef

    candidate_source = SourceRef("src-candidate", "https://example.org/rule", "candidate", True)
    result = run(grp("AND", INCOME(source=candidate_source)), {"annual_household_income": 1000})
    assert result.status is ER.UNKNOWN
    assert result.provisional_status is ER.ELIGIBLE
    assert result.authoritative is False
    assert any(item["code"] == "SOURCE_UNVERIFIED" for item in result.reason_codes)


def test_approved_rule_is_blocked_when_supporting_passage_is_missing():
    from app.engine.rule_model import SourceRef

    source_without_passage = SourceRef("src-no-passage", "https://example.org/rule", "approved", False)
    result = run(grp("AND", INCOME(source=source_without_passage)), {"annual_household_income": 1000})
    assert result.status is ER.UNKNOWN
    assert result.authoritative is False
    assert any(item["code"] == "SOURCE_UNVERIFIED" for item in result.reason_codes)


def test_approved_rule_is_blocked_when_condition_has_no_source():
    result = run(grp("AND", INCOME(source=None)), {"annual_household_income": 1000})
    assert result.status is ER.UNKNOWN
    assert result.authoritative is False
    assert any(item["code"] == "SOURCE_MISSING" for item in result.reason_codes)
