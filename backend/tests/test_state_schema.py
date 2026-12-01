from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.engine.state_schema import (
    EventData, apply_changes, compare_states, validate_attributes, validate_event,
)

NOW = datetime(2025, 6, 1, tzinfo=timezone.utc)
CURRENT_FROM = NOW - timedelta(days=100)


def codes(issues):
    return sorted({i.code for i in issues})


# --- attribute schema -----------------------------------------------------------------------------------------------
def test_valid_snapshot_has_no_issues():
    assert validate_attributes({"age": 30, "gender": "male", "annual_household_income": 240000.5, "is_student": False,
                                "receiving_schemes": ["A", "B"], "state_of_residence": "Kerala"}) == []


@pytest.mark.parametrize("attrs,code", [
    ({"shoe_size": 9}, "UNSUPPORTED_ATTRIBUTE"),
    ({"age": "thirty"}, "INVALID_TYPE"), ({"age": True}, "INVALID_TYPE"), ({"age": 30.5}, "INVALID_TYPE"),
    ({"age": float("nan")}, "INVALID_TYPE"), ({"age": None}, "INVALID_TYPE"),
    ({"age": -1}, "OUT_OF_RANGE"), ({"age": 131}, "OUT_OF_RANGE"),
    ({"annual_household_income": -5}, "OUT_OF_RANGE"), ({"disability_percentage": 101}, "OUT_OF_RANGE"),
    ({"household_size": 0}, "OUT_OF_RANGE"),
    ({"gender": "robot"}, "INVALID_ENUM"), ({"residence_type": "Rural"}, "INVALID_ENUM"),
    ({"state_of_residence": "  "}, "INVALID_TYPE"),
    ({"is_student": "yes"}, "INVALID_TYPE"), ({"is_student": 1}, "INVALID_TYPE"),
    ({"receiving_schemes": "A"}, "INVALID_TYPE"), ({"receiving_schemes": ["A", "A"]}, "INVALID_TYPE"),
    ({"receiving_schemes": [1]}, "INVALID_TYPE"),
])
def test_invalid_snapshot_values_are_rejected(attrs, code):
    assert code in codes(validate_attributes(attrs))


# --- event validation -------------------------------------------------------------------------------------------------
def ev(changes, event_type="other", effective=NOW - timedelta(days=1), current=None, **kw):
    cur = {"age": 30, "annual_household_income": 320000, "marital_status": "single", "education_level": "secondary",
           "state_of_residence": "Kerala"} if current is None else current
    return validate_event(EventData(event_type, effective, changes), cur, CURRENT_FROM, now=NOW, **kw)


def test_valid_event_has_no_issues():
    assert ev({"annual_household_income": {"new": 240000, "old": 320000}}, "income_change") == []


@pytest.mark.parametrize("changes,etype,code", [
    ({"shoe_size": {"new": 9}}, "other", "UNSUPPORTED_ATTRIBUTE"),
    ({"age": {"new": "x"}}, "other", "INVALID_TYPE"),
    ({"annual_household_income": {"new": -1}}, "other", "OUT_OF_RANGE"),
    ({"annual_household_income": {"new": 1, "old": 999}}, "other", "CONTRADICTORY_OLD_VALUE"),
    ({"annual_household_income": {"new": 320000}}, "other", "NO_EFFECTIVE_CHANGE"),
    ({"age": {"new": 29}}, "other", "INVALID_TRANSITION"),                       # age cannot decrease
    ({"marital_status": {"new": "widowed"}}, "other", "INVALID_TRANSITION"),     # single -> widowed not allowed
    ({"education_level": {"new": "primary"}}, "other", "INVALID_TRANSITION"),    # cannot move backwards
    ({"age": {"new": 31}}, "income_change", "ATTRIBUTE_NOT_ALLOWED_FOR_EVENT"),
    ({"annual_household_income": {}}, "other", "INVALID_CHANGE"),
    ({"annual_household_income": {"new": 1, "extra": 2}}, "other", "INVALID_CHANGE"),
    ({"is_student": {"new": None}}, "other", "NO_EFFECTIVE_CHANGE"),             # clearing something that is not set
    ({}, "other", "EMPTY_EVENT"),
    ({"age": {"new": 31}}, "teleportation", "UNSUPPORTED_EVENT_TYPE"),
])
def test_invalid_events_are_rejected(changes, etype, code):
    assert code in codes(ev(changes, etype))


def test_allowed_transitions_pass():
    assert ev({"marital_status": {"new": "married"}}, "marital_status_change") == []
    assert ev({"education_level": {"new": "graduate"}}, "education_change") == []
    assert ev({"age": {"new": 31}}, "age_update") == []


