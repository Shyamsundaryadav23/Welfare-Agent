import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Text, cast, func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user, require_roles
from app.core.config import get_settings
from app.core.enums import DataOrigin, DependencyType, GovernmentLevel, ReviewStatus, Role
from app.database.session import get_db
from app.engine.rule_model import node_to_dict
from app.models import EligibilityRule, RuleCondition, Scheme, SchemeDependency, SchemeSource, User
from app.services.rule_loader import load_rules
from app.schemas.common import Page
from app.schemas.scheme import (
    ReviewStatusUpdate, RuleOut, SchemeDetail, SchemeStats, SchemeSummary, SourceOut, SourceVerificationUpdate,
)

router = APIRouter(prefix="/api/schemes", tags=["schemes"], dependencies=[Depends(get_current_user)])

_VERIFIED = (ReviewStatus.VERIFIED, ReviewStatus.APPROVED)


def _like_escape(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _visible_origins(origin: DataOrigin | None):
    """Synthetic fixtures are hidden from the research catalogue unless asked for / demo mode."""
    if origin is not None:
        return Scheme.data_origin == origin
    if get_settings().demo_mode:
        return None
    return Scheme.data_origin != DataOrigin.SYNTHETIC_FIXTURE


@router.get("", response_model=Page[SchemeSummary])
def list_schemes(
    q: str | None = Query(None, max_length=200),
    level: GovernmentLevel | None = None,
    category: str | None = Query(None, max_length=120),
    review_status: ReviewStatus | None = None,
    data_origin: DataOrigin | None = None,
    selected_cohort_50: bool = Query(False, description="Limit to the selected 50-scheme research cohort (researcher/admin only)"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[SchemeSummary]:
    if selected_cohort_50 and user.role not in {Role.ADMIN, Role.RESEARCHER}:
        raise HTTPException(403, "The selected research cohort is available only to researchers and administrators")
    conds = []
    origin_cond = _visible_origins(data_origin)
    if origin_cond is not None:
        conds.append(origin_cond)
    if q and q.strip():
        pat = f"%{_like_escape(q.strip())}%"
        conds.append(
            Scheme.name.ilike(pat, escape="\\")
            | Scheme.scheme_code.ilike(pat, escape="\\")
            | cast(Scheme.tags, Text).ilike(pat, escape="\\")
        )
    if level:
        conds.append(Scheme.government_level == level)
    if category:
        conds.append(Scheme.categories.contains([category]))
    if review_status:
        conds.append(Scheme.review_status == review_status)
    if selected_cohort_50:
        conds.append(Scheme.tags.contains(["research_cohort_50"]))

    total = db.scalar(select(func.count()).select_from(Scheme).where(*conds)) or 0
    rows = db.scalars(
        select(Scheme).where(*conds).order_by(Scheme.name, Scheme.id)
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return Page(items=[SchemeSummary.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/stats", response_model=SchemeStats)
def scheme_stats(data_origin: DataOrigin | None = None, db: Session = Depends(get_db)) -> SchemeStats:
    where = []
    oc = _visible_origins(data_origin)
    if oc is not None:
        where.append(oc)

    def grouped(col) -> dict[str, int]:
        rows = db.execute(select(col, func.count()).where(*where).group_by(col)).all()
        return {(k.value if hasattr(k, "value") else str(k)): n for k, n in rows}

    by_status = grouped(Scheme.review_status)
    rule_count = db.scalar(
        select(func.count(func.distinct(EligibilityRule.scheme_id))).join(Scheme).where(*where)) or 0
    return SchemeStats(
        total=sum(by_status.values()),
        by_review_status=by_status,
        by_level=grouped(Scheme.government_level),
        by_data_origin=grouped(Scheme.data_origin),
        by_category=dict(sorted(grouped(Scheme.category).items(), key=lambda kv: -kv[1])),
        structured_rule_count=rule_count,
    )


def _get_scheme(db: Session, code: str) -> Scheme:
    scheme = db.scalar(
        select(Scheme).where(Scheme.scheme_code == code)
        .options(selectinload(Scheme.sources), selectinload(Scheme.rules).selectinload(EligibilityRule.conditions))
    )
    if scheme is None:
        raise HTTPException(404, "Scheme not found")
    return scheme


def _rule_outs(db: Session, scheme: Scheme) -> list[RuleOut]:
    specs = load_rules(db, [scheme.id], {scheme.id: scheme.scheme_code})[scheme.id]
    return [RuleOut(rule_id=r.rule_id, version=r.version, status=r.status, effective_from=r.effective_from,
                    effective_to=r.effective_to, root=node_to_dict(r.root)) for r in sorted(specs, key=lambda r: r.version)]


@router.get("/{scheme_code}", response_model=SchemeDetail)
def get_scheme(scheme_code: str, db: Session = Depends(get_db)) -> SchemeDetail:
    scheme = _get_scheme(db, scheme_code)
    base = SchemeSummary.model_validate(scheme).model_dump()
    return SchemeDetail(**base, details=scheme.details, benefits=scheme.benefits, eligibility_text=scheme.eligibility_text,
                        application_process=scheme.application_process, documents_text=scheme.documents_text,
                        review_note=scheme.review_note, reviewed_at=scheme.reviewed_at,
                        sources=[SourceOut.model_validate(x) for x in scheme.sources], rules=_rule_outs(db, scheme))


@router.get("/{scheme_code}/rules", response_model=list[RuleOut])
def get_scheme_rules(scheme_code: str, db: Session = Depends(get_db)) -> list[RuleOut]:
    """Every stored rule version (any review status) with its explicit AND/OR/NOT structure."""
    return _rule_outs(db, _get_scheme(db, scheme_code))


@router.patch("/{scheme_code}/rules/{version}/review-status", response_model=RuleOut)
def update_rule_review_status(
    scheme_code: str,
    version: int,
    body: ReviewStatusUpdate,
    user: User = Depends(require_roles(Role.ADMIN, Role.RESEARCHER)),
    db: Session = Depends(get_db),
) -> RuleOut:
    """Review one rule and its exact dependency edges as one atomic operation.

    Approval is admin-only and requires (1) a verified scheme record, (2) every
    condition linked to a source whose status is verified/approved with a stored
    passage, and (3) a candidate/verified dependency edge for every rule input.
    The endpoint never creates a dependency from free text.
    """
    scheme = _get_scheme(db, scheme_code)
    rule = next((r for r in scheme.rules if r.version == version), None)
    if rule is None:
        raise HTTPException(404, "Rule version not found")

    if body.status == ReviewStatus.APPROVED:
        if user.role != Role.ADMIN:
            raise HTTPException(403, "Only an administrator can approve an eligibility rule")
        if scheme.review_status not in _VERIFIED:
            raise HTTPException(409, "Verify the scheme record before approving its rule")
        source_ids = {c.source_id for c in rule.conditions if c.source_id is not None}
        sources = {s.id: s for s in db.scalars(select(SchemeSource).where(SchemeSource.id.in_(source_ids)))} if source_ids else {}
        for condition in rule.conditions:
            source = sources.get(condition.source_id) if condition.source_id else None
            if (source is None or source.verification_status not in _VERIFIED
                    or not (source.supporting_passage or "").strip()):
                raise HTTPException(409, f"Condition {condition.attribute} needs a verified source and supporting passage")
        attributes = {c.attribute for c in rule.conditions}
        dep_rows = db.scalars(select(SchemeDependency).where(
            SchemeDependency.scheme_id == scheme.id,
            SchemeDependency.dependency_type == DependencyType.RULE_INPUT,
            SchemeDependency.attribute.in_(attributes),
        )).all() if attributes else []
        available = {d.attribute for d in dep_rows}
        missing = sorted(attributes - available)
        if missing:
            raise HTTPException(409, f"Missing explicit rule-input dependency records: {missing}")
        for dependency in dep_rows:
            dependency.status = ReviewStatus.APPROVED

    # Demoting a rule also demotes its exact input edges so coverage cannot
    # falsely claim that an unapproved rule is fully covered.
    if body.status != ReviewStatus.APPROVED:
        attributes = {c.attribute for c in rule.conditions}
        dep_rows = db.scalars(select(SchemeDependency).where(
            SchemeDependency.scheme_id == scheme.id,
            SchemeDependency.dependency_type == DependencyType.RULE_INPUT,
            SchemeDependency.attribute.in_(attributes),
        )).all() if attributes else []
        for dependency in dep_rows:
            dependency.status = body.status

    rule.status = body.status
    for condition in rule.conditions:
        condition.status = body.status
    db.commit()
    refreshed = _get_scheme(db, scheme_code)
    return next(x for x in _rule_outs(db, refreshed) if x.version == version)


@router.patch("/{scheme_code}/review-status", response_model=SchemeSummary)
def update_review_status(
    scheme_code: str,
    body: ReviewStatusUpdate,
    user: User = Depends(require_roles(Role.ADMIN, Role.RESEARCHER)),
    db: Session = Depends(get_db),
) -> Scheme:
    scheme = _get_scheme(db, scheme_code)
    if body.status == ReviewStatus.APPROVED:
        if user.role != Role.ADMIN:
            raise HTTPException(403, "Only an administrator can approve a scheme")
        if not any(s.verification_status in _VERIFIED for s in scheme.sources):
            raise HTTPException(409, "Cannot approve: at least one verified source is required")
    scheme.review_status = body.status
    scheme.review_note = body.note
    scheme.reviewed_by_id = user.id
    scheme.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    return scheme


@router.patch("/sources/{source_id}", response_model=SourceOut)
def update_source(
    source_id: uuid.UUID,
    body: SourceVerificationUpdate,
    user: User = Depends(require_roles(Role.ADMIN, Role.RESEARCHER)),
    db: Session = Depends(get_db),
) -> SchemeSource:
    source = db.get(SchemeSource, source_id)
    if source is None:
        raise HTTPException(404, "Source not found")
    if body.verification_status == ReviewStatus.APPROVED and user.role != Role.ADMIN:
        raise HTTPException(403, "Only an administrator can approve a source")
    source.verification_status = body.verification_status
    if body.supporting_passage is not None:
        source.supporting_passage = body.supporting_passage
    source.verified_by_id = user.id
    source.verified_at = datetime.now(timezone.utc)
    db.commit()
    return source
