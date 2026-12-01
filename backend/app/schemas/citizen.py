import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CitizenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    synthetic_ref: str
    display_name: str
    is_synthetic: bool


class CitizenStateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    version: int
    attributes: dict
    valid_from: datetime
    recorded_at: datetime
    source_event_id: uuid.UUID | None = None


class CitizenEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    event_type: str
    payload: dict
    effective_at: datetime
    recorded_at: datetime


class EvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    scheme_id: uuid.UUID
    scheme_code: str
    scheme_name: str
    state_id: uuid.UUID
    rule_version: int | None
    rule_status: str | None
    authoritative: bool
    result: str
    reasons: list
    reason_codes: list
    detail: dict | None
    as_of: datetime | None
    evaluated_at: datetime
