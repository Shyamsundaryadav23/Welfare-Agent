"""Turn an interpreted/structured draft into a validated event proposal using the citizen's STORED state.

Previous values always come from the system of record, never from the model. Conflicts, gaps and ambiguity become
clarification questions; a proposal is only produced when everything validates.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.agents.interpretation import DraftChange
from app.core.attributes import ATTRIBUTES, EVENT_TYPES
from app.engine.explanation import format_value
from app.engine.state_schema import EventData, Issue, validate_event

SUPPORTED_HINT = ", ".join(ATTRIBUTES)


@dataclass
class Clarification:
    code: str
    question: str
    attribute: str | None = None

    def to_dict(self) -> dict:
        return {"code": self.code, "question": self.question, "attribute": self.attribute}


@dataclass
class ProposalBuild:
    status: str                                   # ok | needs_clarification | invalid
    event: EventData | None = None
    clarifications: list[Clarification] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    summary: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def choose_event_type(attributes: set[str], hint: str | None = None) -> str:
    """Deterministic: honour a valid hint, else the first specific event type that allows all attributes, else 'other'."""
    def allows(t: str) -> bool:
        allowed = EVENT_TYPES[t]
        return allowed is None or attributes <= allowed
    if hint in EVENT_TYPES and allows(hint):
        return hint  # type: ignore[return-value]
    return next((t for t, allowed in EVENT_TYPES.items() if t != "other" and allowed is not None and attributes <= allowed), "other")


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().casefold() == b.strip().casefold()
    return a == b


def build_proposal(changes: list[DraftChange], effective_at: datetime | None, current: Any | None, *, now: datetime,
                   unsupported: list[str] | None = None, ignore_unsupported: bool = False,
                   rejected: list[dict] | None = None, ambiguities: list[str] | None = None,
                   date_problem: Clarification | None = None, event_type_hint: str | None = None,
                   note: str | None = None, structured: bool = False) -> ProposalBuild:
    if current is None:
        return ProposalBuild("invalid", issues=[Issue("NO_INITIAL_STATE", "citizen has no recorded state; create an initial state first")])
    qs: list[Clarification] = []
    warnings: list[str] = []
    for u in unsupported or []:
        if not ignore_unsupported:
            qs.append(Clarification("UNSUPPORTED_ATTRIBUTE_MENTION",
                                    f"I can't record changes to '{u}'. Supported details: {SUPPORTED_HINT}. "
                                    "Rephrase using supported details, or choose to continue without it.", u))
        else:
            warnings.append(f"ignored unsupported mention '{u}' as requested")
    for r in rejected or []:
        label = ATTRIBUTES.get(r["attribute"], {}).get("label", r["attribute"])
        qs.append(Clarification("UNGROUNDED_OR_INVALID_VALUE",
                                f"I could not reliably read the new value for {label} from your message ({r['code']}). "
                                "Please state it explicitly.", r["attribute"]))
    for a in ambiguities or []:
        qs.append(Clarification("AMBIGUOUS_MESSAGE", f"Your message may be ambiguous: {a}"))
    if date_problem:
        qs.append(date_problem)
    elif effective_at is None:
        # The date field is intentionally optional in the citizen UI. If the citizen does
        # not know or does not provide an earlier effective date, record the change from
        # the time it is reported. Never silently invent a historical date.
        effective_at = now
        warnings.append("No effective date was supplied; the change will take effect at the time it is reported.")

    summary: list[dict] = []
    event_changes: dict[str, dict[str, Any]] = {}
    for c in changes:
        spec = ATTRIBUTES[c.attribute]
        unit = spec.get("unit")
        recorded = current.attributes.get(c.attribute)
        if c.old_stated is not None:
            if recorded is None:
                warnings.append(f"You mentioned a previous {spec['label']} of {format_value(c.old_stated, unit)}, but none is on record; it is not used.")
            elif not _same(recorded, c.old_stated):
                qs.append(Clarification(
                    "CONFLICTING_OLD_VALUE",
                    f"You said your {spec['label']} was {format_value(c.old_stated, unit)}, but the recorded value is "
                    f"{format_value(recorded, unit)}. Which is correct? (Recorded history is never changed silently.)", c.attribute))
        change: dict[str, Any] = {"new": c.new}
        if recorded is not None:
            change["old"] = recorded                     # authoritative previous value comes from the stored state
        event_changes[c.attribute] = change
        summary.append({"attribute": c.attribute, "label": spec["label"], "unit": unit, "old": recorded, "new": c.new,
                        "old_display": format_value(recorded, unit), "new_display": format_value(c.new, unit),
                        "old_source": "recorded state" if recorded is not None else "none recorded", "evidence": c.evidence or None})
    if not changes:  # nothing to date yet: keep the explanatory questions (or the generic one) and drop the premature date question
        explanatory = [q for q in qs if q.code != "MISSING_EFFECTIVE_DATE"]
        qs = explanatory or [Clarification("NO_CHANGES_FOUND", "I could not find a specific change to record. Please describe what "
                                           f"changed. Supported details: {SUPPORTED_HINT}.")]
    if qs:
        return ProposalBuild("needs_clarification", clarifications=qs, summary=summary, warnings=warnings)

    # A STRUCTURED submission that names an event type is honoured verbatim (and validated); otherwise the type is derived.
    etype = event_type_hint if (structured and event_type_hint) else choose_event_type(set(event_changes), event_type_hint)
    event = EventData(etype, effective_at, event_changes, note)  # type: ignore[arg-type]
    issues = validate_event(event, current.attributes, current.valid_from, now=now)
    if issues:
        return ProposalBuild("invalid", event=event, issues=issues, summary=summary, warnings=warnings)
    return ProposalBuild("ok", event=event, summary=summary, warnings=warnings)
