import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.security import create_access_token, hash_password, verify_password
from app.core.enums import Role
from app.database.session import get_db
from app.models import Citizen, User
from app.schemas.auth import CitizenRegistration, LoginRequest, TokenResponse, UserOut
from app.engine.state_schema import validate_attributes
from app.services.state_service import EventValidationError, create_initial_state
from app.services.temporal_pipeline import evaluate_and_persist_state

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Verified against when the user does not exist, so response time doesn't reveal valid emails.
_DUMMY_HASH = hash_password("not-a-real-password")


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    ok = verify_password(body.password, user.hashed_password if user else _DUMMY_HASH)
    if not user or not ok or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    token, expires_in = create_access_token(user.id, user.role.value)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register_citizen(body: CitizenRegistration, db: Session = Depends(get_db)) -> TokenResponse:
    """Self-service account + real (non-synthetic) citizen profile onboarding.

    Profile values are self-reported, not government-verified. Missing attributes remain missing.
    Government identifiers/documents are intentionally not collected.
    """
    email = str(body.email).lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    issues = validate_attributes(body.attributes)
    if issues:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {
            "message": "Profile attributes are invalid",
            "errors": [issue.to_dict() for issue in issues],
        })

    user = User(email=email, hashed_password=hash_password(body.password), role=Role.CITIZEN)
    db.add(user)
    try:
        db.flush()
        ref = f"CIT-{uuid.uuid4().hex[:16].upper()}"
        citizen = Citizen(user_id=user.id, synthetic_ref=ref, display_name=body.display_name, is_synthetic=False)
        db.add(citizen)
        db.flush()
        state = create_initial_state(db, citizen.id, body.attributes, recorded_by=user.id)
        evaluate_and_persist_state(db, citizen, state)
        db.commit()
    except EventValidationError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {
            "message": "Profile attributes are invalid",
            "errors": [issue.to_dict() for issue in exc.issues],
        })
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint != "ix_users_email":
            raise
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists") from exc
    token, expires_in = create_access_token(user.id, user.role.value)
    return TokenResponse(access_token=token, expires_in=expires_in)
