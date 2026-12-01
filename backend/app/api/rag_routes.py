"""Evidence retrieval endpoints. Retrieval cites evidence; it never verifies a source or approves a rule."""
import base64
import binascii
from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_llm, get_required_embedder, require_roles
from app.core.config import get_settings
from app.core.enums import Role
from app.database.session import get_db
from app.models import DocumentChunk, Scheme, SchemeSource, SourceDocument, User
from app.retrieval import store
from app.retrieval.answer import answer_question
from app.retrieval.extract import ExtractedDocument, ExtractionError, extract_text
from app.schemas.agent import AskIn, DocumentIn, IndexIn

router = APIRouter(prefix="/api/rag", tags=["rag"])


@router.post("/ask")
def ask(body: AskIn, user: User = Depends(get_current_user), db: Session = Depends(get_db), embedder=Depends(get_required_embedder),
        llm=Depends(get_llm)) -> dict:
    """Grounded answer with citations, or an explicit statement that the documents do not contain the answer."""
    if body.scheme_code and db.scalar(select(Scheme.id).where(Scheme.scheme_code == body.scheme_code)) is None:
        raise HTTPException(404, "Scheme not found")
    ans = answer_question(db, body.question, embedder, llm, scheme_code=body.scheme_code, verified_only=body.verified_only,
                          min_score=get_settings().rag_min_score)
    return ans.to_dict()


@router.post("/index", dependencies=[Depends(require_roles(Role.ADMIN, Role.RESEARCHER))])
def index_catalogue(body: IndexIn, db: Session = Depends(get_db), embedder=Depends(get_required_embedder)) -> dict:
    """Index stored catalogue text (idempotent). Does not change any review status."""
    out = store.index_schemes(db, embedder, scheme_codes=body.scheme_codes, limit=body.limit)
    return {**out, "note": "Indexing makes text searchable; it does not verify sources or approve rules."}


@router.post("/index-selected-cohort", dependencies=[Depends(require_roles(Role.ADMIN, Role.RESEARCHER))])
def index_selected_cohort(db: Session = Depends(get_db), embedder=Depends(get_required_embedder)) -> dict:
    """Index the 50 selected schemes' existing catalogue fields for research Q&A.

    This indexes stored catalogue text only. It does NOT fetch official URLs, ingest PDFs,
    verify sources, or approve eligibility rules. The original source review status is retained.
    """
    codes = list(db.scalars(select(Scheme.scheme_code).where(
        Scheme.tags.contains(["research_cohort_50"])).order_by(Scheme.scheme_code)))
    if not codes:
        raise HTTPException(409, "The selected 50-scheme cohort has not been imported yet")
    out = store.index_schemes(db, embedder, scheme_codes=codes)
    return {**out, "schemes_selected": len(codes),
            "note": "Only existing catalogue text was indexed. Sources remain at their current review status; this does not fetch official documents, verify facts, or approve rules."}


@router.post("/sources/{source_id}/documents", status_code=201, dependencies=[Depends(require_roles(Role.ADMIN))])
def upload_document(source_id: str, body: DocumentIn, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                    embedder=Depends(get_required_embedder)) -> dict:
    import uuid
    try:
        sid = uuid.UUID(source_id)
    except ValueError:
        raise HTTPException(404, "Source not found")
    source = db.get(SchemeSource, sid)
    if source is None:
        raise HTTPException(404, "Source not found")
    try:
        if body.text is not None:
            doc = extract_text(body.text.encode("utf-8"), body.media_type or "text/plain")
        else:
            try:
                raw = base64.b64decode(body.content_base64 or "", validate=True)
            except (binascii.Error, ValueError):
                raise HTTPException(422, "content_base64 is not valid base64")
            doc = extract_text(raw, body.media_type)
    except ExtractionError as e:
        raise HTTPException(422, {"message": str(e), "code": "EXTRACTION_FAILED"})
    collected = body.collected_at.astimezone(timezone.utc) if body.collected_at else None
    sd, n = store.ingest_document(db, source, doc, embedder, title=body.title, media_type=body.media_type or "text/plain",
                                  collected_at=collected, user_id=user.id)
    db.commit()
    return {"document_id": str(sd.id), "chunks_created": n, "characters": sd.char_count, "pages": sd.page_count,
            "extraction_method": sd.extraction_method, "source_verification_status": source.verification_status.value,
            "note": "Indexing does not verify or approve this source; it remains subject to human review."}


@router.get("/stats")
def stats(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    by_status = dict(db.execute(select(SchemeSource.verification_status, func.count()).join(
        DocumentChunk, DocumentChunk.source_id == SchemeSource.id).group_by(SchemeSource.verification_status)).all())
    return {"documents": db.scalar(select(func.count()).select_from(SourceDocument)),
            "chunks": db.scalar(select(func.count()).select_from(DocumentChunk)),
            "chunks_by_source_verification_status": {k.value: v for k, v in by_status.items()},
            "pgvector": store.pgvector_available(db)}
