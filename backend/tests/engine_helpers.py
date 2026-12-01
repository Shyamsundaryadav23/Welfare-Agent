"""Builders for pure-engine tests."""
from datetime import datetime, timezone

from app.core.enums import GroupOperator, Operator, ReviewStatus, ValueType
from app.engine.rule_model import ConditionSpec, GroupSpec, RuleSpec, SourceRef

AS_OF = datetime(2025, 6, 1, tzinfo=timezone.utc)
NOW = datetime(2025, 6, 2, tzinfo=timezone.utc)
SRC = SourceRef("src-1", "https://example.org/rule", "approved", True)
_n = [0]


def cond(attribute, operator, value, value_type, unit=None, status=ReviewStatus.APPROVED, source=SRC, **kw):
    _n[0] += 1
    return ConditionSpec(id=kw.pop("id", f"c{_n[0]}"), attribute=attribute, operator=Operator(operator), value=value,
                         value_type=ValueType(value_type), unit=unit, status=status, source=source, **kw)


def grp(op, *children, id=None):
    _n[0] += 1
    return GroupSpec(id=id or f"g{_n[0]}", operator=GroupOperator(op), children=tuple(children))


def rule(root, version=1, status=ReviewStatus.APPROVED, code="S1", **kw):
    return RuleSpec(rule_id=kw.pop("rule_id", f"r{version}"), scheme_code=code, version=version, status=status, root=root, **kw)


INCOME = lambda v=300000, **kw: cond("annual_household_income", "lte", v, "number", "INR/year", **kw)  # noqa: E731
ADULT = lambda **kw: cond("age", "gte", 18, "number", "years", **kw)  # noqa: E731
