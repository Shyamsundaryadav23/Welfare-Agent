import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import DependencyType, GroupOperator, Operator, ReviewStatus, ValueType
from app.database.base import Base, created_at_col, enum_col, uuid_pk


class EligibilityRule(Base):
    """One *version* of a scheme's structured rule. New versions never overwrite old ones."""

    __tablename__ = "eligibility_rules"
    __table_args__ = (UniqueConstraint("scheme_id", "version"),
                      CheckConstraint("version >= 1", name="version_positive"))

    id: Mapped[uuid.UUID] = uuid_pk()
    scheme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schemes.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[ReviewStatus] = mapped_column(enum_col(ReviewStatus), default=ReviewStatus.CANDIDATE, index=True)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at_col()

    scheme: Mapped["Scheme"] = relationship(back_populates="rules")  # noqa: F821
    groups: Mapped[list["RuleGroup"]] = relationship(
        back_populates="rule", cascade="all, delete-orphan", order_by="RuleGroup.ordinal")
    conditions: Mapped[list["RuleCondition"]] = relationship(
        back_populates="rule", cascade="all, delete-orphan", order_by="RuleCondition.ordinal")


class RuleGroup(Base):
    """Boolean group node. The logical operator is *stored*, never assumed.

    AND / OR need >= 1 child; NOT needs exactly 1 child. Children are sub-groups or conditions.
    Exactly one root group (parent_group_id IS NULL) exists per rule.
    """

    __tablename__ = "rule_groups"
    __table_args__ = (
        UniqueConstraint("rule_id", "parent_group_id", "ordinal", postgresql_nulls_not_distinct=True),
        Index("uq_rule_groups_one_root", "rule_id", unique=True, postgresql_where=text("parent_group_id IS NULL")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("eligibility_rules.id", ondelete="CASCADE"), index=True)
    parent_group_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rule_groups.id", ondelete="CASCADE"),
                                                              index=True)
    operator: Mapped[GroupOperator] = mapped_column(enum_col(GroupOperator, 8))
    ordinal: Mapped[int] = mapped_column(Integer, default=0)
    label: Mapped[str | None] = mapped_column(Text)

    rule: Mapped[EligibilityRule] = relationship(back_populates="groups")


class RuleCondition(Base):
    __tablename__ = "rule_conditions"
    __table_args__ = (UniqueConstraint("group_id", "ordinal"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("eligibility_rules.id", ondelete="CASCADE"), index=True)
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rule_groups.id", ondelete="CASCADE"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    attribute: Mapped[str] = mapped_column(String(100), index=True)
    operator: Mapped[Operator] = mapped_column(enum_col(Operator))
    value: Mapped[object | None] = mapped_column(JSONB)
    value_type: Mapped[ValueType] = mapped_column(enum_col(ValueType))
    unit: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[ReviewStatus] = mapped_column(enum_col(ReviewStatus, name="condition_status"),
                                                 default=ReviewStatus.CANDIDATE)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scheme_sources.id", ondelete="SET NULL"))
    description: Mapped[str | None] = mapped_column(Text)

    rule: Mapped[EligibilityRule] = relationship(back_populates="conditions")


class SchemeDependency(Base):
    """Explicit dependency edge used to find which schemes a change can affect.

    Either ``attribute`` (citizen attribute the scheme depends on) or ``depends_on_scheme_id``
    (another scheme) must be set.
    """

    __tablename__ = "scheme_dependencies"
    __table_args__ = (
        CheckConstraint("attribute IS NOT NULL OR depends_on_scheme_id IS NOT NULL", name="has_target"),
        UniqueConstraint("scheme_id", "dependency_type", "attribute", "depends_on_scheme_id",
                         postgresql_nulls_not_distinct=True),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    scheme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schemes.id", ondelete="CASCADE"), index=True)
    dependency_type: Mapped[DependencyType] = mapped_column(enum_col(DependencyType))
    attribute: Mapped[str | None] = mapped_column(String(100), index=True)
    depends_on_scheme_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("schemes.id", ondelete="CASCADE"),
                                                                   index=True)
    status: Mapped[ReviewStatus] = mapped_column(enum_col(ReviewStatus), default=ReviewStatus.CANDIDATE)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_col()
