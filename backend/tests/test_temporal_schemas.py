from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.engine import EventIn


def test_clock_tick_schema_accepts_empty_changes():
    body = EventIn(event_type="clock_tick", effective_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
    assert body.changes == {}


def test_clock_tick_schema_rejects_manual_attribute_changes():
    with pytest.raises(ValidationError):
        EventIn(event_type="clock_tick", effective_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
                changes={"age": {"new": 30}})


def test_other_events_still_require_changes():
    with pytest.raises(ValidationError):
        EventIn(event_type="income_change", effective_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
