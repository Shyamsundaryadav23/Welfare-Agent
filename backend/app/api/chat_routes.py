"""Citizen chat API. Identity comes from the bearer token only; conversation ids are checked against the authenticated user."""
import logging
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.llm import check_llm_health, validate_llm_settings
from app.api.deps import get_current_user, get_llm, get_optional_embedder
from app.chat import service as chat
from app.core.config import Settings, get_settings
from app.core.ratelimit import chat_limiter
from app.database.session import get_db
from app.models import User
from app.retrieval.embeddings import EmbeddingUnavailable

log = logging.getLogger("welfare.chat")
router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatMessageIn(BaseModel):
    message: str = Field(min_length=1, max_length=5000)           # the configured CHAT_MAX_MESSAGE_CHARS is enforced by the service
    conversation_id: uuid.UUID | None = None
    answers: dict[str, Any] = Field(default_factory=dict, max_length=20)   # temporary eligibility follow-up answers (never saved)
    language: Literal["en", "hi"] | None = None                          # explicit UI choice; otherwise detected from the message


class RunActionIn(BaseModel):
    conversation_id: uuid.UUID | None = None
    language: Literal["en", "hi"] = "en"


class ErrorOut(BaseModel):
    code: str
    layer: str
    retryable: bool
    message: str


class ChatReplyOut(BaseModel):
    conversation_id: str | None
    message_id: str | None
    history_enabled: bool
    language: Literal["en", "hi"]
    intent: str
    status: str
    text: str
    citations: list[dict]
    caveats: list[str]
    eligibility: dict | None
    questions: list[dict]
    run: dict | None
    suggestions: list[str]
    error: ErrorOut | None
    degraded: dict | None
    verification: Literal["verified", "unverified", "none"]
    disclaimer: str | None
    fallback: str | None
    llm: dict
    meta: dict = Field(default_factory=dict)


def _service(db: Session, user: User, llm, settings: Settings) -> chat.ChatService:
    def embedder():
        from app.retrieval.embeddings import get_embedder
        return get_embedder(settings)
    return chat.ChatService(db, user, settings, llm, embedder)


def _http(e: chat.ChatError) -> HTTPException:
    return HTTPException(e.status, {"code": e.code, "message": e.message, **({"errors": e.detail.get("errors")} if e.detail.get("errors") else {})})


def _limit(user: User, settings: Settings) -> None:
    wait = chat_limiter.check(f"chat:{user.id}", settings.chat_rate_limit_per_minute)
    if wait is not None:
        raise HTTPException(429, {"code": "RATE_LIMITED", "message": "You are sending messages too quickly. Please wait a moment."},
                            headers={"Retry-After": str(int(wait))})


@router.post("/messages", response_model=ChatReplyOut)
def post_message(body: ChatMessageIn, user: User = Depends(get_current_user), db: Session = Depends(get_db), llm=Depends(get_llm)) -> dict:
    settings = get_settings()
    _limit(user, settings)
    try:
        return _service(db, user, llm, settings).handle_message(body.message, conversation_id=body.conversation_id, answers=body.answers,
                                                          language=body.language)
    except chat.ChatError as e:
        db.rollback()
        raise _http(e)


@router.post("/runs/{run_id}/confirm", response_model=ChatReplyOut)
def confirm_run(run_id: uuid.UUID, body: RunActionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db), llm=Depends(get_llm)) -> dict:
    settings = get_settings()
    _limit(user, settings)
    try:
        return _service(db, user, llm, settings).confirm_change(run_id, body.conversation_id, body.language)
    except chat.ChatError as e:
        db.rollback()
        raise _http(e)


@router.post("/runs/{run_id}/reject", response_model=ChatReplyOut)
def reject_run(run_id: uuid.UUID, body: RunActionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    try:
        return _service(db, user, None, settings).reject_change(run_id, body.conversation_id, body.language)
    except chat.ChatError as e:
        db.rollback()
        raise _http(e)


@router.post("/conversations", status_code=201)
def new_conversation(user: User = Depends(get_current_user)) -> dict:
    """Start fresh. Conversations are created lazily with the first stored message, so this only reports whether history is on."""
    return {"conversation_id": None, "history_enabled": get_settings().llm_enable_history}


@router.get("/conversations")
def conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    return chat.list_conversations(db, user) if get_settings().llm_enable_history else []


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    try:
        return chat.get_conversation(db, user, conversation_id)
    except chat.ChatError as e:
        raise _http(e)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    try:
        chat.delete_conversation(db, user, conversation_id)
    except chat.ChatError as e:
        raise _http(e)


@router.get("/status")
def status(user: User = Depends(get_current_user)) -> dict:
    """Readiness of the chat stack. Never includes credentials, endpoint URLs or key material."""
    s = get_settings()
    h = check_llm_health(s, timeout=3.0)
    try:
        from app.retrieval.embeddings import get_embedder
        emb = {"available": True, "backend": s.embedding_backend, "model": get_embedder(s).name}
    except EmbeddingUnavailable as e:
        emb = {"available": False, "backend": s.embedding_backend, "detail": str(e)}
    return {"llm": {"provider": h.provider, "model": h.model, "configured": h.enabled, "reachable": h.reachable,
                    "model_present": h.model_present, "usable": h.usable, "detail": h.detail},
            "config_issues": validate_llm_settings(s), "retrieval": emb, "history_enabled": s.llm_enable_history,
            "limits": {"max_message_chars": s.chat_max_message_chars, "rate_per_minute": s.chat_rate_limit_per_minute,
                       "context_tokens": s.llm_context_tokens, "max_output_tokens": s.llm_max_output_tokens,
                       "max_concurrency": s.llm_max_concurrency}}
