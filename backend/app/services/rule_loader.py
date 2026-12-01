"""Load stored rules from the database into engine RuleSpec objects."""
import uuid
from collections import defaultdict
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.rule_model import ConditionSpec, GroupSpec, RuleSpec, SourceRef
from app.models import EligibilityRule, SchemeSource


def _build(rule: EligibilityRule, sources: dict[uuid.UUID, SchemeSource]) -> RuleSpec | None:
    by_parent: dict[uuid.UUID | None, list] = defaultdict(list)
    for g in rule.groups:
        by_parent[g.parent_group_id].append(("g", g.ordinal, g))
    for c in rule.conditions:
        by_parent[c.group_id].append(("c", c.ordinal, c))
    roots = by_parent.get(None, [])
    if len(roots) != 1:
        return None  # structurally invalid: handled by the caller as "no usable rule"

    def build_group(g, trail: frozenset) -> GroupSpec:
        if g.id in trail:
            raise ValueError("cycle in rule groups")
        kids = []
        for kind, _, node in sorted(by_parent.get(g.id, []), key=lambda t: (t[1], t[0])):
            if kind == "g":
                kids.append(build_group(node, trail | {g.id}))
            else:
                src = sources.get(node.source_id) if node.source_id else None
                kids.append(ConditionSpec(
                    id=str(node.id), attribute=node.attribute, operator=node.operator, value=node.value,
                    value_type=node.value_type, unit=node.unit, status=node.status, valid_from=node.valid_from,
                    valid_to=node.valid_to, description=node.description,
                    source=SourceRef(str(src.id), src.url, src.verification_status.value,
                                     bool(src.supporting_passage and src.supporting_passage.strip())) if src else None))
        return GroupSpec(id=str(g.id), operator=g.operator, children=tuple(kids), label=g.label)

    try:
        root = build_group(roots[0][2], frozenset())
    except ValueError:
        return None
    return RuleSpec(rule_id=str(rule.id), scheme_code="", version=rule.version, status=rule.status, root=root,
                    effective_from=rule.effective_from, effective_to=rule.effective_to)


def load_rules(db: Session, scheme_ids: Iterable[uuid.UUID], codes: dict[uuid.UUID, str]) -> dict[uuid.UUID, list[RuleSpec]]:
    """All rule versions (any status) per scheme id. The engine decides which version applies."""
    from sqlalchemy.orm import selectinload

    ids = list(scheme_ids)
    out: dict[uuid.UUID, list[RuleSpec]] = {i: [] for i in ids}
    if not ids:
        return out
    rules = db.scalars(select(EligibilityRule).where(EligibilityRule.scheme_id.in_(ids))
                       .options(selectinload(EligibilityRule.groups), selectinload(EligibilityRule.conditions))).all()
    src_ids = {c.source_id for r in rules for c in r.conditions if c.source_id}
    sources = {s.id: s for s in db.scalars(select(SchemeSource).where(SchemeSource.id.in_(src_ids)))} if src_ids else {}
    for r in rules:
        spec = _build(r, sources)
        if spec is not None:
            from dataclasses import replace
            out[r.scheme_id].append(replace(spec, scheme_code=codes[r.scheme_id]))
    return out
