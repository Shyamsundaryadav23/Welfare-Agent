"""Append-only writes for citizen history. All writers go through here."""
import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Citizen, CitizenEvent, CitizenState


def append_state(db: Session, citizen_id: uuid.UUID, attributes: dict, valid_from: datetime,
                 recorded_by: uuid.UUID | None = None,
                 source_event_id: uuid.UUID | None = None) -> CitizenState:
    """Insert the next immutable state version (full snapshot). Serialised per citizen via row lock."""
    db.execute(select(Citizen.id).where(Citizen.id == citizen_id).with_for_update()).one()
    current = db.scalar(select(func.max(CitizenState.version)).where(CitizenState.citizen_id == citizen_id)) or 0
    state = CitizenState(citizen_id=citizen_id, version=current + 1, attributes=attributes,
                         valid_from=valid_from, recorded_by_user_id=recorded_by,
                         source_event_id=source_event_id)
    db.add(state)
    db.flush()
    return state


def append_event(db: Session, citizen_id: uuid.UUID, event_type: str, payload: dict, effective_at: datetime,
                 recorded_by: uuid.UUID | None = None) -> CitizenEvent:
    event = CitizenEvent(citizen_id=citizen_id, event_type=event_type, payload=payload,
                         effective_at=effective_at, recorded_by_user_id=recorded_by)
    db.add(event)
    db.flush()
    return event
