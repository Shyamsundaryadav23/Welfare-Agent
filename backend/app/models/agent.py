import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import AgentRunStatus
from app.database.base import Base, created_at_col, enum_col, uuid_pk


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    citizen_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("citizens.id"), index=True)
    trigger_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("citizen_events.id"))
    status: Mapped[AgentRunStatus] = mapped_column(enum_col(AgentRunStatus), default=AgentRunStatus.PENDING)
    steps: Mapped[list] = mapped_column(JSONB, default=list)  # ordered audit trail
    result: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    schemes_evaluated: Mapped[int] = mapped_column(Integer, default=0)
    transitions_detected: Mapped[int] = mapped_column(Integer, default=0)
    mode: Mapped[str | None] = mapped_column(String(32))  # natural_language | structured
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("event_proposals.id"), index=True)
    initiated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    llm_used: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    model_name: Mapped[str | None] = mapped_column(String(200))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = created_at_col()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
