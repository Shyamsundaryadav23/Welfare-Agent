"""Condition-level evaluation. A condition yields exactly one of PASSED / FAILED / UNKNOWN.

Principles
* Never guess: anything that cannot be established is UNKNOWN, with a structured reason code.
* No implicit conversions: types and units must match exactly (booleans are not numbers; no currency/unit conversion).
* Strings compare after strip() + casefold(); everything else compares exactly.
* This module is about *data*; approval/authority gating happens at the rule level (evaluator.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Mapping

from app.core.attributes import ATTRIBUTES
from app.core.enums import Operator, ValueType
from app.engine.rule_model import ConditionSpec, ReasonCode, SourceRef

_NUM = (int, float)


class Outcome(str, Enum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ConditionResult:
    condition_id: str
    attribute: str
    operator: str
    expected: Any
    value_type: str
    unit: str | None
    actual: Any
    outcome: Outcome
    reason_code: ReasonCode
    status: str
    source: SourceRef | None
    description: str | None = None
    group_context: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {"condition_id": self.condition_id, "attribute": self.attribute, "operator": self.operator,
                "expected": self.expected, "value_type": self.value_type, "unit": self.unit, "actual": self.actual,
                "outcome": self.outcome.value, "reason_code": self.reason_code.value, "status": self.status,
                "source": self.source.to_dict() if self.source else None, "description": self.description,
                "group_context": list(self.group_context)}


def _is_num(v: Any) -> bool:
    return isinstance(v, _NUM) and not isinstance(v, bool)


def _norm(v: Any) -> Any:
    return v.strip().casefold() if isinstance(v, str) else v


_SCALAR_TYPES = {ValueType.NUMBER, ValueType.STRING, ValueType.BOOLEAN}
_ATTR_FAMILY = {"number": {ValueType.NUMBER, ValueType.NUMBER_LIST, ValueType.NUMBER_RANGE},
                "string": {ValueType.STRING, ValueType.STRING_LIST},
                "boolean": {ValueType.BOOLEAN},
                "array": {ValueType.STRING}}  # arrays hold strings; only `contains` is supported on them


def _scalar_ok(v: Any, vt: ValueType) -> bool:
    return (vt is ValueType.NUMBER and _is_num(v)) or (vt is ValueType.STRING and isinstance(v, str)) \
        or (vt is ValueType.BOOLEAN and isinstance(v, bool))


def check_condition(c: ConditionSpec) -> ReasonCode | None:
    """Static (data-independent) validity of a condition. None means well-formed and supported."""
    spec = ATTRIBUTES.get(c.attribute)
    if spec is None:
        return ReasonCode.UNKNOWN_ATTRIBUTE
    atype, op, vt, v = spec["type"], c.operator, c.value_type, c.value

    # operator <-> attribute type support (CONTAINS only for arrays; ordering only for numbers)
    if op is Operator.CONTAINS:
        if atype != "array":
            return ReasonCode.UNSUPPORTED_OPERATOR
    elif atype == "array":
        return ReasonCode.UNSUPPORTED_OPERATOR
    elif op in (Operator.LT, Operator.LTE, Operator.GT, Operator.GTE, Operator.BETWEEN) and atype != "number":
        return ReasonCode.UNSUPPORTED_OPERATOR

    # operand well-formedness for the operator
    if op in (Operator.EQ, Operator.NE, Operator.CONTAINS):
        if vt not in _SCALAR_TYPES or not _scalar_ok(v, vt):
            return ReasonCode.INVALID_OPERAND
    elif op in (Operator.LT, Operator.LTE, Operator.GT, Operator.GTE):
        if vt is not ValueType.NUMBER or not _is_num(v):
            return ReasonCode.INVALID_OPERAND
    elif op in (Operator.IN, Operator.NOT_IN):
        elem = {ValueType.NUMBER_LIST: _is_num, ValueType.STRING_LIST: lambda x: isinstance(x, str)}.get(vt)
        if elem is None or not isinstance(v, list) or not v or not all(elem(x) for x in v):
            return ReasonCode.INVALID_OPERAND
    elif op is Operator.BETWEEN:
        if vt is not ValueType.NUMBER_RANGE or not (isinstance(v, list) and len(v) == 2 and all(map(_is_num, v))
                                                    and v[0] <= v[1]):
            return ReasonCode.INVALID_OPERAND
    else:  # pragma: no cover - Operator enum is closed, but never pass silently
        return ReasonCode.UNSUPPORTED_OPERATOR

    # expected value's type must fit the attribute
    if vt not in _ATTR_FAMILY[atype]:
        return ReasonCode.RULE_TYPE_MISMATCH
    # enumerated attributes: an expected value outside the enum can never match -> reject the rule as malformed
    enum = spec.get("enum")
    if enum:
        items = v if isinstance(v, list) else [v]
        if any(isinstance(x, str) and _norm(x) not in enum for x in items):
            return ReasonCode.INVALID_OPERAND
    if (c.unit or None) != spec.get("unit"):
        return ReasonCode.UNIT_MISMATCH
    return None


def value_matches_schema(attribute: str, value: Any) -> bool:
    """Does a citizen's recorded value have the type the attribute schema requires?"""
    spec = ATTRIBUTES.get(attribute)
    if spec is None:
        return False
    t = spec["type"]
    if t == "number":
        return _is_num(value)
    if t == "string":
        return isinstance(value, str)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "array":
        return isinstance(value, list) and all(isinstance(x, str) for x in value)
    return False


def _compare(op: Operator, actual: Any, expected: Any) -> bool:
    a = _norm(actual)
    if op is Operator.EQ:
        return a == _norm(expected)
    if op is Operator.NE:
        return a != _norm(expected)
    if op is Operator.LT:
        return a < expected
    if op is Operator.LTE:
        return a <= expected
    if op is Operator.GT:
        return a > expected
    if op is Operator.GTE:
        return a >= expected
    if op is Operator.IN:
        return a in [_norm(x) for x in expected]
    if op is Operator.NOT_IN:
        return a not in [_norm(x) for x in expected]
    if op is Operator.BETWEEN:
        return expected[0] <= a <= expected[1]
    if op is Operator.CONTAINS:
        return _norm(expected) in [_norm(x) for x in actual]
    raise ValueError(f"unsupported operator {op}")  # pragma: no cover


def evaluate_condition(c: ConditionSpec, attributes: Mapping[str, Any], as_of: datetime) -> ConditionResult:
    def res(outcome: Outcome, code: ReasonCode, actual: Any = None) -> ConditionResult:
        return ConditionResult(c.id, c.attribute, c.operator.value, c.value, c.value_type.value, c.unit, actual,
                               outcome, code, c.status.value, c.source, c.description)

    bad = check_condition(c)
    if bad is not None:
        return res(Outcome.UNKNOWN, bad)
    if (c.valid_from and as_of < c.valid_from) or (c.valid_to and as_of >= c.valid_to):
        return res(Outcome.UNKNOWN, ReasonCode.CONDITION_NOT_VALID_AT_DATE)
    actual = attributes.get(c.attribute)
    if actual is None:
        return res(Outcome.UNKNOWN, ReasonCode.MISSING_VALUE)
    if not value_matches_schema(c.attribute, actual):
        return res(Outcome.UNKNOWN, ReasonCode.INVALID_VALUE, actual)
    ok = _compare(c.operator, actual, c.value)
    return res(Outcome.PASSED if ok else Outcome.FAILED,
               ReasonCode.CONDITION_PASSED if ok else ReasonCode.CONDITION_FAILED, actual)
