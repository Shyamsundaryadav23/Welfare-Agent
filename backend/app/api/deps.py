import uuid
from collections.abc import Callable

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.enums import Role
from app.core.security import decode_access_token
from app.database.session import get_db
from app.models import Citizen, User

_bearer = HTTPBearer(auto_error=False)
_UNAUTH = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated",
                        headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise _UNAUTH
    try:
        payload = decode_access_token(creds.credentials)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise _UNAUTH
    user = db.get(User, user_id)
    # Role is read from the database on every request, never trusted from the token.
    if user is None or not user.is_active:
        raise _UNAUTH
    return user


def require_roles(*roles: Role) -> Callable[[User], User]:
    def dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
        return user
    return dep


def can_access_citizen(user: User, citizen: Citizen) -> bool:
    return (user.role == Role.ADMIN
            or (user.role == Role.RESEARCHER and citizen.is_synthetic)
            or (user.role == Role.CITIZEN and citizen.user_id == user.id))


def get_authorized_citizen(
    citizen_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Citizen:
    """Ownership/role check for every citizen-scoped route.

    * CITIZEN: only their own record.
    * ADMIN: any record.
    * RESEARCHER: synthetic records only.
    Unauthorised access returns 404 (not 403) so record existence is not disclosed.
    """
    citizen = db.get(Citizen, citizen_id)
    if citizen is None or not can_access_citizen(user, citizen):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Citizen not found")
    return citizen


# ---- optional AI components (overridable in tests via app.dependency_overrides) -------------------------------------------
def get_llm():
    """The local language model client, or None when disabled. Never required for the application to work."""
    from app.agents.llm import get_llm_client
    from app.core.config import get_settings
    return get_llm_client(get_settings())


def get_optional_embedder():
    """Embedder for evidence enrichment; None if the configured backend cannot load (the workflow then skips enrichment)."""
    from app.core.config import get_settings
    from app.retrieval.embeddings import EmbeddingUnavailable, get_embedder
    try:
        return get_embedder(get_settings())
    except EmbeddingUnavailable:
        return None


def get_required_embedder():
    from app.core.config import get_settings
    from app.retrieval.embeddings import EmbeddingUnavailable, get_embedder
    try:
        return get_embedder(get_settings())
    except EmbeddingUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, {"code": "EMBEDDINGS_UNAVAILABLE", "message": str(e)})
