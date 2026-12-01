"""Immutable, database-independent representation of a stored rule."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Union

from app.core.enums import GroupOperator, Operator, ReviewStatus, ValueType


class ReasonCode(str, Enum):
    # condition-level
    CONDITION_PASSED = "CONDITION_PASSED"
    CONDITION_FAILED = "CONDITION_FAILED"
    MISSING_VALUE = "MISSING_VALUE"
    INVALID_VALUE = "INVALID_VALUE"                      # citizen value has the wrong type / is out of schema
    UNKNOWN_ATTRIBUTE = "UNKNOWN_ATTRIBUTE"
    UNSUPPORTED_OPERATOR = "UNSUPPORTED_OPERATOR"        # operator not supported for this attribute type
    INVALID_OPERAND = "INVALID_OPERAND"                  # expected value malformed for the operator
    RULE_TYPE_MISMATCH = "RULE_TYPE_MISMATCH"            # expected value's type does not fit the attribute
    UNIT_MISMATCH = "UNIT_MISMATCH"
    CONDITION_NOT_VALID_AT_DATE = "CONDITION_NOT_VALID_AT_DATE"
    # structure-level
    EMPTY_GROUP = "EMPTY_GROUP"
    INVALID_NOT_ARITY = "INVALID_NOT_ARITY"
    # rule-level (authority)
    NO_RULE = "NO_RULE"
    RULE_UNAPPROVED = "RULE_UNAPPROVED"
    RULE_CONFLICT = "RULE_CONFLICT"
    CONDITION_UNAPPROVED = "CONDITION_UNAPPROVED"
    CONDITION_CONFLICT = "CONDITION_CONFLICT"
    SOURCE_UNVERIFIED = "SOURCE_UNVERIFIED"
    SOURCE_MISSING = "SOURCE_MISSING"
    # final-status explanations
    ALL_REQUIRED_CONDITIONS_SATISFIED = "ALL_REQUIRED_CONDITIONS_SATISFIED"
    RULE_LOGIC_UNSATISFIED = "RULE_LOGIC_UNSATISFIED"
    EVIDENCE_INSUFFICIENT = "EVIDENCE_INSUFFICIENT"


@dataclass(frozen=True)
class SourceRef:
    source_id: str | None = None
    url: str | None = None
    verification_status: str | None = None
    has_passage: bool = False

    def to_dict(self) -> dict:
        return {"source_id": self.source_id, "url": self.url, "verification_status": self.verification_status,
                "has_supporting_passage": self.has_passage}


@dataclass(frozen=True)
class ConditionSpec:
    id: str
    attribute: str
    operator: Operator
    value: Any
    value_type: ValueType
    unit: str | None = None
    source: SourceRef | None = None
    status: ReviewStatus = ReviewStatus.CANDIDATE
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    description: str | None = None


@dataclass(frozen=True)
class GroupSpec:
    id: str
    operator: GroupOperator
    children: tuple[Union["GroupSpec", ConditionSpec], ...] = field(default_factory=tuple)
    label: str | None = None


@dataclass(frozen=True)
class RuleSpec:
    rule_id: str
    scheme_code: str
    version: int
    status: ReviewStatus
    root: GroupSpec
    effective_from: datetime | None = None
    effective_to: datetime | None = None


def iter_conditions(node: GroupSpec | ConditionSpec):
    if isinstance(node, ConditionSpec):
        yield node
        return
    for child in node.children:
        yield from iter_conditions(child)


def rule_attributes(rule: RuleSpec) -> set[str]:
    return {c.attribute for c in iter_conditions(rule.root)}


def node_to_dict(node: GroupSpec | ConditionSpec) -> dict:
    """Canonical, JSON-safe structure (used for hashing and API output)."""
    if isinstance(node, ConditionSpec):
        return {"type": "condition", "id": node.id, "attribute": node.attribute, "operator": node.operator.value,
                "value": node.value, "value_type": node.value_type.value, "unit": node.unit,
                "status": node.status.value,
                "valid_from": node.valid_from.isoformat() if node.valid_from else None,
                "valid_to": node.valid_to.isoformat() if node.valid_to else None,
                "source": node.source.to_dict() if node.source else None, "description": node.description}
    return {"type": "group", "id": node.id, "operator": node.operator.value, "label": node.label,
            "children": [node_to_dict(c) for c in node.children]}
