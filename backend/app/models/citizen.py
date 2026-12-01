import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, Boolean,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import ProposalStatus
from app.database.base import Base, created_at_col, enum_col, uuid_pk


class Citizen(Base):
    """A *synthetic* citizen identity. No Aadhaar or other real identifiers are stored."""

    __tablename__ = "citizens"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), unique=True)
    synthetic_ref: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = created_at_col()

    user: Mapped["User | None"] = relationship(back_populates="citizen")  # noqa: F821
    states: Mapped[list["CitizenState"]] = relationship(back_populates="citizen", order_by="CitizenState.version")
    events: Mapped[list["CitizenEvent"]] = relationship(back_populates="citizen")


class CitizenState(Base):
    """Immutable, versioned snapshot of a citizen's circumstances.

    * ``valid_from``  = effective time (when it became true in the real world)
    * ``recorded_at`` = transaction time (when the system learned of it)
    UPDATE/DELETE are blocked by a database trigger (see migration), not just by convention.
    """

    __tablename__ = "citizen_states"
    __table_args__ = (
        UniqueConstraint("citizen_id", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_citizen_states_citizen_valid_from", "citizen_id", "valid_from"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    citizen_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("citizens.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    attributes: Mapped[dict] = mapped_column(JSONB)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = created_at_col()
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    source_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("citizen_events.id"))

    citizen: Mapped[Citizen] = relationship(back_populates="states")


class CitizenEvent(Base):
    """Append-only life event. ``effective_at`` may precede ``recorded_at`` (late-reported events)."""

    __tablename__ = "citizen_events"
    __table_args__ = (Index("ix_citizen_events_citizen_effective", "citizen_id", "effective_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    citizen_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("citizens.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(100), index=True)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = created_at_col()
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))

    citizen: Mapped[Citizen] = relationship(back_populates="events")


class EventProposal(Base):
    """A proposed (not yet applied) change. Mutable by design: PROPOSED -> CONFIRMED | REJECTED.

    Only a confirmed proposal produces an immutable CitizenEvent and CitizenState.
    """

    __tablename__ = "event_proposals"
    __table_args__ = (Index("ix_event_proposals_citizen_status", "citizen_id", "status"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    citizen_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("citizens.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(100))
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    changes: Mapped[dict] = mapped_column(JSONB)          # {attribute: {"new": v, "old": v?}}
    note: Mapped[str | None] = mapped_column(String(1000))
    base_state_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[ProposalStatus] = mapped_column(enum_col(ProposalStatus), default=ProposalStatus.PROPOSED)
    proposed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    proposed_at: Mapped[datetime] = created_at_col()
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resulting_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("citizen_events.id"))
