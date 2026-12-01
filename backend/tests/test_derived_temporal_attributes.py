from datetime import datetime, timezone

import pytest

from app.engine.state_schema import derive_temporal_attributes, validate_attributes, EventData, validate_event


def dt(y, m, d):
    return datetime(y, m, d, tzinfo=timezone.utc)


def test_age_is_derived_from_date_of_birth_at_each_snapshot_date():
    attrs = {"date_of_birth": "2000-11-02", "age": 1}
    before = derive_temporal_attributes(attrs, dt(2026, 11, 1))
    on_birthday = derive_temporal_attributes(attrs, dt(2026, 11, 2))
    assert before["age"] == 25
    assert on_birthday["age"] == 26
    assert attrs["age"] == 1  # input snapshot was not mutated


def test_residency_years_is_derived_in_completed_calendar_years():
    attrs = {"residency_since": "2016-06-15"}
    before = derive_temporal_attributes(attrs, dt(2026, 6, 14))
    on_anniversary = derive_temporal_attributes(attrs, dt(2026, 6, 15))
    assert before["residency_years"] == 9
    assert on_anniversary["residency_years"] == 10


def test_future_birth_or_residency_dates_are_rejected_for_snapshot():
    issues = validate_attributes({"date_of_birth": "2027-01-01"}, as_of=dt(2026, 11, 1))
    assert any(i.code == "DATE_IN_FUTURE" for i in issues)
    issues = validate_attributes({"residency_since": "2027-01-01"}, as_of=dt(2026, 11, 1))
    assert any(i.code == "DATE_IN_FUTURE" for i in issues)


def test_birth_date_update_event_rejects_future_date_and_direct_age_override():
    current = {"date_of_birth": "2000-01-01", "age": 26}
    future = EventData("birth_date_change", dt(2026, 11, 1), {"date_of_birth": {"new": "2027-01-01"}})
    assert any(i.code == "DATE_IN_FUTURE" for i in validate_event(future, current, dt(2026, 1, 1), now=dt(2026, 11, 1)))
    override = EventData("age_update", dt(2026, 11, 1), {"age": {"old": 26, "new": 27}})
    assert any(i.code == "DERIVED_ATTRIBUTE_READ_ONLY" for i in validate_event(override, current, dt(2026, 1, 1), now=dt(2026, 11, 1)))


def test_date_attributes_require_iso_date_format():
    assert validate_attributes({"date_of_birth": "02-11-2000"})
    assert validate_attributes({"residency_since": "not a date"})
    assert not validate_attributes({"date_of_birth": "2000-11-02"}, as_of=dt(2026, 11, 1))
