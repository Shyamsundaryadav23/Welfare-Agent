from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.agents.interpretation import DraftChange
from app.agents.proposal import Clarification, build_proposal, choose_event_type

NOW = datetime(2025, 6, 1, tzinfo=timezone.utc)
EFF = NOW - timedelta(days=3)
CUR = SimpleNamespace(version=1, valid_from=NOW - timedelta(days=100),
                      attributes={"employment_status": "employed", "annual_household_income": 350000, "age": 40})


def dc(attr, new, old=None, ev="quote"):
    return DraftChange(attr, new, old, ev)


def build(changes, eff=EFF, cur=CUR, **kw):
    return build_proposal(changes, eff, cur, now=NOW, **kw)


def test_spec_example_builds_a_valid_proposal_with_old_values_from_stored_state():
    b = build([dc("employment_status", "unemployed"), dc("annual_household_income", 200000, 350000)])
    assert b.status == "ok" and b.event.event_type == "employment_change" and b.event.effective_at == EFF
    assert b.event.changes == {"employment_status": {"new": "unemployed", "old": "employed"},        # old NOT stated by the user -> from state
                               "annual_household_income": {"new": 200000, "old": 350000}}
    s = {x["attribute"]: x for x in b.summary}
    assert (s["annual_household_income"]["old_display"], s["annual_household_income"]["new_display"]) == ("₹3,50,000", "₹2,00,000")
    assert s["employment_status"]["old"] == "employed" and s["employment_status"]["old_source"] == "recorded state"
    assert s["employment_status"]["evidence"] == "quote" and b.clarifications == [] and b.issues == []


def test_missing_effective_date_defaults_to_report_time_when_optional():
    b = build([dc("annual_household_income", 200000)], eff=None)
    assert b.status == "ok" and b.event is not None
    assert b.event.effective_at == NOW
    assert b.clarifications == []
    assert b.summary[0]["new"] == 200000
    assert any("time it is reported" in warning for warning in b.warnings)


def test_stated_old_value_conflicting_with_record_is_a_clarification():
    b = build([dc("annual_household_income", 200000, old=400000)])
    assert b.status == "needs_clarification" and b.event is None
    c = b.clarifications[0]
    assert c.code == "CONFLICTING_OLD_VALUE" and c.attribute == "annual_household_income"
    assert "₹4,00,000" in c.question and "₹3,50,000" in c.question
    assert build([dc("annual_household_income", 200000, old=350000)]).status == "ok"                # matching statement is fine
    assert build([dc("employment_status", "unemployed", old="EMPLOYED ")]).status == "ok"           # case/space-insensitive for text


def test_stated_old_value_when_nothing_is_recorded_is_ignored_with_a_warning():
    cur = SimpleNamespace(version=1, valid_from=NOW - timedelta(days=100), attributes={"age": 40})
    b = build([dc("annual_household_income", 200000, old=350000)], cur=cur)
    assert b.status == "ok" and b.event.changes == {"annual_household_income": {"new": 200000}}      # no 'old' invented
    assert any("none is on record" in w for w in b.warnings)


def test_unsupported_mentions_need_confirmation_to_be_ignored():
    b = build([dc("annual_household_income", 200000)], unsupported=["favourite_colour"])
    assert b.status == "needs_clarification" and b.clarifications[0].code == "UNSUPPORTED_ATTRIBUTE_MENTION"
    ok = build([dc("annual_household_income", 200000)], unsupported=["favourite_colour"], ignore_unsupported=True)
    assert ok.status == "ok" and any("ignored unsupported" in w for w in ok.warnings)


def test_rejected_values_and_ambiguities_become_questions():
    b = build([dc("employment_status", "unemployed")], rejected=[{"attribute": "annual_household_income", "code": "VALUE_NOT_IN_MESSAGE"}],
              ambiguities=["Is the income monthly?"])
    codes = [c.code for c in b.clarifications]
    assert b.status == "needs_clarification" and codes == ["UNGROUNDED_OR_INVALID_VALUE", "AMBIGUOUS_MESSAGE"]
    assert "annual household income" in b.clarifications[0].question


def test_no_changes_found():
    b = build([])
    assert b.status == "needs_clarification" and b.clarifications[0].code == "NO_CHANGES_FOUND" and "Supported details" in b.clarifications[0].question


def test_date_problem_replaces_the_missing_date_question():
    p = Clarification("AMBIGUOUS_EFFECTIVE_DATE", "several dates")
    b = build([dc("age", 41)], eff=None, date_problem=p)
    assert [c.code for c in b.clarifications] == ["AMBIGUOUS_EFFECTIVE_DATE"]


def test_no_recorded_state_is_invalid():
    b = build([dc("age", 41)], cur=None)
    assert b.status == "invalid" and b.issues[0].code == "NO_INITIAL_STATE"


@pytest.mark.parametrize("changes,eff,code", [
    ([dc("age", 39)], EFF, "INVALID_TRANSITION"),                                  # age cannot decrease
    ([dc("annual_household_income", 350000)], EFF, "NO_EFFECTIVE_CHANGE"),
    ([dc("annual_household_income", 1)], NOW + timedelta(days=9), "EFFECTIVE_DATE_IN_FUTURE"),
    ([dc("annual_household_income", 1)], NOW - timedelta(days=200), "EVENT_BEFORE_CURRENT_STATE"),
    ([dc("annual_household_income", -1)], EFF, "OUT_OF_RANGE"),
])
def test_engine_validation_failures_make_the_proposal_invalid(changes, eff, code):
    b = build(changes, eff=eff)
    assert b.status == "invalid" and code in [i.code for i in b.issues]


@pytest.mark.parametrize("attrs,hint,expected", [
    ({"annual_household_income"}, None, "income_change"), ({"employment_status", "annual_household_income"}, None, "employment_change"),
    ({"state_of_residence", "residence_type"}, None, "relocation"), ({"age"}, None, "age_update"),
    ({"employment_status", "age"}, None, "other"), ({"annual_household_income"}, "employment_change", "employment_change"),
    ({"age"}, "employment_change", "age_update"), ({"age"}, "bogus", "age_update"),
])
def test_event_type_is_chosen_deterministically(attrs, hint, expected):
    assert choose_event_type(attrs, hint) == expected


def test_structured_event_type_is_honoured_verbatim_and_validated():
    ok = build([dc("annual_household_income", 1)], event_type_hint="income_change", structured=True)
    assert ok.status == "ok" and ok.event.event_type == "income_change"
    bad = build([dc("annual_household_income", 1), dc("age", 41)], event_type_hint="income_change", structured=True)
    assert bad.status == "invalid" and "ATTRIBUTE_NOT_ALLOWED_FOR_EVENT" in [i.code for i in bad.issues]      # not silently re-typed
    unk = build([dc("age", 41)], event_type_hint="teleport", structured=True)
    assert unk.status == "invalid" and unk.issues[0].code == "UNSUPPORTED_EVENT_TYPE"
    assert build([dc("annual_household_income", 1), dc("age", 41)], event_type_hint="income_change").event.event_type == "other"   # NL: derived


def test_no_changes_asks_what_changed_before_asking_for_a_date():
    b = build([], eff=None)
    assert [c.code for c in b.clarifications] == ["NO_CHANGES_FOUND"]
