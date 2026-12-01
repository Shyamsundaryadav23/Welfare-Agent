import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.citizen import CitizenEventOut, CitizenStateOut


class EventIn(BaseModel):
    event_type: str = Field(min_length=1, max_length=100)
    effective_at: datetime
    changes: dict[str, dict[str, Any]] = Field(default_factory=dict, max_length=20)
    note: str | None = Field(default=None, max_length=1000)
    confirm: bool = False  # True = propose and confirm in one step (still fully validated)

    @model_validator(mode="after")
    def validate_change_shape(self):
        if self.event_type == "clock_tick" and self.changes:
            raise ValueError("clock_tick advances the as-of date; omit changes")
        if self.event_type != "clock_tick" and not self.changes:
            raise ValueError("an event must change at least one attribute")
        return self


class IssueOut(BaseModel):
    code: str
    message: str
    attribute: str | None = None


class ProposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    citizen_id: uuid.UUID
    event_type: str
    effective_at: datetime
    changes: dict
    note: str | None
    base_state_version: int
    status: str
    proposed_at: datetime
    resolved_at: datetime | None
    resulting_event_id: uuid.UUID | None

    @classmethod
    def from_orm_proposal(cls, p) -> "ProposalOut":
        return cls(id=p.id, citizen_id=p.citizen_id, event_type=p.event_type, effective_at=p.effective_at,
                   changes=p.changes, note=p.note, base_state_version=p.base_state_version, status=p.status.value,
                   proposed_at=p.proposed_at, resolved_at=p.resolved_at, resulting_event_id=p.resulting_event_id)


class TransitionOut(BaseModel):
    id: uuid.UUID
    scheme_code: str
    scheme_name: str
    transition_type: str
    from_result: str | None
    to_result: str
    from_rule_version: int | None
    to_rule_version: int | None
    changed_attributes: dict | None
    explanation: str | None
    evidence: list
    trigger_event_id: uuid.UUID | None
    detected_at: datetime


class PipelineOut(BaseModel):
    status: str
    run_id: uuid.UUID | None
    exhaustive: bool
    coverage: dict
    error: str | None = None


class ProposalResult(BaseModel):
    proposal: ProposalOut
    event: CitizenEventOut | None = None
    new_state: CitizenStateOut | None = None
    pipeline: PipelineOut | None = None
    transitions: list[TransitionOut] = []


class EvaluateRequest(BaseModel):
    citizen_id: uuid.UUID
    scheme_codes: list[str] | None = Field(default=None, max_length=100)
    state_version: int | None = Field(default=None, ge=1)
    persist: bool = False


class EligibilityChatIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    answers: dict[str, Any] = Field(default_factory=dict, max_length=20)


class DependencyOut(BaseModel):
    dependency_id: str
    scheme_code: str
    scheme_name: str
    dependency_type: str
    attribute: str | None
    status: str


class AttributeDependencies(BaseModel):
    attribute: str
    label: str
    unit: str | None
    dependencies: list[DependencyOut]
    exhaustive: bool
    coverage: dict
