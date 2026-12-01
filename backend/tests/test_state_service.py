from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.core.enums import ProposalStatus
from app.engine.state_schema import EventData
from app.models import Citizen, CitizenEvent, CitizenState, EventProposal
from app.services import state_service as svc

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def income_event(new=240000, old=None, days_ago=1, etype="income_change"):
    ch = {"annual_household_income": {"new": new}}
    if old is not None:
        ch["annual_household_income"]["old"] = old
    return EventData(etype, NOW() - timedelta(days=days_ago), ch, "note")


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_initial_state_is_event_backed_and_validated(db, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    s = svc.get_current_state(db, c.id)
    assert s.version == 1 and s.attributes["age"] == 30 and s.source_event_id is not None
    ev = db.get(CitizenEvent, s.source_event_id)
    assert ev.event_type == "initial_state" and ev.recorded_at >= ev.effective_at - timedelta(seconds=1)


def test_initial_state_rejects_invalid_and_duplicates(db, make_stateful_citizen):
    c = Citizen(synthetic_ref="X", display_name="x")
    db.add(c)
    db.flush()
    with pytest.raises(svc.EventValidationError) as e:
        svc.create_initial_state(db, c.id, {"age": "x", "shoe": 1})
    assert {i.code for i in e.value.issues} == {"INVALID_TYPE", "UNSUPPORTED_ATTRIBUTE"}
    assert count(db, CitizenState) == 0
    svc.create_initial_state(db, c.id, {"age": 30})
    with pytest.raises(svc.StateConflictError) as e2:
        svc.create_initial_state(db, c.id, {"age": 31})
    assert e2.value.code == "INITIAL_STATE_EXISTS"


def test_proposal_does_not_change_state_until_confirmed(db, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    p = svc.propose_event(db, c.id, income_event(old=320000))
    db.commit()
    assert p.status is ProposalStatus.PROPOSED and p.base_state_version == 1
    assert svc.get_current_state(db, c.id).version == 1 and count(db, CitizenEvent) == 1      # only the initial event
    ev, prev, new = svc.create_new_state(db, p)
    db.commit()
    assert (prev.version, new.version) == (1, 2) and new.attributes["annual_household_income"] == 240000
    assert new.attributes["age"] == 30 and new.source_event_id == ev.id
    assert p.status is ProposalStatus.CONFIRMED and p.resulting_event_id == ev.id


def test_history_is_never_mutated(db, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    before = [(s.version, dict(s.attributes), s.valid_from, s.recorded_at) for s in svc.get_state_history(db, c.id)]
    for inc in (240000, 200000, 150000):
        p = svc.propose_event(db, c.id, income_event(new=inc))
        svc.create_new_state(db, p)
        db.commit()
    hist = svc.get_state_history(db, c.id)
    assert [s.version for s in hist] == [1, 2, 3, 4]
    assert [(s.version, dict(s.attributes), s.valid_from, s.recorded_at) for s in hist[:1]] == before
    assert [s.attributes["annual_household_income"] for s in hist] == [320000, 240000, 200000, 150000]
    with pytest.raises(DBAPIError):                      # and the database itself refuses rewrites
        db.execute(text("UPDATE citizen_states SET version = version"))
    db.rollback()


def test_effective_and_recorded_dates_are_separate(db, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    eff = NOW() - timedelta(days=30)
    p = svc.propose_event(db, c.id, income_event(days_ago=30))
    ev, _, new = svc.create_new_state(db, p)
    db.commit()
    assert abs(new.valid_from - eff) < timedelta(seconds=5) and new.recorded_at - new.valid_from > timedelta(days=29)
    assert ev.effective_at == new.valid_from and ev.recorded_at > ev.effective_at


def test_invalid_events_are_not_proposed(db, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    with pytest.raises(svc.EventValidationError) as e:
        svc.propose_event(db, c.id, income_event(old=999))
    assert e.value.issues[0].code == "CONTRADICTORY_OLD_VALUE"
    assert count(db, EventProposal) == 0


def test_event_for_citizen_without_state_is_rejected(db):
    c = Citizen(synthetic_ref="NOSTATE", display_name="x")
    db.add(c)
    db.flush()
    assert svc.validate_event(db, c.id, income_event())[0].code == "NO_INITIAL_STATE"


def test_confirming_twice_or_after_rejection_fails(db, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    p = svc.propose_event(db, c.id, income_event())
    svc.create_new_state(db, p)
    db.commit()
    with pytest.raises(svc.StateConflictError) as e:
        svc.create_new_state(db, p)
    assert e.value.code == "PROPOSAL_NOT_PENDING"
    p2 = svc.propose_event(db, c.id, income_event(new=100000))
    svc.reject_proposal(db, p2, None)
    db.commit()
    with pytest.raises(svc.StateConflictError):
        svc.create_new_state(db, p2)
    assert svc.get_current_state(db, c.id).version == 2


def test_stale_proposal_is_refused(db, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    a = svc.propose_event(db, c.id, income_event(new=240000))
    b = svc.propose_event(db, c.id, income_event(new=200000))
    db.commit()
    svc.create_new_state(db, a)
    db.commit()
    with pytest.raises(svc.StateConflictError) as e:
        svc.create_new_state(db, b)
    assert e.value.code == "STALE_PROPOSAL"
    assert svc.get_current_state(db, c.id).attributes["annual_household_income"] == 240000


def test_confirmation_is_atomic_when_state_write_fails(db, make_stateful_citizen, monkeypatch):
    c = make_stateful_citizen({"age": 30, "annual_household_income": 320000})
    p = svc.propose_event(db, c.id, income_event())
    db.commit()
    events_before = count(db, CitizenEvent)

    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(svc, "append_state", boom)
    with pytest.raises(RuntimeError):
        svc.create_new_state(db, p)
    db.commit()
    db.expire_all()
    assert count(db, CitizenEvent) == events_before                 # event insert rolled back with the failed state
    assert svc.get_current_state(db, c.id).version == 1
    assert db.get(EventProposal, p.id).status is ProposalStatus.PROPOSED   # still retryable


def test_revalidation_at_confirmation_catches_changed_conditions(db, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30}, days_ago=10)
    p = svc.propose_event(db, c.id, EventData("age_update", NOW() - timedelta(days=1), {"age": {"new": 31}}))
    db.commit()
    p.changes = {"age": {"new": 5}}          # simulate tampering of the stored proposal (age decrease)
    db.commit()
    with pytest.raises(svc.EventValidationError):
        svc.create_new_state(db, p)
    assert svc.get_current_state(db, c.id).version == 1


def test_clearing_an_attribute_creates_state_without_it(db, make_stateful_citizen):
    c = make_stateful_citizen({"age": 30, "state_of_residence": "Kerala"})
    p = svc.propose_event(db, c.id, EventData("relocation", NOW() - timedelta(days=1), {"state_of_residence": {"new": None}}))
    _, prev, new = svc.create_new_state(db, p)
    db.commit()
    assert "state_of_residence" in prev.attributes and "state_of_residence" not in new.attributes
