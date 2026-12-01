"""Agentic workflow endpoints. Both input paths (natural language / structured) run the same LangGraph workflow."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import workflow as wf
from app.agents.llm import LLMHealth, check_llm_health
from app.api.deps import can_access_citizen, get_current_user, get_llm, get_optional_embedder
from app.core.attributes import ATTRIBUTES
from app.core.enums import Role
from app.core.config import get_settings
from app.database.session import get_db
from app.models import AgentRun, Citizen, DocumentChunk, User
from app.retrieval.store import pgvector_available
from app.schemas.agent import AgentEventIn, AgentMeEventIn, ClarifyIn
from app.services.state_service import StateConflictError

router = APIRouter(prefix="/api/agent", tags=["agent"])

_NOT_FOUND = {"RUN_NOT_FOUND", "CITIZEN_NOT_FOUND"}


def _http(e: StateConflictError) -> HTTPException:
    return HTTPException(404 if e.code in _NOT_FOUND else 409, {"message": e.message, "code": e.code})


def _authorized_citizen(db: Session, user: User, citizen_id: uuid.UUID) -> Citizen:
    c = db.get(Citizen, citizen_id)
    if c is None or not can_access_citizen(user, c):
        raise HTTPException(404, "Citizen not found")
    return c


def _authorized_run(db: Session, user: User, run_id: uuid.UUID) -> AgentRun:
    run = db.get(AgentRun, run_id)
    c = db.get(Citizen, run.citizen_id) if run is not None and run.citizen_id else None
    if run is None or c is None or not can_access_citizen(user, c):
        raise HTTPException(404, {"message": "run not found", "code": "RUN_NOT_FOUND"})
    return run


def _deps(db: Session, user: User, llm, embedder) -> wf.Deps:
    return wf.Deps(db=db, user_id=user.id, llm=llm, embedder=embedder)


@router.get("/status")
def agent_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """What AI features are available right now. The application works fully without any of them."""
    s = get_settings()
    h: LLMHealth = check_llm_health(s, timeout=3.0)
    from app.retrieval.embeddings import EmbeddingUnavailable, get_embedder
    try:
        emb = get_embedder(s)
        embedding = {"backend": s.embedding_backend, "model": emb.name, "dim": emb.dim, "lexical": bool(getattr(emb, "lexical", False)), "available": True}
    except EmbeddingUnavailable as e:
        embedding = {"backend": s.embedding_backend, "available": False, "detail": str(e)}
    from app.core.attributes import EVENT_TYPES
    attributes = [{"name": n, "label": a["label"], "type": a["type"], "unit": a.get("unit"), "enum": a.get("enum")}
                  for n, a in ATTRIBUTES.items()]
    # CLOCK_TICK is a system/time-advance event with no citizen-entered attribute
    # value. Keep it out of the natural-language/attribute form selector; it is
    # submitted through the explicit temporal event endpoint instead.
    return {"attributes": attributes, "event_types": [t for t in EVENT_TYPES if t != "clock_tick"],
            "natural_language": {"enabled": h.enabled, "usable": h.usable, "model": h.model, "detail": h.detail},
            "structured_submission": {"available": True},
            "embedding": embedding, "pgvector": pgvector_available(db),
            "indexed_chunks": db.scalar(select(func.count()).select_from(DocumentChunk))}


@router.post("/events", status_code=201)
def submit_event(body: AgentEventIn, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                 llm=Depends(get_llm), embedder=Depends(get_optional_embedder)) -> dict:
    """Natural-language (`text`) or structured (`structured`) submission. Returns a run: awaiting_confirmation,
    awaiting_clarification, invalid, interpretation_unavailable, or (structured + confirm) succeeded."""
    citizen = _authorized_citizen(db, user, body.citizen_id)
    mode = "natural_language" if body.text and body.text.strip() else "structured"
    try:
        return wf.start_intake(
            _deps(db, user, llm, embedder), citizen.id, mode=mode, text=body.text,
            structured=body.structured.model_dump() if body.structured else None, effective_at=body.effective_at,
            ignore_unsupported=body.ignore_unsupported, confirm=body.confirm)
    except StateConflictError as e:
        raise _http(e)


@router.post("/me/events", status_code=201)
def submit_my_event(body: AgentMeEventIn, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                    llm=Depends(get_llm), embedder=Depends(get_optional_embedder)) -> dict:
    """Citizen chat submission; the profile is resolved exclusively from the authenticated account."""
    if user.role is not Role.CITIZEN:
        raise HTTPException(403, "Only citizens can submit changes through this endpoint")
    citizen = db.scalar(select(Citizen).where(Citizen.user_id == user.id))
    if citizen is None:
        raise HTTPException(404, "No citizen profile is linked to this account")
    mode = "natural_language" if body.text and body.text.strip() else "structured"
    try:
        return wf.start_intake(
            _deps(db, user, llm, embedder), citizen.id, mode=mode, text=body.text,
            structured=body.structured.model_dump() if body.structured else None,
            effective_at=body.effective_at, ignore_unsupported=body.ignore_unsupported, confirm=body.confirm,
        )
    except StateConflictError as e:
        raise _http(e)


@router.post("/runs/{run_id}/clarify")
def clarify(run_id: uuid.UUID, body: ClarifyIn, user: User = Depends(get_current_user), db: Session = Depends(get_db),
            llm=Depends(get_llm), embedder=Depends(get_optional_embedder)) -> dict:
    run = _authorized_run(db, user, run_id)
    try:
        return wf.start_intake(_deps(db, user, llm, embedder), run.citizen_id, mode=run.mode, run_id=run.id, addendum=body.text,
                               structured=body.structured.model_dump() if body.structured else None,
                               effective_at=body.effective_at, ignore_unsupported=body.ignore_unsupported)
    except StateConflictError as e:
        raise _http(e)


@router.post("/runs/{run_id}/confirm")
def confirm(run_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db),
            llm=Depends(get_llm), embedder=Depends(get_optional_embedder)) -> dict:
    """The explicit confirmation. Creates the new immutable state and runs the deterministic evaluation."""
    run = _authorized_run(db, user, run_id)
    try:
        return wf.confirm_run(_deps(db, user, llm, embedder), run.id, run.citizen_id)
    except StateConflictError as e:
        raise _http(e)


@router.post("/runs/{run_id}/reject")
def reject(run_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    run = _authorized_run(db, user, run_id)
    try:
        return wf.reject_run(_deps(db, user, None, None), run.id, run.citizen_id)
    except StateConflictError as e:
        raise _http(e)


@router.get("/runs/{run_id}")
def get_run(run_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """The run summary plus its full audit trace (steps, inputs, evidence references, durations, errors)."""
    return wf.run_view(_authorized_run(db, user, run_id), include_trace=True)


@router.get("/runs")
def list_runs(citizen_id: uuid.UUID = Query(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    _authorized_citizen(db, user, citizen_id)
    rows = db.scalars(select(AgentRun).where(AgentRun.citizen_id == citizen_id).order_by(AgentRun.started_at.desc()).limit(100))
    return [wf.run_view(r) for r in rows]
