import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import EligibilityResult, ExplanationGenerator, TransitionType
from app.database.base import Base, created_at_col, enum_col, uuid_pk


class EligibilityEvaluation(Base):
    __tablename__ = "eligibility_evaluations"
    __table_args__ = (Index("ix_evaluations_citizen_scheme_time", "citizen_id", "scheme_id", "evaluated_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    citizen_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("citizens.id"), index=True)
    scheme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schemes.id"), index=True)
    state_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("citizen_states.id"))
    rule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("eligibility_rules.id"))
    rule_version: Mapped[int | None] = mapped_column(Integer)  # retained even if the rule row is later superseded
    result: Mapped[EligibilityResult] = mapped_column(enum_col(EligibilityResult))
    provisional_result: Mapped[EligibilityResult | None] = mapped_column(
        enum_col(EligibilityResult, name="provisional_result"))  # what the logic yields if rule were approved
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    input_hash: Mapped[str | None] = mapped_column(String(64), index=True)  # sha256 of rule structure + inputs
    reasons: Mapped[list] = mapped_column(JSONB, default=list)  # per-condition outcomes
    reason_codes: Mapped[list] = mapped_column(JSONB, default=list)
    detail: Mapped[dict | None] = mapped_column(JSONB)  # group outcomes, passed/failed/unknown ids, rule status
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id"))
    evaluated_at: Mapped[datetime] = created_at_col()


class EligibilityTransition(Base):
    __tablename__ = "eligibility_transitions"
    __table_args__ = (Index("ix_transitions_citizen_scheme", "citizen_id", "scheme_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    citizen_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("citizens.id"), index=True)
    scheme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schemes.id"), index=True)
    from_evaluation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("eligibility_evaluations.id"))
    to_evaluation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("eligibility_evaluations.id"))
    from_result: Mapped[EligibilityResult | None] = mapped_column(enum_col(EligibilityResult, name="from_result"))
    to_result: Mapped[EligibilityResult] = mapped_column(enum_col(EligibilityResult, name="to_result"))
    transition_type: Mapped[TransitionType] = mapped_column(enum_col(TransitionType, 40))
    from_state_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("citizen_states.id"))
    to_state_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("citizen_states.id"))
    from_rule_version: Mapped[int | None] = mapped_column(Integer)
    to_rule_version: Mapped[int | None] = mapped_column(Integer)
    changed_attributes: Mapped[dict | None] = mapped_column(JSONB)
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id"))
    trigger_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("citizen_events.id"), index=True)
    detected_at: Mapped[datetime] = created_at_col()


class Explanation(Base):
    __tablename__ = "explanations"

    id: Mapped[uuid.UUID] = uuid_pk()
    evaluation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("eligibility_evaluations.id"), index=True)
    transition_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("eligibility_transitions.id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSONB, default=list)  # source ids + supporting passages
    generated_by: Mapped[ExplanationGenerator] = mapped_column(enum_col(ExplanationGenerator))
    model_name: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = created_at_col()
