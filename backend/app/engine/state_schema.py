"""Pure validation of citizen-state attributes and proposed events, plus state comparison."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Mapping

from app.core.attributes import (
    ALLOWED_TRANSITIONS, ATTRIBUTES, EVENT_TYPES, NON_DECREASING, ORDERED_NON_DECREASING,
)

CLOCK_SKEW = timedelta(minutes=5)
_MISSING = object()


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    attribute: str | None = None

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "attribute": self.attribute}


@dataclass(frozen=True)
class EventData:
    event_type: str
    effective_at: datetime
    changes: Mapping[str, Mapping[str, Any]]   # {attribute: {"new": v, "old": v (optional)}}
    note: str | None = None


def validate_value(attribute: str, value: Any) -> list[Issue]:
    """Type / range / enum check of ONE attribute value (None is handled by callers)."""
    spec = ATTRIBUTES.get(attribute)
    if spec is None:
        return [Issue("UNSUPPORTED_ATTRIBUTE", f"'{attribute}' is not a supported attribute", attribute)]
    t = spec["type"]
    bad = lambda msg: [Issue("INVALID_TYPE", f"{attribute}: {msg}", attribute)]  # noqa: E731
    if t == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return bad("expected a number")
        if value != value or value in (float("inf"), float("-inf")):
            return bad("must be a finite number")
        if spec.get("integer") and value != int(value):
            return bad("expected a whole number")
        if "min" in spec and value < spec["min"] or "max" in spec and value > spec["max"]:
            return [Issue("OUT_OF_RANGE", f"{attribute}: {value} is outside {spec.get('min', '-∞')}..{spec.get('max', '∞')}",
                          attribute)]
    elif t == "string":
        if not isinstance(value, str) or not value.strip():
            return bad("expected a non-empty string")
        if "enum" in spec and value not in spec["enum"]:
            return [Issue("INVALID_ENUM", f"{attribute}: '{value}' is not one of {spec['enum']}", attribute)]
        if spec.get("format") == "date":
            try:
                parsed = date.fromisoformat(value)
                if parsed.isoformat() != value:
                    return bad("date must use ISO YYYY-MM-DD format")
            except ValueError:
                return bad("date must use ISO YYYY-MM-DD format")
    elif t == "boolean":
        if not isinstance(value, bool):
            return bad("expected true/false")
    elif t == "array":
        if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
            return bad("expected a list of non-empty strings")
        if len(set(value)) != len(value):
            return bad("list entries must be unique")
    return []


def validate_attributes(attributes: Mapping[str, Any], *, as_of: datetime | None = None) -> list[Issue]:
    """Validate a full state snapshot. Unknown attributes and wrong types are rejected; None is not allowed.

    When `as_of` is supplied, date-valued facts cannot occur in the future relative to that snapshot.
    """
    issues: list[Issue] = []
    for name, value in attributes.items():
        if value is None:
            issues.append(Issue("INVALID_TYPE", f"{name}: null is not allowed in a state snapshot", name))
            continue
        issues += validate_value(name, value)
        if as_of is not None and name in {"date_of_birth", "residency_since"} and isinstance(value, str):
            try:
                parsed = date.fromisoformat(value)
                if parsed > as_of.date():
                    issues.append(Issue("DATE_IN_FUTURE", f"{name} cannot be after the snapshot date", name))
            except ValueError:
                pass  # validate_value already reports the invalid ISO date
    return issues


def derive_temporal_attributes(attributes: Mapping[str, Any], as_of: datetime) -> dict[str, Any]:
    """Return a new snapshot with supported duration attributes derived from raw dates.

    Existing manually supplied `age` is retained only when date_of_birth is absent.
    Values are computed in completed calendar years at the snapshot's effective date.
    """
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in attributes.items()}
    as_date = as_of.date()
    dob = out.get("date_of_birth")
    if isinstance(dob, str):
        born = date.fromisoformat(dob)
        years = as_date.year - born.year - ((as_date.month, as_date.day) < (born.month, born.day))
        out["age"] = years
    residency_since = out.get("residency_since")
    if isinstance(residency_since, str):
        moved = date.fromisoformat(residency_since)
        years = as_date.year - moved.year - ((as_date.month, as_date.day) < (moved.month, moved.day))
        out["residency_years"] = years
    return out


def _transition_issue(attribute: str, old: Any, new: Any) -> Issue | None:
    if old is _MISSING or old is None:
        return None
    if attribute in NON_DECREASING and new < old:
        return Issue("INVALID_TRANSITION", f"{attribute} cannot decrease ({old} -> {new})", attribute)
    order = ORDERED_NON_DECREASING.get(attribute)
    if order and order.index(new) < order.index(old):
        return Issue("INVALID_TRANSITION", f"{attribute} cannot move backwards ({old} -> {new})", attribute)
    allowed = ALLOWED_TRANSITIONS.get(attribute)
    if allowed is not None and old != new and new not in allowed.get(old, set()):
        return Issue("INVALID_TRANSITION", f"{attribute}: transition {old} -> {new} is not allowed", attribute)
    return None


def validate_event(event: EventData, current_attributes: Mapping[str, Any], current_valid_from: datetime,
                   *, now: datetime) -> list[Issue]:
    """All checks needed before an event may be proposed or confirmed. Returns [] when valid."""
    issues: list[Issue] = []
    if event.event_type not in EVENT_TYPES:
        issues.append(Issue("UNSUPPORTED_EVENT_TYPE", f"unknown event_type '{event.event_type}'"))
        allowed_attrs = None
    else:
        allowed_attrs = EVENT_TYPES[event.event_type]
    if event.effective_at.tzinfo is None:
        issues.append(Issue("INVALID_DATE", "effective_at must include a timezone"))
        return issues
    if event.effective_at > now + CLOCK_SKEW:
        issues.append(Issue("EFFECTIVE_DATE_IN_FUTURE", "effective_at cannot be in the future"))
    if event.effective_at < current_valid_from:
        issues.append(Issue("EVENT_BEFORE_CURRENT_STATE",
                            "effective_at precedes the current state; history is immutable and cannot be rewritten"))
    if event.event_type == "clock_tick":
        if event.changes:
            issues.append(Issue("CLOCK_TICK_MUST_NOT_CHANGE_ATTRIBUTES",
                                "clock_tick advances the as-of date; derived attributes are recomputed automatically"))
        if event.effective_at <= current_valid_from:
            issues.append(Issue("CLOCK_TICK_MUST_ADVANCE_TIME",
                                "clock_tick must be later than the current state timestamp"))
        return issues
    if not event.changes:
        issues.append(Issue("EMPTY_EVENT", "an event must change at least one attribute"))
        return issues

    effective_change = False
    for attr, change in event.changes.items():
        if attr not in ATTRIBUTES:
            issues.append(Issue("UNSUPPORTED_ATTRIBUTE", f"'{attr}' is not a supported attribute", attr))
            continue
        if attr == "age" and "date_of_birth" in current_attributes:
            issues.append(Issue("DERIVED_ATTRIBUTE_READ_ONLY", "age is derived from the recorded date of birth", attr))
            continue
        if attr == "residency_years" and "residency_since" in current_attributes:
            issues.append(Issue("DERIVED_ATTRIBUTE_READ_ONLY", "residency_years is derived from residency_since", attr))
            continue
        if not isinstance(change, Mapping) or "new" not in change or set(change) - {"new", "old"}:
            issues.append(Issue("INVALID_CHANGE", f"{attr}: change must be {{'new': value, 'old': value?}}", attr))
            continue
        if allowed_attrs is not None and attr not in allowed_attrs:
            issues.append(Issue("ATTRIBUTE_NOT_ALLOWED_FOR_EVENT",
                                f"event_type '{event.event_type}' may not change '{attr}'", attr))
            continue
        new = change["new"]
        current = current_attributes.get(attr, _MISSING)
        if "old" in change and change["old"] != (None if current is _MISSING else current):
            issues.append(Issue("CONTRADICTORY_OLD_VALUE",
                                f"{attr}: event states old value {change['old']!r} but the recorded value is "
                                f"{None if current is _MISSING else current!r}", attr))
            continue
        if new is None:  # clearing a value
            if attr in {"date_of_birth", "residency_since"}:
                issues.append(Issue("REQUIRED_DATE_CANNOT_BE_CLEARED", f"{attr} cannot be cleared; replace it with the corrected date", attr))
            elif current is _MISSING:
                issues.append(Issue("NO_EFFECTIVE_CHANGE", f"{attr}: already unset", attr))
            else:
                effective_change = True
            continue
        problems = validate_value(attr, new)
        if problems:
            issues += problems
            continue
        if attr in {"date_of_birth", "residency_since"} and date.fromisoformat(new) > event.effective_at.date():
            issues.append(Issue("DATE_IN_FUTURE", f"{attr} cannot be after the event effective date", attr))
            continue
        t = _transition_issue(attr, current, new)
        if t:
            issues.append(t)
            continue
        if current is _MISSING or current != new:
            effective_change = True
        else:
            issues.append(Issue("NO_EFFECTIVE_CHANGE", f"{attr}: already {new!r}", attr))
    if not effective_change and not issues:
        issues.append(Issue("NO_EFFECTIVE_CHANGE", "event does not change any recorded value"))
    return issues


def apply_changes(current_attributes: Mapping[str, Any], changes: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """New full snapshot = previous snapshot + changes (None clears). Never mutates the input."""
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in current_attributes.items()}
    for attr, change in changes.items():
        if change["new"] is None:
            out.pop(attr, None)
        else:
            out[attr] = change["new"]
    return out


@dataclass(frozen=True)
class StateDiff:
    from_version: int | None
    to_version: int | None
    changes: dict[str, dict[str, Any]]  # {attr: {"old": v, "new": v, "kind": added|removed|changed}}

    @property
    def changed_attributes(self) -> list[str]:
        return sorted(self.changes)

    def to_dict(self) -> dict:
        return {"from_version": self.from_version, "to_version": self.to_version, "changes": self.changes}


def compare_states(previous_state: Any, current_state: Any) -> StateDiff:
    """Diff two states (any objects exposing `.attributes` and `.version`)."""
    prev = previous_state.attributes if previous_state is not None else {}
    curr = current_state.attributes
    changes: dict[str, dict[str, Any]] = {}
    for attr in sorted(set(prev) | set(curr)):
        old, new = prev.get(attr), curr.get(attr)
        if attr not in prev:
            changes[attr] = {"old": None, "new": new, "kind": "added"}
        elif attr not in curr:
            changes[attr] = {"old": old, "new": None, "kind": "removed"}
        elif old != new:
            changes[attr] = {"old": old, "new": new, "kind": "changed"}
    return StateDiff(getattr(previous_state, "version", None), getattr(current_state, "version", None), changes)
