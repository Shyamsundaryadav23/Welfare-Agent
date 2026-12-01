"""Rule-level evaluation with Kleene three-valued logic.

ELIGIBLE      - the stored logical structure evaluates TRUE and the rule is authoritative (approved).
NOT_ELIGIBLE  - the structure evaluates FALSE (a mandatory condition is established as failed) and is authoritative.
UNKNOWN       - anything else: missing/invalid data, unsupported operators, unapproved/conflicting rules or conditions.

Truth tables (T=true, F=false, U=unknown):
  AND: any F -> F; else any U -> U; else T          OR: any T -> T; else any U -> U; else F
  NOT: T->F, F->T, U->U
Group operators are always read from the stored structure; nothing is assumed.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from app.core.enums import EligibilityResult, GroupOperator, ReviewStatus
from app.engine.conditions import ConditionResult, Outcome, evaluate_condition
from app.engine.rule_model import (
    ConditionSpec, GroupSpec, ReasonCode, RuleSpec, node_to_dict, rule_attributes,
)

ENGINE_VERSION = "2.0"
Tri = bool | None  # True / False / None (unknown)


def tri_and(values: Sequence[Tri]) -> Tri:
    if any(v is False for v in values):
        return False
    return None if any(v is None for v in values) else True


def tri_or(values: Sequence[Tri]) -> Tri:
    if any(v is True for v in values):
        return True
    return None if any(v is None for v in values) else False


def tri_not(v: Tri) -> Tri:
    return None if v is None else (not v)


def _tri_name(v: Tri) -> str:
    return {True: "TRUE", False: "FALSE", None: "UNKNOWN"}[v]


@dataclass(frozen=True)
class GroupResult:
    group_id: str
    operator: str
    outcome: str  # TRUE / FALSE / UNKNOWN
    note: ReasonCode | None = None

    def to_dict(self) -> dict:
        return {"group_id": self.group_id, "operator": self.operator, "outcome": self.outcome,
                "note": self.note.value if self.note else None}


@dataclass
class EvaluationResult:
    scheme_code: str
    status: EligibilityResult
    provisional_status: EligibilityResult
    rule_id: str | None
    rule_version: int | None
    rule_status: str | None
    authoritative: bool
    conditions: list[ConditionResult]
    groups: list[GroupResult]
    reason_codes: list[dict]
    sources: list[dict]
    as_of: datetime
    evaluated_at: datetime
    state_version: int | None = None
    input_hash: str | None = None
    passed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "scheme_code": self.scheme_code, "status": self.status.value,
            "provisional_status": self.provisional_status.value, "rule_id": self.rule_id,
            "rule_version": self.rule_version, "rule_status": self.rule_status, "authoritative": self.authoritative,
            "conditions": [c.to_dict() for c in self.conditions], "groups": [g.to_dict() for g in self.groups],
            "passed_conditions": self.passed, "failed_conditions": self.failed, "unknown_conditions": self.unknown,
            "reason_codes": self.reason_codes, "sources": self.sources, "as_of": self.as_of.isoformat(),
            "evaluated_at": self.evaluated_at.isoformat(), "state_version": self.state_version,
            "input_hash": self.input_hash, "engine_version": ENGINE_VERSION,
        }


def _eval_node(node: GroupSpec | ConditionSpec, attrs: Mapping[str, Any], as_of: datetime,
               conds: list[ConditionResult], groups: list[GroupResult],
               group_context: tuple[str, ...] = ()) -> Tri:
    if isinstance(node, ConditionSpec):
        r = evaluate_condition(node, attrs, as_of)
        conds.append(replace(r, group_context=group_context))
        return {Outcome.PASSED: True, Outcome.FAILED: False, Outcome.UNKNOWN: None}[r.outcome]

    label = f"{node.operator.value} ({node.label})" if node.label else node.operator.value
    child_context = (*group_context, label)
    if node.operator is GroupOperator.NOT:
        if len(node.children) != 1:
            groups.append(GroupResult(node.id, "NOT", "UNKNOWN", ReasonCode.INVALID_NOT_ARITY))
            for ch in node.children:  # still evaluate children so their results are visible for auditing
                _eval_node(ch, attrs, as_of, conds, groups, child_context)
            return None
        v = tri_not(_eval_node(node.children[0], attrs, as_of, conds, groups, child_context))
        groups.append(GroupResult(node.id, "NOT", _tri_name(v)))
        return v

    if not node.children:
        groups.append(GroupResult(node.id, node.operator.value, "UNKNOWN", ReasonCode.EMPTY_GROUP))
        return None
    vals = [_eval_node(ch, attrs, as_of, conds, groups, child_context) for ch in node.children]
    v = tri_and(vals) if node.operator is GroupOperator.AND else tri_or(vals)
    groups.append(GroupResult(node.id, node.operator.value, _tri_name(v)))
    return v


def _canonical_hash(rule: RuleSpec, attrs: Mapping[str, Any], as_of: datetime) -> str:
    used = {a: attrs.get(a) for a in sorted(rule_attributes(rule))}
    payload = {"engine": ENGINE_VERSION, "rule_id": rule.rule_id, "version": rule.version,
               "status": rule.status.value, "structure": node_to_dict(rule.root), "inputs": used,
               "as_of": as_of.isoformat()}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _all_conditions(node):
    from app.engine.rule_model import iter_conditions
    return list(iter_conditions(node))


def evaluate_rule(rule: RuleSpec, attributes: Mapping[str, Any], *, as_of: datetime,
                  now: datetime | None = None, state_version: int | None = None,
                  extra_blockers: Sequence[ReasonCode] = ()) -> EvaluationResult:
    """Evaluate ONE rule version against ONE state's attributes. Pure and deterministic
    (only `evaluated_at` depends on the clock; pass `now` to fix it)."""
    now = now or datetime.now(timezone.utc)
    conds: list[ConditionResult] = []
    groups: list[GroupResult] = []
    root = _eval_node(rule.root, attributes, as_of, conds, groups)
    provisional = {True: EligibilityResult.ELIGIBLE, False: EligibilityResult.NOT_ELIGIBLE,
                   None: EligibilityResult.UNKNOWN}[root]

    # ---- authority gating: what the rule's approval state allows us to conclude
    blockers: list[dict] = [{"code": c.value} for c in extra_blockers]
    if rule.status is ReviewStatus.CONFLICTING:
        blockers.append({"code": ReasonCode.RULE_CONFLICT.value})
    elif rule.status is not ReviewStatus.APPROVED:
        blockers.append({"code": ReasonCode.RULE_UNAPPROVED.value, "rule_status": rule.status.value})
    for c in _all_conditions(rule.root):
        if c.status is ReviewStatus.CONFLICTING:
            blockers.append({"code": ReasonCode.CONDITION_CONFLICT.value, "condition_id": c.id, "attribute": c.attribute})
        elif c.status is not ReviewStatus.APPROVED:
            blockers.append({"code": ReasonCode.CONDITION_UNAPPROVED.value, "condition_id": c.id,
                             "attribute": c.attribute, "condition_status": c.status.value})
        # A rule must not remain authoritative if its evidence is missing or has
        # subsequently been downgraded. A verified/approved source with a stored
        # supporting passage is required for every operative condition.
        if c.source is None:
            blockers.append({"code": ReasonCode.SOURCE_MISSING.value, "condition_id": c.id,
                             "attribute": c.attribute})
        elif (c.source.verification_status not in {ReviewStatus.VERIFIED.value, ReviewStatus.APPROVED.value}
              or not c.source.url or not c.source.url.strip() or not c.source.has_passage):
            blockers.append({"code": ReasonCode.SOURCE_UNVERIFIED.value, "condition_id": c.id,
                             "attribute": c.attribute, "source_status": c.source.verification_status,
                             "has_supporting_passage": c.source.has_passage, "has_url": bool(c.source.url)})
    authoritative = not blockers
    final = provisional if authoritative else EligibilityResult.UNKNOWN

    passed = [c.condition_id for c in conds if c.outcome is Outcome.PASSED]
    failed = [c.condition_id for c in conds if c.outcome is Outcome.FAILED]
    unknown = [c.condition_id for c in conds if c.outcome is Outcome.UNKNOWN]

    codes: list[dict] = list(blockers)
    if final is EligibilityResult.ELIGIBLE:
        codes.append({"code": ReasonCode.ALL_REQUIRED_CONDITIONS_SATISFIED.value})
    elif final is EligibilityResult.NOT_ELIGIBLE:
        codes.append({"code": ReasonCode.RULE_LOGIC_UNSATISFIED.value, "failed_conditions": failed})
    else:
        if provisional is EligibilityResult.UNKNOWN:
            codes.append({"code": ReasonCode.EVIDENCE_INSUFFICIENT.value})
        for c in conds:
            if c.outcome is Outcome.UNKNOWN:
                codes.append({"code": c.reason_code.value, "condition_id": c.condition_id, "attribute": c.attribute})
        for g in groups:
            if g.note:
                codes.append({"code": g.note.value, "group_id": g.group_id})

    seen, sources = set(), []
    for c in conds:
        if c.source and (c.source.source_id, c.source.url) not in seen:
            seen.add((c.source.source_id, c.source.url))
            sources.append(c.source.to_dict())

    return EvaluationResult(
        scheme_code=rule.scheme_code, status=final, provisional_status=provisional, rule_id=rule.rule_id,
        rule_version=rule.version, rule_status=rule.status.value, authoritative=authoritative, conditions=conds,
        groups=groups, reason_codes=codes, sources=sources, as_of=as_of, evaluated_at=now,
        state_version=state_version, input_hash=_canonical_hash(rule, attributes, as_of),
        passed=passed, failed=failed, unknown=unknown)


def select_rule(rules: Sequence[RuleSpec], as_of: datetime) -> tuple[RuleSpec | None, list[ReasonCode]]:
    """Choose the rule version applicable at `as_of`.

    * Only versions whose effective window contains `as_of` are candidates.
    * Any applicable CONFLICTING version makes the scheme unresolvable (RULE_CONFLICT).
    * Otherwise the highest APPROVED version wins; unapproved versions are never preferred over an approved one.
    * With no approved version, the highest applicable unapproved version is returned for provisional evaluation only.
    """
    cands = [r for r in rules
             if (r.effective_from is None or as_of >= r.effective_from)
             and (r.effective_to is None or as_of < r.effective_to)]
    if not cands:
        return None, [ReasonCode.NO_RULE]
    conflicting = [r for r in cands if r.status is ReviewStatus.CONFLICTING]
    if conflicting:
        return max(conflicting, key=lambda r: r.version), [ReasonCode.RULE_CONFLICT]
    approved = [r for r in cands if r.status is ReviewStatus.APPROVED]
    if approved:
        return max(approved, key=lambda r: r.version), []
    return max(cands, key=lambda r: r.version), []


def evaluate_scheme(scheme_code: str, rules: Sequence[RuleSpec], attributes: Mapping[str, Any], *,
                    as_of: datetime, now: datetime | None = None,
                    state_version: int | None = None) -> EvaluationResult:
    """Select the applicable rule version, then evaluate. A scheme with no usable rule is UNKNOWN, never ELIGIBLE."""
    now = now or datetime.now(timezone.utc)
    rule, notes = select_rule(rules, as_of)
    if rule is None:
        return EvaluationResult(
            scheme_code=scheme_code, status=EligibilityResult.UNKNOWN, provisional_status=EligibilityResult.UNKNOWN,
            rule_id=None, rule_version=None, rule_status=None, authoritative=False, conditions=[], groups=[],
            reason_codes=[{"code": ReasonCode.NO_RULE.value}], sources=[], as_of=as_of, evaluated_at=now,
            state_version=state_version, input_hash=hashlib.sha256(
                json.dumps({"engine": ENGINE_VERSION, "scheme": scheme_code, "as_of": as_of.isoformat(),
                            "rule": None}, sort_keys=True).encode()).hexdigest())
    return evaluate_rule(rule, attributes, as_of=as_of, now=now, state_version=state_version, extra_blockers=notes)
