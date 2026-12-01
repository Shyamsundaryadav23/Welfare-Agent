"""Dependency engine:  citizen attribute -> rule condition -> scheme.

Schemes are selected ONLY through approved dependency records (never keyword matching or LLM guesses).
Because records may be incomplete, every result carries a coverage disclosure and an `exhaustive` flag that is true
only when every scheme in scope has an approved rule and complete approved dependency metadata.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import DataOrigin, DependencyType, ReviewStatus
from app.engine.rule_model import iter_conditions
from app.models import EligibilityRule, RuleCondition, Scheme, SchemeDependency
from app.services.rule_loader import load_rules

ATTRIBUTE_DEP_TYPES = (DependencyType.RULE_INPUT, DependencyType.EXCLUSION)


@dataclass(frozen=True)
class SchemeScope:
    """Optional research/application scope filters for dependency reasoning."""
    data_origins: frozenset[DataOrigin] | None = None
    selected_cohort_only: bool = False


def _scheme_query(scope: SchemeScope | None):
    q = select(Scheme.id, Scheme.scheme_code, Scheme.name)
    if scope and scope.data_origins:
        q = q.where(Scheme.data_origin.in_(scope.data_origins))
    if scope and scope.selected_cohort_only:
        q = q.where(Scheme.tags.contains(["research_cohort_50"]))
    return q.order_by(Scheme.scheme_code)


@dataclass(frozen=True)
class DependencyRecord:
    dependency_id: str
    scheme_code: str
    scheme_name: str
    dependency_type: str
    attribute: str | None
    status: str

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def get_dependencies(db: Session, attribute: str, *, include_unapproved: bool = False,
                     scope: SchemeScope | None = None) -> list[DependencyRecord]:
    q = (select(SchemeDependency, Scheme.scheme_code, Scheme.name).join(Scheme, Scheme.id == SchemeDependency.scheme_id)
         .where(SchemeDependency.attribute == attribute))
    if not include_unapproved:
        q = q.where(SchemeDependency.status == ReviewStatus.APPROVED)
    if scope and scope.data_origins:
        q = q.where(Scheme.data_origin.in_(scope.data_origins))
    if scope and scope.selected_cohort_only:
        q = q.where(Scheme.tags.contains(["research_cohort_50"]))
    rows = db.execute(q.order_by(Scheme.scheme_code, SchemeDependency.dependency_type)).all()
    return [DependencyRecord(str(d.id), code, name, d.dependency_type.value, d.attribute, d.status.value)
            for d, code, name in rows]


@dataclass
class CoverageReport:
    total_schemes: int
    covered: list[str]                       # approved rule + complete approved dependencies
    incomplete: dict[str, list[str]]         # approved rule, but these attributes lack an approved dependency record
    no_approved_rule: list[str]              # cannot be assessed at all
    unapproved_dependency_records: int
    exhaustive: bool
    disclosures: list[str] = field(default_factory=list)

    def summary(self, max_items: int = 25) -> dict:
        return {"total_schemes": self.total_schemes, "covered_count": len(self.covered),
                "incomplete_count": len(self.incomplete), "no_approved_rule_count": len(self.no_approved_rule),
                "unapproved_dependency_records": self.unapproved_dependency_records, "exhaustive": self.exhaustive,
                "incomplete": dict(list(self.incomplete.items())[:max_items]),
                "no_approved_rule_sample": self.no_approved_rule[:max_items], "disclosures": self.disclosures}


def coverage_report(db: Session, scope: SchemeScope | None = None) -> CoverageReport:
    schemes = db.execute(_scheme_query(scope)).all()
    ids = {s.id: s.scheme_code for s in schemes}
    rule_attrs: dict[uuid.UUID, set[str]] = defaultdict(set)
    for sid, attr in db.execute(
            select(EligibilityRule.scheme_id, RuleCondition.attribute).join(RuleCondition, RuleCondition.rule_id == EligibilityRule.id)
            .where(EligibilityRule.status == ReviewStatus.APPROVED)):
        if sid in ids:
            rule_attrs[sid].add(attr)
    # an approved rule with zero conditions still counts as "has approved rule" with no inputs
    for (sid,) in db.execute(select(EligibilityRule.scheme_id).where(EligibilityRule.status == ReviewStatus.APPROVED)):
        if sid in ids:
            rule_attrs.setdefault(sid, set())
    dep_attrs: dict[uuid.UUID, set[str]] = defaultdict(set)
    unapproved = 0
    for d in db.scalars(select(SchemeDependency).where(SchemeDependency.attribute.is_not(None))):
        if d.scheme_id not in ids:
            continue
        if d.status == ReviewStatus.APPROVED and d.dependency_type in ATTRIBUTE_DEP_TYPES:
            dep_attrs[d.scheme_id].add(d.attribute)
        elif d.status != ReviewStatus.APPROVED:
            unapproved += 1
    covered, incomplete, no_rule = [], {}, []
    for sid, code in ids.items():
        if sid not in rule_attrs:
            no_rule.append(code)
        else:
            missing = sorted(rule_attrs[sid] - dep_attrs.get(sid, set()))
            (incomplete.__setitem__(code, missing) if missing else covered.append(code))
    exhaustive = bool(ids) and not incomplete and not no_rule
    notes: list[str] = []
    if no_rule:
        notes.append(f"{len(no_rule)} of {len(ids)} schemes in scope have no approved rule and cannot be assessed; "
                     "the affected-scheme list is therefore NOT exhaustive.")
    if incomplete:
        notes.append(f"{len(incomplete)} schemes have approved rules whose attributes lack approved dependency records, "
                     "so they might be affected without being listed.")
    if unapproved:
        notes.append(f"{unapproved} dependency records are not approved and were ignored.")
    if exhaustive:
        notes.append("All schemes in scope have approved rules and complete approved dependency records.")
    return CoverageReport(len(ids), covered, incomplete, no_rule, unapproved, exhaustive, notes)


@dataclass
class AffectedScheme:
    scheme_id: uuid.UUID
    scheme_code: str
    scheme_name: str
    triggers: list[dict]   # [{attribute, dependency_id, dependency_type}]

    def to_dict(self) -> dict:
        return {"scheme_code": self.scheme_code, "scheme_name": self.scheme_name, "triggers": self.triggers}


@dataclass
class AffectedSchemes:
    schemes: list[AffectedScheme]
    attributes: list[str]
    coverage: CoverageReport

    @property
    def exhaustive(self) -> bool:
        return self.coverage.exhaustive

    def to_dict(self) -> dict:
        return {"attributes": self.attributes, "affected_schemes": [s.to_dict() for s in self.schemes],
                "exhaustive": self.exhaustive, "coverage": self.coverage.summary()}


def get_affected_schemes(db: Session, attributes: Iterable[str], scope: SchemeScope | None = None,
                         coverage: CoverageReport | None = None) -> AffectedSchemes:
    """Deduplicated union of schemes with an APPROVED dependency on any of the changed attributes."""
    attrs = sorted(set(attributes))
    by_scheme: dict[uuid.UUID, AffectedScheme] = {}
    if attrs:
        q = (select(SchemeDependency, Scheme.id, Scheme.scheme_code, Scheme.name)
             .join(Scheme, Scheme.id == SchemeDependency.scheme_id)
             .where(SchemeDependency.attribute.in_(attrs), SchemeDependency.status == ReviewStatus.APPROVED,
                    SchemeDependency.dependency_type.in_(ATTRIBUTE_DEP_TYPES)))
        if scope and scope.data_origins:
            q = q.where(Scheme.data_origin.in_(scope.data_origins))
        if scope and scope.selected_cohort_only:
            q = q.where(Scheme.tags.contains(["research_cohort_50"]))
        for dep, sid, code, name in db.execute(q.order_by(Scheme.scheme_code, SchemeDependency.attribute)):
            entry = by_scheme.setdefault(sid, AffectedScheme(sid, code, name, []))
            entry.triggers.append({"attribute": dep.attribute, "dependency_id": str(dep.id),
                                   "dependency_type": dep.dependency_type.value})
    return AffectedSchemes(sorted(by_scheme.values(), key=lambda s: s.scheme_code), attrs,
                           coverage or coverage_report(db, scope))


def get_unaffected_schemes(db: Session, attributes: Iterable[str], scope: SchemeScope | None = None) -> dict:
    """Partition the non-selected schemes by how much can honestly be claimed about them."""
    cov = coverage_report(db, scope)
    affected = {s.scheme_code for s in get_affected_schemes(db, attributes, scope, coverage=cov).schemes}
    return {
        "provably_unaffected": sorted(set(cov.covered) - affected),          # complete metadata, no dependency on the change
        "possibly_affected_incomplete_metadata": sorted(set(cov.incomplete) - affected),
        "unassessable_no_approved_rule": sorted(set(cov.no_approved_rule) - affected),
        "exhaustive": cov.exhaustive, "disclosures": cov.disclosures,
    }


def explain_scheme_selection(db: Session, attributes: Iterable[str], scope: SchemeScope | None = None) -> dict:
    """Auditable account of WHY each scheme was selected: dependency records and the rule conditions that use the attribute."""
    aff = get_affected_schemes(db, attributes, scope)
    ids = [s.scheme_id for s in aff.schemes]
    rules = load_rules(db, ids, {s.scheme_id: s.scheme_code for s in aff.schemes})
    items = []
    changed = set(aff.attributes)
    for s in aff.schemes:
        usage = []
        for r in rules.get(s.scheme_id, []):
            for c in iter_conditions(r.root):
                if c.attribute in changed:
                    usage.append({"rule_version": r.version, "rule_status": r.status.value, "condition_id": c.id,
                                  "attribute": c.attribute, "operator": c.operator.value, "expected": c.value})
        reason = "; ".join(f"{t['attribute']} ({t['dependency_type']} dependency {t['dependency_id']})" for t in s.triggers)
        items.append({**s.to_dict(), "rule_conditions_using_attributes": usage,
                      "explanation": f"{s.scheme_code} selected because approved dependency records link it to: {reason}."})
    return {"attributes": aff.attributes, "selected": items, "exhaustive": aff.exhaustive,
            "coverage": aff.coverage.summary(), "selection_method": "approved scheme_dependencies records only"}
