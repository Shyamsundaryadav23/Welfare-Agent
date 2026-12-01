from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def liveness() -> dict:
    """Process is up (no dependencies checked)."""
    return {"status": "ok"}


@router.get("/api/health")
def readiness(db: Session = Depends(get_db)) -> dict:
    """Process is up AND the database answers."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "Database unavailable")
    s = get_settings()
    return {"status": "ok", "database": "ok", "environment": s.environment, "demo_mode": s.demo_mode}


@router.get("/api/health/llm")
def llm_readiness() -> dict:
    """Is the language-model provider configured and reachable? Booleans only: no endpoint URL, no credentials."""
    from app.agents.llm import check_llm_health, validate_llm_settings
    s = get_settings()
    h = check_llm_health(s, timeout=3.0)
    return {"provider": h.provider, "model": h.model, "configured": h.enabled, "reachable": h.reachable, "model_present": h.model_present,
            "usable": h.usable, "detail": h.detail, "config_errors": [i["code"] for i in validate_llm_settings(s) if i["severity"] == "error"]}
