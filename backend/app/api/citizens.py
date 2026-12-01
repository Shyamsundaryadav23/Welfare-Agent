import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authorized_citizen, get_current_user
from app.core.enums import Role
from app.database.session import get_db
from app.models import Citizen, CitizenEvent, CitizenState, EligibilityEvaluation, Scheme, User
from app.schemas.citizen import CitizenEventOut, CitizenOut, CitizenStateOut, EvaluationOut

router = APIRouter(prefix="/api/citizens", tags=["citizens"])


@router.get("", response_model=list[CitizenOut])
def list_citizens(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Citizens see only themselves; researchers see synthetic citizens; admins see all."""
    q = select(Citizen).order_by(Citizen.synthetic_ref)
    if user.role == Role.CITIZEN:
        q = q.where(Citizen.user_id == user.id)
    elif user.role == Role.RESEARCHER:
        q = q.where(Citizen.is_synthetic.is_(True))
    return db.scalars(q).all()


@router.get("/me", response_model=CitizenOut)
def my_citizen(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    citizen = db.scalar(select(Citizen).where(Citizen.user_id == user.id))
    if citizen is None:
        raise HTTPException(404, "No citizen profile is linked to this account")
    return citizen


@router.get("/{citizen_id}", response_model=CitizenOut)
def get_citizen(citizen: Citizen = Depends(get_authorized_citizen)):
    return citizen


@router.get("/{citizen_id}/states", response_model=list[CitizenStateOut])
def get_states(citizen: Citizen = Depends(get_authorized_citizen), db: Session = Depends(get_db)):
    return db.scalars(select(CitizenState).where(CitizenState.citizen_id == citizen.id)
                      .order_by(CitizenState.version)).all()


@router.get("/{citizen_id}/events", response_model=list[CitizenEventOut])
def get_events(citizen: Citizen = Depends(get_authorized_citizen), db: Session = Depends(get_db)):
    return db.scalars(select(CitizenEvent).where(CitizenEvent.citizen_id == citizen.id)
                      .order_by(CitizenEvent.effective_at)).all()


@router.get("/{citizen_id}/evaluations", response_model=list[EvaluationOut])
def get_evaluations(citizen: Citizen = Depends(get_authorized_citizen), db: Session = Depends(get_db)):
    rows = db.execute(
        select(EligibilityEvaluation, Scheme.scheme_code, Scheme.name)
        .join(Scheme, Scheme.id == EligibilityEvaluation.scheme_id)
        .where(EligibilityEvaluation.citizen_id == citizen.id)
        .order_by(EligibilityEvaluation.evaluated_at.desc())
        .limit(500)
    ).all()
    return [
        EvaluationOut(
            id=evaluation.id,
            scheme_id=evaluation.scheme_id,
            scheme_code=scheme_code,
            scheme_name=scheme_name,
            state_id=evaluation.state_id,
            rule_version=evaluation.rule_version,
            rule_status=(evaluation.detail or {}).get("rule_status"),
            authoritative=bool((evaluation.detail or {}).get("authoritative", False)),
            result=evaluation.result.value,
            reasons=evaluation.reasons,
            reason_codes=evaluation.reason_codes or [],
            detail=evaluation.detail,
            as_of=evaluation.as_of,
            evaluated_at=evaluation.evaluated_at,
        )
        for evaluation, scheme_code, scheme_name in rows
    ]
