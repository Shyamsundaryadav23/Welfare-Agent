"""Immutable temporal state engine (database layer).

Lifecycle:  propose_event -> validate -> (confirmation) create_new_state
* Nothing reaches citizen_states/citizen_events without passing validation AND an explicit confirmation.
* A confirmed event, its resulting state and the proposal's status change commit together or not at all (SAVEPOINT).
* Prior states are never modified (also enforced by DB triggers).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import ProposalStatus
from app.engine.state_schema import (
    EventData, Issue, apply_changes, derive_temporal_attributes, validate_attributes,
    validate_event as _validate_event_pure,
)
from app.models import Citizen, CitizenEvent, CitizenState, EventProposal
from app.services.citizen_service import append_state


class EventValidationError(Exception):
    def __init__(self, issues: list[Issue]):
        super().__init__("; ".join(f"{i.code}: {i.message}" for i in issues))
        self.issues = issues


class StateConflictError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def get_current_state(db: Session, citizen_id: uuid.UUID) -> CitizenState | None:
    return db.scalar(select(CitizenState).where(CitizenState.citizen_id == citizen_id)
                     .order_by(CitizenState.version.desc()).limit(1))


def get_state_history(db: Session, citizen_id: uuid.UUID) -> list[CitizenState]:
    return list(db.scalars(select(CitizenState).where(CitizenState.citizen_id == citizen_id)
                           .order_by(CitizenState.version)))


def _lock_citizen(db: Session, citizen_id: uuid.UUID) -> None:
    if db.execute(select(Citizen.id).where(Citizen.id == citizen_id).with_for_update()).first() is None:
        raise StateConflictError("CITIZEN_NOT_FOUND", "citizen does not exist")


def create_initial_state(db: Session, citizen_id: uuid.UUID, attributes: dict, *, valid_from: datetime | None = None,
                         recorded_by: uuid.UUID | None = None) -> CitizenState:
    when = valid_from or datetime.now(timezone.utc)
    issues = validate_attributes(attributes, as_of=when)
    if issues:
        raise EventValidationError(issues)
    attributes = derive_temporal_attributes(attributes, when)
    issues = validate_attributes(attributes, as_of=when)
    if issues:
        raise EventValidationError(issues)
    with db.begin_nested():
        _lock_citizen(db, citizen_id)
        if db.scalar(select(func.count()).select_from(CitizenState).where(CitizenState.citizen_id == citizen_id)):
            raise StateConflictError("INITIAL_STATE_EXISTS", "citizen already has a state; propose an event instead")
        event = CitizenEvent(citizen_id=citizen_id, event_type="initial_state", effective_at=when,
                             payload={"attributes": attributes}, recorded_by_user_id=recorded_by)
        db.add(event)
        db.flush()
        return append_state(db, citizen_id, dict(attributes), when, recorded_by, source_event_id=event.id)


def _as_event_data(p: EventProposal) -> EventData:
    return EventData(event_type=p.event_type, effective_at=p.effective_at, changes=p.changes, note=p.note)


def validate_event(db: Session, citizen_id: uuid.UUID, event: EventData, *, now: datetime | None = None) -> list[Issue]:
    current = get_current_state(db, citizen_id)
    if current is None:
        return [Issue("NO_INITIAL_STATE", "citizen has no recorded state; create an initial state first")]
    return _validate_event_pure(event, current.attributes, current.valid_from, now=now or datetime.now(timezone.utc))


def propose_event(db: Session, citizen_id: uuid.UUID, event: EventData, *, proposed_by: uuid.UUID | None = None,
                  now: datetime | None = None) -> EventProposal:
    issues = validate_event(db, citizen_id, event, now=now)
    if issues:
        raise EventValidationError(issues)
    current = get_current_state(db, citizen_id)
    proposal = EventProposal(citizen_id=citizen_id, event_type=event.event_type, effective_at=event.effective_at,
                             changes={k: dict(v) for k, v in event.changes.items()}, note=event.note,
                             base_state_version=current.version, proposed_by_user_id=proposed_by)
    db.add(proposal)
    db.flush()
    return proposal


def reject_proposal(db: Session, proposal: EventProposal, user_id: uuid.UUID | None) -> EventProposal:
    if proposal.status is not ProposalStatus.PROPOSED:
        raise StateConflictError("PROPOSAL_NOT_PENDING", f"proposal is already {proposal.status.value}")
    proposal.status = ProposalStatus.REJECTED
    proposal.resolved_by_user_id = user_id
    proposal.resolved_at = datetime.now(timezone.utc)
    db.flush()
    return proposal


def create_new_state(db: Session, proposal: EventProposal | uuid.UUID, *, confirmed_by: uuid.UUID | None = None,
                     now: datetime | None = None) -> tuple[CitizenEvent, CitizenState, CitizenState]:
    """Confirm a proposal: re-validate against the *current* state, then atomically write the immutable event and the
    next state version. Returns (event, previous_state, new_state)."""
    proposal_id = proposal.id if isinstance(proposal, EventProposal) else proposal
    now = now or datetime.now(timezone.utc)
    with db.begin_nested():
        cid = db.scalar(select(EventProposal.citizen_id).where(EventProposal.id == proposal_id))
        if cid is None:
            raise StateConflictError("PROPOSAL_NOT_FOUND", "proposal does not exist")
        _lock_citizen(db, cid)
        p = db.scalar(select(EventProposal).where(EventProposal.id == proposal_id).with_for_update())
        db.refresh(p)
        if p.status is not ProposalStatus.PROPOSED:
            raise StateConflictError("PROPOSAL_NOT_PENDING", f"proposal is already {p.status.value}")
        current = get_current_state(db, cid)
        if current is None or current.version != p.base_state_version:
            raise StateConflictError("STALE_PROPOSAL", "the citizen's state changed after this proposal was made; "
                                                       "propose the event again")
        issues = _validate_event_pure(_as_event_data(p), current.attributes, current.valid_from, now=now)
        if issues:
            raise EventValidationError(issues)
        new_attrs = apply_changes(current.attributes, p.changes)
        issues = validate_attributes(new_attrs, as_of=p.effective_at)
        if issues:
            raise EventValidationError(issues)
        new_attrs = derive_temporal_attributes(new_attrs, p.effective_at)
        issues = validate_attributes(new_attrs, as_of=p.effective_at)
        if issues:
            raise EventValidationError(issues)
        event = CitizenEvent(citizen_id=cid, event_type=p.event_type, effective_at=p.effective_at,
                             payload={"changes": p.changes, "note": p.note, "proposal_id": str(p.id),
                                      "base_state_version": current.version}, recorded_by_user_id=confirmed_by)
        db.add(event)
        db.flush()
        new_state = append_state(db, cid, new_attrs, p.effective_at, confirmed_by, source_event_id=event.id)
        p.status = ProposalStatus.CONFIRMED
        p.resolved_by_user_id = confirmed_by
        p.resolved_at = now
        p.resulting_event_id = event.id
        db.flush()
        return event, current, new_state