def test_dates_effective_before_current_state_or_in_future_are_rejected():
    c = {"annual_household_income": {"new": 1}}
    assert "EVENT_BEFORE_CURRENT_STATE" in codes(ev(c, effective=CURRENT_FROM - timedelta(seconds=1)))
    assert "EFFECTIVE_DATE_IN_FUTURE" in codes(ev(c, effective=NOW + timedelta(days=1)))
    assert ev(c, effective=CURRENT_FROM) == []                                    # boundary allowed
    assert "INVALID_DATE" in codes(ev(c, effective=datetime(2025, 5, 1)))        # naive datetime


def test_same_day_event_after_current_state_is_valid():
    current_from = datetime(2025, 6, 1, 9, 0, tzinfo=timezone.utc)
    report_time = datetime(2025, 6, 1, 10, 0, tzinfo=timezone.utc)
    event = EventData("income_change", report_time, {"annual_household_income": {"new": 240000}})
    assert validate_event(event, {"annual_household_income": 320000}, current_from, now=report_time) == []


def test_one_bad_change_rejects_the_whole_event_and_reports_all_problems():
    issues = ev({"annual_household_income": {"new": 1}, "age": {"new": "x"}, "shoe": {"new": 1}})
    assert {"INVALID_TYPE", "UNSUPPORTED_ATTRIBUTE"} <= set(codes(issues))


def test_clearing_a_set_value_is_a_valid_change():
    assert ev({"state_of_residence": {"new": None}}) == []


def test_apply_changes_returns_new_snapshot_without_mutating_input():
    cur = {"age": 30, "receiving_schemes": ["A"], "state_of_residence": "Kerala"}
    out = apply_changes(cur, {"age": {"new": 31}, "state_of_residence": {"new": None}})
    assert out == {"age": 31, "receiving_schemes": ["A"]} and cur == {"age": 30, "receiving_schemes": ["A"], "state_of_residence": "Kerala"}
    out["receiving_schemes"].append("B")
    assert cur["receiving_schemes"] == ["A"]


# --- compare_states -----------------------------------------------------------------------------------------------------------
def test_compare_states_reports_added_removed_changed():
    a, b = SimpleNamespace(version=1, attributes={"age": 30, "x": 1, "same": 5}), SimpleNamespace(version=2, attributes={"age": 31, "y": 2, "same": 5})
    d = compare_states(a, b)
    assert (d.from_version, d.to_version) == (1, 2)
    assert d.changes == {"age": {"old": 30, "new": 31, "kind": "changed"}, "x": {"old": 1, "new": None, "kind": "removed"},
                         "y": {"old": None, "new": 2, "kind": "added"}}
    assert d.changed_attributes == ["age", "x", "y"]


def test_compare_identical_states_is_empty_and_first_state_diff_is_all_added():
    s = SimpleNamespace(version=1, attributes={"age": 30})
    assert compare_states(s, s).changes == {}
    assert compare_states(None, s).changes == {"age": {"old": None, "new": 30, "kind": "added"}}


def test_clock_tick_advances_time_without_manual_attribute_changes():
    from datetime import datetime, timezone
    from app.engine.state_schema import EventData, validate_event, derive_temporal_attributes

    current_date = datetime(2025, 6, 1, tzinfo=timezone.utc)
    tick_date = datetime(2026, 6, 1, tzinfo=timezone.utc)
    attrs = {"date_of_birth": "2000-06-15", "residency_since": "2020-06-15"}
    event = EventData(event_type="clock_tick", effective_at=tick_date, changes={})
    assert validate_event(event, derive_temporal_attributes(attrs, current_date), current_date,
                          now=datetime(2026, 6, 1, 1, tzinfo=timezone.utc)) == []
    assert derive_temporal_attributes(attrs, tick_date) == {
        "date_of_birth": "2000-06-15", "residency_since": "2020-06-15",
        "age": 25, "residency_years": 5,
    }


def test_clock_tick_must_advance_time_and_must_not_carry_manual_changes():
    from datetime import datetime, timezone
    from app.engine.state_schema import EventData, validate_event

    current_date = datetime(2025, 6, 1, tzinfo=timezone.utc)
    now = datetime(2026, 6, 1, 1, tzinfo=timezone.utc)
    same_time = EventData(event_type="clock_tick", effective_at=current_date, changes={})
    assert {i.code for i in validate_event(same_time, {}, current_date, now=now)} == {"CLOCK_TICK_MUST_ADVANCE_TIME"}
    with_changes = EventData(event_type="clock_tick", effective_at=now, changes={"age": {"new": 30}})
    assert {i.code for i in validate_event(with_changes, {}, current_date, now=now)} == {
        "CLOCK_TICK_MUST_NOT_CHANGE_ATTRIBUTES"
    }
