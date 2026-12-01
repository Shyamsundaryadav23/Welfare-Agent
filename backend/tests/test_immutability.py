from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.models import Citizen, CitizenEvent, CitizenState
from app.services.citizen_service import append_event, append_state


def _citizen(db):
    c = Citizen(synthetic_ref="T-1", display_name="t")
    db.add(c)
    db.flush()
    return c


def test_state_versions_increment(db):
    c = _citizen(db)
    now = datetime.now(timezone.utc)
    versions = [append_state(db, c.id, {"age": 30 + i}, now).version for i in range(3)]
    db.commit()
    assert versions == [1, 2, 3]


def test_state_update_and_delete_blocked_by_database(db):
    c = _citizen(db)
    append_state(db, c.id, {"age": 30}, datetime.now(timezone.utc))
    db.commit()
    with pytest.raises((DBAPIError, IntegrityError)) as e:
        db.execute(text("UPDATE citizen_states SET attributes = '{\"age\": 99}'"))
    assert "append-only" in str(e.value)
    db.rollback()
    with pytest.raises((DBAPIError, IntegrityError)):
        db.execute(text("DELETE FROM citizen_states"))
    db.rollback()
    assert db.query(CitizenState).one().attributes == {"age": 30}


def test_orm_mutation_is_blocked_too(db):
    c = _citizen(db)
    st = append_state(db, c.id, {"age": 30}, datetime.now(timezone.utc))
    db.commit()
    st.attributes = {"age": 31}
    with pytest.raises((DBAPIError, IntegrityError)):
        db.commit()
    db.rollback()


def test_events_are_append_only_and_keep_two_times(db):
    c = _citizen(db)
    effective = datetime(2024, 1, 1, tzinfo=timezone.utc)
    ev = append_event(db, c.id, "job_loss", {"x": 1}, effective)
    db.commit()
    assert ev.effective_at == effective and ev.recorded_at > effective  # late-reported event
    with pytest.raises((DBAPIError, IntegrityError)):
        db.execute(text("UPDATE citizen_events SET event_type = 'other'"))
    db.rollback()


def test_duplicate_version_rejected(db):
    c = _citizen(db)
    now = datetime.now(timezone.utc)
    db.add_all([CitizenState(citizen_id=c.id, version=1, attributes={}, valid_from=now),
                CitizenState(citizen_id=c.id, version=1, attributes={}, valid_from=now)])
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_invalid_enum_value_rejected_by_check_constraint(db):
    with pytest.raises((DBAPIError, IntegrityError)):
        db.execute(text("INSERT INTO users(id,email,hashed_password,role) "
                        "VALUES (gen_random_uuid(),'x@example.com','h','SUPERUSER')"))
    db.rollback()


def test_migration_matches_models(migrated_database):
    from alembic import command
    command.check(migrated_database)  # raises if models drift from the migration
