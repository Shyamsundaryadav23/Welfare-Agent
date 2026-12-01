"""Stage 2 endpoints: event proposals/confirmation, transitions, evaluation and dependencies."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.api.deps import can_access_citizen, get_authorized_citizen, get_current_user, require_roles
from app.core.attributes import ATTRIBUTES
from app.core.enums import DataOrigin, ProposalStatus, Role, TransitionType
from app.core.config import get_settings
from app.database.session import get_db
from app.engine.evaluator import evaluate_scheme
from app.engine.state_schema import EventData
from app.models import (
    Citizen, CitizenState, EligibilityRule, EligibilityTransition, EventProposal, Explanation, Scheme, User,
    CitizenEvent,
)
from app.schemas.citizen import CitizenEventOut, CitizenStateOut
from app.schemas.engine import (
    AttributeDependencies, DependencyOut, EligibilityChatIn, EvaluateRequest, EventIn, PipelineOut, ProposalOut, ProposalResult,
    TransitionOut,
)
from app.services import dependency_service as deps
from app.services.rule_loader import load_rules
from app.services import state_service as states
from app.services.temporal_pipeline import evaluate_for_state, persist_evaluation, run_transition_pipeline
from app.engine.state_schema import validate_value

citizens_router = APIRouter(prefix="/api/citizens", tags=["temporal"])
eligibility_router = APIRouter(prefix="/api/eligibility", tags=["eligibility"], dependencies=[Depends(get_current_user)])
dependency_router = APIRouter(prefix="/api", tags=["dependencies"], dependencies=[Depends(get_current_user)])


def _issues_http(e: states.EventValidationError) -> HTTPException:
    return HTTPException(422, {"message": "Event validation failed", "errors": [i.to_dict() for i in e.issues]})


def _conflict_http(e: states.StateConflictError) -> HTTPException:
    return HTTPException(409, {"message": e.message, "code": e.code})


def _transition_outs(db: Session, rows: list[EligibilityTransition]) -> list[TransitionOut]:
    if not rows:
        return []
    schemes = {s.id: s for s in db.scalars(select(Scheme).where(Scheme.id.in_({r.scheme_id for r in rows})))}
    expl = {e.transition_id: e for e in db.scalars(select(Explanation).where(Explanation.transition_id.in_([r.id for r in rows])))}
    return [TransitionOut(
        id=r.id, scheme_code=schemes[r.scheme_id].scheme_code, scheme_name=schemes[r.scheme_id].name,
        transition_type=r.transition_type.value, from_result=r.from_result.value if r.from_result else None,
        to_result=r.to_result.value, from_rule_version=r.from_rule_version, to_rule_version=r.to_rule_version,
        changed_attributes=r.changed_attributes, explanation=expl[r.id].text if r.id in expl else None,
        evidence=expl[r.id].evidence if r.id in expl else [], trigger_event_id=r.trigger_event_id,
        detected_at=r.detected_at) for r in rows]


def _commit_and_process(db: Session, citizen: Citizen, proposal: EventProposal, user: User) -> ProposalResult:
    try:
        event, prev, new = states.create_new_state(db, proposal, confirmed_by=user.id)
    except states.EventValidationError as e:
        db.rollback()
        raise _issues_http(e)
    except states.StateConflictError as e:
        db.rollback()
        raise _conflict_http(e)
    db.commit()  # the validated, confirmed event and its immutable state are durable from here on
    result = run_transition_pipeline(db, citizen, event, prev, new)
    db.commit()
    db.refresh(proposal)
    return ProposalResult(
        proposal=ProposalOut.from_orm_proposal(proposal), event=CitizenEventOut.model_validate(event),
        new_state=CitizenStateOut.model_validate(new),
        pipeline=PipelineOut(status=result.status, run_id=result.run_id, exhaustive=result.exhaustive,
                             coverage=result.coverage, error=result.error),
        transitions=_transition_outs(db, result.transitions))


@citizens_router.post("/{citizen_id}/events", response_model=ProposalResult, status_code=201)
def post_event(body: EventIn, citizen: Citizen = Depends(get_authorized_citizen), user: User = Depends(get_current_user),
               db: Session = Depends(get_db)) -> ProposalResult:
    """Validate and record a proposed change. With confirm=false (default) nothing changes until the proposal is
    confirmed; with confirm=true the event is confirmed immediately."""
    data = EventData(event_type=body.event_type, effective_at=body.effective_at, changes=body.changes, note=body.note)
    try:
        proposal = states.propose_event(db, citizen.id, data, proposed_by=user.id)
    except states.EventValidationError as e:
        db.rollback()
        raise _issues_http(e)
    db.commit()
    if body.confirm:
        return _commit_and_process(db, citizen, proposal, user)
    return ProposalResult(proposal=ProposalOut.from_orm_proposal(proposal))


def _get_proposal(db: Session, citizen: Citizen, proposal_id: uuid.UUID) -> EventProposal:
    p = db.get(EventProposal, proposal_id)
    if p is None or p.citizen_id != citizen.id:
        raise HTTPException(404, "Proposal not found")
    return p


@citizens_router.get("/{citizen_id}/event-proposals", response_model=list[ProposalOut])
def list_proposals(status: ProposalStatus | None = None, citizen: Citizen = Depends(get_authorized_citizen),
                   db: Session = Depends(get_db)):
    q = select(EventProposal).where(EventProposal.citizen_id == citizen.id).order_by(EventProposal.proposed_at.desc())
    if status:
        q = q.where(EventProposal.status == status)
    return [ProposalOut.from_orm_proposal(p) for p in db.scalars(q.limit(200))]


@citizens_router.post("/{citizen_id}/event-proposals/{proposal_id}/confirm", response_model=ProposalResult)
def confirm_proposal(proposal_id: uuid.UUID, citizen: Citizen = Depends(get_authorized_citizen),
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ProposalResult:
    return _commit_and_process(db, citizen, _get_proposal(db, citizen, proposal_id), user)


@citizens_router.post("/{citizen_id}/event-proposals/{proposal_id}/reject", response_model=ProposalOut)
def reject_proposal(proposal_id: uuid.UUID, citizen: Citizen = Depends(get_authorized_citizen),
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ProposalOut:
    p = _get_proposal(db, citizen, proposal_id)
    try:
        states.reject_proposal(db, p, user.id)
    except states.StateConflictError as e:
        db.rollback()
        raise _conflict_http(e)
    db.commit()
    return ProposalOut.from_orm_proposal(p)


@citizens_router.get("/{citizen_id}/transitions", response_model=list[TransitionOut])
def get_transitions(scheme_code: str | None = Query(None, max_length=160), transition_type: TransitionType | None = None,
                    citizen: Citizen = Depends(get_authorized_citizen), db: Session = Depends(get_db)):
    q = select(EligibilityTransition).where(EligibilityTransition.citizen_id == citizen.id)
    if scheme_code:
        q = q.join(Scheme, Scheme.id == EligibilityTransition.scheme_id).where(Scheme.scheme_code == scheme_code)
    if transition_type:
        q = q.where(EligibilityTransition.transition_type == transition_type)
    rows = list(db.scalars(q.order_by(EligibilityTransition.detected_at.desc(), EligibilityTransition.id).limit(200)))
    return _transition_outs(db, rows)


@eligibility_router.post("/evaluate")
def evaluate(body: EvaluateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """Evaluate a citizen's recorded state against stored rules. Read-only unless persist=true."""
    citizen = db.get(Citizen, body.citizen_id)
    if citizen is None or not can_access_citizen(user, citizen):
        raise HTTPException(404, "Citizen not found")
    all_states = states.get_state_history(db, citizen.id)
    if not all_states:
        raise HTTPException(409, {"message": "Citizen has no recorded state", "code": "NO_STATE"})
    state = next((s for s in all_states if s.version == body.state_version), None) if body.state_version else all_states[-1]
    if state is None:
        raise HTTPException(404, "State version not found")
    if body.scheme_codes:
        schemes = list(db.scalars(select(Scheme).where(Scheme.scheme_code.in_(body.scheme_codes)).order_by(Scheme.scheme_code)))
        missing = sorted(set(body.scheme_codes) - {s.scheme_code for s in schemes})
        if missing:
            raise HTTPException(404, {"message": "Unknown scheme codes", "codes": missing})
    else:  # default: every scheme that has at least one stored rule (capped)
        schemes = list(db.scalars(select(Scheme).where(exists().where(EligibilityRule.scheme_id == Scheme.id))
                                  .order_by(Scheme.scheme_code).limit(200)))
    results = evaluate_for_state(db, schemes, state)
    if body.persist:
        for s in schemes:
            persist_evaluation(db, citizen.id, s, state, results[s.id], None)
        db.commit()
    return {"citizen_id": str(citizen.id), "state_version": state.version, "state_effective_from": state.valid_from.isoformat(),
            "persisted": body.persist, "results": [results[s.id].to_dict() | {"scheme_name": s.name} for s in schemes]}


@eligibility_router.post("/me")
def eligibility_chat(body: EligibilityChatIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """Evaluate the signed-in citizen's latest profile. Follow-up answers are validated and never persisted."""
    if user.role is not Role.CITIZEN:
        raise HTTPException(403, "Only citizens can use personal eligibility assessment")
    citizen = db.scalar(select(Citizen).where(Citizen.user_id == user.id))
    if citizen is None:
        raise HTTPException(404, "No citizen profile is linked to this account")
    state = db.scalar(select(CitizenState).where(CitizenState.citizen_id == citizen.id)
                      .order_by(CitizenState.version.desc()).limit(1))
    if state is None:
        raise HTTPException(409, {"message": "No profile state is recorded", "code": "NO_STATE"})

    # First evaluate the saved state to establish which unanswered fields the rules actually need.
    visible_filter = None if get_settings().demo_mode else Scheme.data_origin != DataOrigin.SYNTHETIC_FIXTURE
    scheme_filter = exists().where(EligibilityRule.scheme_id == Scheme.id)
    if visible_filter is not None:
        scheme_filter = scheme_filter & visible_filter
    available_query = select(func.count()).select_from(Scheme).where(scheme_filter)
    total_query = select(func.count()).select_from(Scheme)
    if visible_filter is not None:
        total_query = total_query.where(visible_filter)
    available_count = db.scalar(available_query) or 0
    total_schemes = db.scalar(total_query) or 0
    schemes = list(db.scalars(select(Scheme).where(scheme_filter).order_by(Scheme.scheme_code).limit(500)))
    base_results = evaluate_for_state(db, schemes, state)

    missing_attributes = {
        condition["attribute"]
        for scheme in schemes
        for evaluation in [base_results[scheme.id]]
        if evaluation.authoritative and evaluation.status.value == "UNKNOWN"
        for condition in evaluation.to_dict()["conditions"]
        if condition["reason_code"] == "MISSING_VALUE"
    }
    invalid_answers = {}
    for attribute, value in body.answers.items():
        if attribute not in missing_attributes:
            invalid_answers[attribute] = "This field is not currently requested by an applicable rule."
        else:
            issues = validate_value(attribute, value)
            if issues:
                invalid_answers[attribute] = "; ".join(issue.message for issue in issues)
    if invalid_answers:
        raise HTTPException(422, {
            "message": "Follow-up answers are invalid",
            "errors": [{"attribute": attribute, "message": message} for attribute, message in invalid_answers.items()],
        })

    attributes = {**state.attributes, **body.answers}
    if body.answers:
        codes = {scheme.id: scheme.scheme_code for scheme in schemes}
        rules = load_rules(db, codes, codes)
        assessments = {
            scheme.id: evaluate_scheme(scheme.scheme_code, rules[scheme.id], attributes,
                                       as_of=state.valid_from, state_version=state.version)
            for scheme in schemes
        }
    else:
        assessments = base_results
    question_attributes = {
        condition["attribute"]
        for scheme in schemes
        for evaluation in [assessments[scheme.id]]
        if evaluation.authoritative and evaluation.status.value == "UNKNOWN"
        for condition in evaluation.to_dict()["conditions"]
        if condition["reason_code"] == "MISSING_VALUE"
    }
    questions = [{
        "attribute": name,
        "label": ATTRIBUTES[name]["label"],
        "type": ATTRIBUTES[name]["type"],
        "unit": ATTRIBUTES[name].get("unit"),
        "enum": ATTRIBUTES[name].get("enum"),
        "question": f"What is your {ATTRIBUTES[name]['label']}?",
    } for name in sorted(question_attributes)]

    caveats = ["This is an informational estimate, not an official eligibility decision."]
    if total_schemes > available_count:
        caveats.append(f"{total_schemes - available_count} listed scheme(s) have no structured rule and were not evaluated.")
    if available_count > len(schemes):
        caveats.append(f"Only {len(schemes)} of {available_count} schemes with rules were evaluated in this request.")
    results = []
    for scheme in schemes:
        evaluated = assessments[scheme.id]
        results.append({
            "scheme_code": scheme.scheme_code,
            "scheme_name": scheme.name,
            "data_origin": scheme.data_origin.value,
            "review_status": scheme.review_status.value,
            "status": evaluated.status.value,
            "authoritative": evaluated.authoritative,
            "rule_status": evaluated.rule_status,
            "rule_version": evaluated.rule_version,
            "conditions": [condition.to_dict() for condition in evaluated.conditions],
            "reason_codes": evaluated.reason_codes,
            "sources": evaluated.sources,
        })
        if scheme.data_origin is DataOrigin.SYNTHETIC_FIXTURE:
            caveats.append("Synthetic demo schemes and their criteria are fictional and only for software demonstration.")
        elif scheme.review_status.value != "approved" or not evaluated.authoritative:
            caveats.append(f"{scheme.scheme_code} is not backed by an approved rule; its result cannot be treated as authoritative.")
    return {
        "citizen_name": citizen.display_name,
        "is_synthetic_citizen": citizen.is_synthetic,
        "state_version": state.version,
        "temporary_answers_used": bool(body.answers),
        "results": results,
        "questions": questions,
        "caveats": list(dict.fromkeys(caveats)),
        "coverage": {"available_with_rules": available_count, "evaluated": len(schemes),
                     "not_evaluated_without_rules": max(0, total_schemes - available_count),
                     "truncated": available_count > len(schemes)},
        "note": "Eligibility results are produced only by the deterministic rule engine. Follow-up answers are temporary and were not saved.",
    }


@dependency_router.get("/dependencies/{attribute}", response_model=AttributeDependencies)
def get_attribute_dependencies(attribute: str, include_unapproved: bool = False,
                               selected_cohort_50: bool = False,
                               user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AttributeDependencies:
    if attribute not in ATTRIBUTES:
        raise HTTPException(404, f"Unknown attribute '{attribute}'")
    if include_unapproved and user.role not in (Role.ADMIN, Role.RESEARCHER):
        raise HTTPException(403, "Only admins and researchers may view unapproved dependency records")
    scope = deps.SchemeScope(selected_cohort_only=selected_cohort_50)
    records = deps.get_dependencies(db, attribute, include_unapproved=include_unapproved, scope=scope)
    cov = deps.coverage_report(db, scope)
    return AttributeDependencies(
        attribute=attribute, label=ATTRIBUTES[attribute]["label"], unit=ATTRIBUTES[attribute].get("unit"),
        dependencies=[DependencyOut(**r.to_dict()) for r in records], exhaustive=cov.exhaustive, coverage=cov.summary())


@dependency_router.get("/dependency-coverage")
def dependency_coverage(selected_cohort_50: bool = False, db: Session = Depends(get_db)) -> dict:
    scope = deps.SchemeScope(selected_cohort_only=selected_cohort_50)
    return deps.coverage_report(db, scope).summary(max_items=100)
