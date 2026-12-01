"""Ingestion and retrieval. Indexing a document NEVER changes a source's verification status or any rule."""
from __future__ import annotations

import hashlib
import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable
import re

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.core.enums import ReviewStatus
from app.models import DocumentChunk, Scheme, SchemeSource, SourceDocument
from app.retrieval.chunking import chunk_faq_text, chunk_text
from app.retrieval.embeddings import Embedder, cosine, tokenize
from app.retrieval.extract import ExtractedDocument

VERIFIED = (ReviewStatus.VERIFIED.value, ReviewStatus.APPROVED.value)
CATALOGUE_FIELDS = ("eligibility_text", "benefits", "details", "application_process", "documents_text")

# Query scaffolding and source wording differ in citizen questions. With the hashing
# embedder, retrieval uses a content-only lexical gate; counting every query token
# literally made phrases such as "according to PFRDA FAQ, explain whether" consume
# the overlap budget and reject the very APY passages that answer the question.
_RETRIEVAL_QUERY_NOISE = frozenset({
    "according", "faq", "pfrda", "apy", "explain", "whether", "please", "tell",
    "show", "scheme", "source", "information", "kindly", "pmjjby", "pmsby",
    "someone", "somebody", "anyone", "person", "people", "happen", "happens", "away", "shortly", "just", "up",
    "mein", "me", "par", "hone", "hona", "hota", "hote", "hai", "hain", "kya", "milta", "milti", "milenge", "milega", "ke", "ki", "ka", "ko", "se", "bhi",
    "में", "पर", "होने", "होता", "है", "हैं", "क्या", "मिलता", "मिलती", "मिलेगा", "के", "की", "का", "को", "से", "भी",
    # English question scaffolding: these words express how a question is phrased,
    # not what the evidence must contain. Removing them keeps short citizen queries
    # from spending their lexical-overlap budget on grammar.
    "what", "which", "who", "whom", "whose", "when", "where", "why", "how",
    "does", "do", "did", "is", "are", "was", "were", "be", "been", "being",
    "can", "could", "would", "should", "will", "may", "might",
    "the", "a", "an", "and", "or", "but", "of", "for", "in", "on", "at",
    "to", "from", "with", "about", "under", "by", "it", "this", "that",
    "these", "those", "i", "we", "you", "me", "my", "our", "your", "us",
    "give", "gives", "given", "get", "gets", "got", "please", "tell",
})
_RETRIEVAL_TOKEN_CONCEPT = {
    # Requirement/modal wording. One concept prevents "compulsory" and "required"
    # from being counted as two separate evidence requirements.
    "mandatory": "requirement", "compulsory": "requirement", "required": "requirement",
    "require": "requirement", "necessary": "requirement", "must": "requirement",
    "limit": "requirement", "limits": "requirement", "maximum": "requirement", "max": "requirement",
    # Joining / enrolment terminology used interchangeably in official FAQs.
    "join": "enrolment", "joining": "enrolment", "enrolment": "enrolment",
    "enrollment": "enrolment", "enrol": "enrolment",
    # Submission / furnishing terminology.
    "submit": "submission", "submitted": "submission", "submitting": "submission",
    "provide": "submission", "provided": "submission", "furnish": "submission",
    "furnished": "submission", "furnishing": "submission",
    # Document terminology.
    "document": "document", "documents": "document", "proof": "document", "papers": "document",
    "card": "document", "cards": "document", "passbook": "document", "passbooks": "document",
    "certificate": "document", "certificates": "document", "identity": "document",    # Process / opening terminology.
    "procedure": "procedure", "process": "procedure", "approach": "procedure",
    "apply": "procedure", "application": "procedure", "step": "procedure", "steps": "procedure",
    "open": "account_opening", "opening": "account_opening", "opened": "account_opening",
    # Common spelling variation.
    "aadhar": "aadhaar", "aadhaar": "aadhaar",
    "later": "later", "subsequently": "later", "afterwards": "later", "afterward": "later",
    # Benefits and insurance vocabulary: source wording is often different from the question.
    "benefit": "benefit", "benefits": "benefit", "payout": "benefit", "payouts": "benefit",
    "amount": "benefit", "amounts": "benefit", "sum": "benefit", "assured": "benefit",
    "subsidy": "benefit", "subsidies": "benefit", "grant": "benefit", "grants": "benefit",
    "assistance": "benefit", "aid": "benefit",
    "cover": "coverage", "coverage": "coverage", "covered": "coverage", "insurance": "coverage",
    "insured": "coverage", "insurer": "coverage", "life": "life_cover",
    "death": "death", "deaths": "death", "died": "death", "dies": "death", "dying": "death",
    "deceased": "death", "passed": "death", "passes": "death", "passing": "death",
    "accident": "accident", "accidents": "accident", "accidental": "accident",
    "claim": "claim", "claims": "claim", "claimed": "claim", "claimant": "claim",
    "premium": "premium", "premiums": "premium", "age": "age", "ages": "age", "aged": "age",
    # Common Hinglish / romanised Hindi wording. These map to the same narrow concepts;
    # they do not supply facts or replace evidence matching.
    "maut": "death", "mrityu": "death", "marne": "death", "mrit": "death",
    "durghatna": "accident", "hadsa": "accident", "hadsaa": "accident",
    "bima": "coverage", "beema": "coverage", "labh": "benefit", "fayda": "benefit",
    "faayda": "benefit", "paisa": "benefit", "rashi": "benefit", "kitna": "benefit",
    "umar": "age", "dastavez": "document", "kagaz": "document",
    # Common Devanagari wording in citizen questions.
    "मृत्यु": "death", "मौत": "death", "दुर्घटना": "accident", "बीमा": "coverage",
    "लाभ": "benefit", "फायदा": "benefit", "राशि": "benefit", "कितना": "benefit",
    "उम्र": "age", "आयु": "age", "दस्तावेज": "document", "कागज": "document",
}


def _retrieval_tokens(text_: str) -> set[str]:
    """Tokenize retrieval evidence without changing the stored hashing-v2 embedding format.

    The hash embedder's tokenizer is deliberately unchanged so existing `hashing-v2-384`
    vectors remain compatible. This content-only lexical gate additionally keeps Devanagari
    word clusters intact for evidence matching.
    """
    text_low = (text_ or "").casefold()
    devanagari = set(re.findall(r"[\u0900-\u097F]+", text_low))
    latin_and_other = {token for token in tokenize(text_low) if not re.search(r"[\u0900-\u097F]", token)}
    return latin_and_other | devanagari


def _retrieval_concepts(text_: str, *, scheme_name: str | None = None) -> set[str]:
    """Normalize query/source vocabulary into conservative lexical concepts.

    This is deliberately not a semantic embedding substitute: each concept still has
    to be represented in the actual chunk text. The only phrase-level exception is
    "due course", the source wording used for APY's later Aadhaar submission.
    """
    tokens = _retrieval_tokens(text_)
    tokens -= _RETRIEVAL_QUERY_NOISE
    if scheme_name:
        tokens -= _retrieval_tokens(scheme_name)
    concepts = {_RETRIEVAL_TOKEN_CONCEPT.get(token, token) for token in tokens}
    if {"due", "course"}.issubset(tokens):
        concepts.add("later")
    return concepts


def _lexical_overlap(query: str, content: str, *, scheme_name: str = "", min_overlap: float = 0.5) -> tuple[int, int]:
    """Return (matched concepts, required concepts) for hashing-based retrieval."""
    query_concepts = _retrieval_concepts(query, scheme_name=scheme_name)
    content_concepts = _retrieval_concepts(content)
    if not query_concepts:
        return 0, 1
    matched = len(query_concepts & content_concepts)
    # One genuine subject/concept match is enough for a short, named-scheme
    # query; longer queries still require proportional overlap. Generic question
    # words are removed above, and the downstream sentence-focus/answer guards
    # still decide whether the retrieved text actually supports an answer.
    needed = min(len(query_concepts), max(1, math.ceil(min_overlap * len(query_concepts))))
    return matched, needed


def pgvector_available(db: Session) -> bool:
    """Report pgvector capability using the extension and the actual chunk column.

    The extension check is schema-independent; the column check ensures retrieval can
    actually use vector search. Some test and tenant schemas expose the extension but
    have not yet applied the vector-column migration.
    """
    cached = db.info.get("pgvector")
    if cached is None:
        extension = db.execute(text(
            "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
        )).first()
        column = db.execute(text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = ANY (current_schemas(false)) "
            "AND table_name = 'document_chunks' AND column_name = 'embedding_vec'"
        )).first()
        cached = bool(extension and column)
        db.info["pgvector"] = cached
    return bool(cached)


def _vec_literal(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"



def ingest_document(
    db: Session,
    source: SchemeSource,
    doc: ExtractedDocument,
    embedder: Embedder,
    *,
    title: str,
    media_type: str = "text/plain",
    field: str = "document",
    collected_at: datetime | None = None,
    user_id: uuid.UUID | None = None,
    max_chars: int = 800,
    overlap: int = 100,
    chunking_strategy: str = "generic",
    force_reindex: bool = False,
) -> tuple[SourceDocument, int]:
    """
    Chunk, embed and store one document.

    Idempotent: the same text for the same source+field is indexed once,
    unless force_reindex=True.

    Supports:
      - generic: standard chunking, preserving PDF page boundaries.
      - faq: question-aware chunking for FAQ documents.

    Returns:
        (document, number_of_new_chunks)
    """
    # Validate the requested chunking strategy.
    if chunking_strategy not in {"generic", "faq"}:
        raise ValueError(
            f"Unsupported chunking strategy: {chunking_strategy}"
        )

    # Inspect the COMPLETE extracted source before chunking.
    # This prevents malicious instructions from being split across chunks
    # and partially indexed as apparently harmless evidence.
    from app.chat.guards import looks_like_injection

    source_is_tainted = looks_like_injection(doc.text)

    # Content identity remains independent of the chunking strategy.
    # Changing chunking strategy must not create duplicate SourceDocument rows.
    sha = hashlib.sha256(
        f"{field}\n{doc.text}".encode()
    ).hexdigest()

    existing = db.scalar(
        select(SourceDocument).where(
            SourceDocument.source_id == source.id,
            SourceDocument.sha256 == sha,
        )
    )

    if existing is not None:
        # Purge previously indexed chunks if the complete source is tainted.
        if source_is_tainted:
            db.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.document_id == existing.id
                )
            )
            return existing, 0

        # Preserve normal idempotency unless an explicit reindex is requested.
        have = db.scalar(
            select(DocumentChunk.id).where(
                DocumentChunk.document_id == existing.id,
                DocumentChunk.embedding_model == embedder.name,
            ).limit(1)
        )

        if have is not None and not force_reindex:
            return existing, 0

        sd = existing

        # Explicitly rebuild all chunks for this document.
        # This also removes chunks from older embedding models.
        if force_reindex:
            db.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.document_id == existing.id
                )
            )

    else:
        sd = SourceDocument(
            source_id=source.id,
            title=title[:500],
            media_type=media_type,
            sha256=sha,
            page_count=doc.page_count,
            char_count=len(doc.text),
            extraction_method=doc.method,
            collected_at=collected_at,
            created_by_user_id=user_id,
        )
        db.add(sd)
        db.flush()

    # Never create searchable chunks from a document containing
    # prompt-injection instructions.
    if source_is_tainted:
        return sd, 0

    # Select the chunking strategy.
    if chunking_strategy == "faq":
        chunks = chunk_faq_text(
            doc.text,
            max_chars=max_chars,
            overlap=overlap,
        )
    else:
        chunks = chunk_text(
            doc.text,
            max_chars=max_chars,
            overlap=overlap,
            spans=doc.pages,
        )

    if not chunks:
        return sd, 0

    scheme_name = (
        db.scalar(
            select(Scheme.name).where(
                Scheme.id == source.scheme_id
            )
        )
        or ""
    )

    # Embed each chunk with scheme-name context.
    # The stored and cited content remains the original pure chunk text.
    vectors = embedder.embed(
        [
            f"{scheme_name}. {chunk.text}"
            for chunk in chunks
        ]
    )

    use_vec = pgvector_available(db)

    # When changing embedding models, remove stale vectors.
    # This preserves the existing embedding-model migration behavior.
    db.execute(
        text(
            """
            DELETE FROM document_chunks
            WHERE document_id = :d
              AND embedding_model <> :m
            """
        ),
        {
            "d": sd.id,
            "m": embedder.name,
        },
    )

    # Store the newly generated chunks.
    for chunk, vector in zip(chunks, vectors):
        row = DocumentChunk(
            scheme_id=source.scheme_id,
            source_id=source.id,
            document_id=sd.id,
            chunk_index=chunk.index,
            field=field,
            content=chunk.text,
            content_hash=hashlib.sha256(
                chunk.text.encode()
            ).hexdigest(),
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            char_start=chunk.char_start,
            char_end=chunk.char_end,
            embedding=[
                round(value, 6)
                for value in vector
            ],
            embedding_model=embedder.name,
        )

        db.add(row)
        db.flush()

        if use_vec:
            db.execute(
                text(
                    """
                    UPDATE document_chunks
                    SET embedding_vec = CAST(:v AS vector)
                    WHERE id = :id
                    """
                ),
                {
                    "v": _vec_literal(vector),
                    "id": row.id,
                },
            )

    return sd, len(chunks)



def _text_doc(text_: str) -> ExtractedDocument:
    return ExtractedDocument(text_, None, None, "catalogue_text")


def index_scheme_catalogue(db: Session, scheme: Scheme, embedder: Embedder) -> int:
    """Index the catalogue text already stored for a scheme (each field separately, attached to its portal source).
    Catalogue text keeps the source's CURRENT verification status; for imported records that is `candidate`."""
    sources = list(scheme.sources)
    if not sources:
        return 0
    src = next((s for s in sources if s.source_type.value == "myscheme_portal"), sources[0])
    total = 0
    for f in CATALOGUE_FIELDS:
        body = (getattr(scheme, f) or "").strip()
        if body:
            _, n = ingest_document(db, src, _text_doc(body), embedder, title=f"{scheme.name} ({f})", field=f,
                                   media_type="text/plain", collected_at=src.retrieved_at)
            total += n
    return total


def index_schemes(db: Session, embedder: Embedder, *, scheme_codes: Iterable[str] | None = None,
                  limit: int | None = None, batch: int = 50) -> dict:
    q = select(Scheme).order_by(Scheme.scheme_code)
    if scheme_codes:
        q = q.where(Scheme.scheme_code.in_(list(scheme_codes)))
    if limit:
        q = q.limit(limit)
    schemes, chunks, done = list(db.scalars(q)), 0, 0
    for s in schemes:
        chunks += index_scheme_catalogue(db, s, embedder)
        done += 1
        if done % batch == 0:
            db.commit()
    db.commit()
    return {"schemes_processed": done, "chunks_created": chunks, "embedding_model": embedder.name}



def has_indexed_chunks(
    db: Session,
    embedder: Embedder,
    *,
    scheme_code: str | None = None,
    verified_only: bool = False,
) -> bool:
    """
    Distinguish a genuinely empty scope from a scope whose source documents
    exist but have no safe, usable indexed chunks.
    """
    where = ["c.embedding_model = :m"]
    params = {"m": embedder.name}

    if scheme_code:
        where.append("sc.scheme_code = :code")
        params["code"] = scheme_code

    if verified_only:
        where.append("s.verification_status IN ('verified', 'approved')")

    indexed = db.execute(
        text(
            "SELECT 1 "
            "FROM document_chunks c "
            "JOIN schemes sc ON sc.id = c.scheme_id "
            "LEFT JOIN scheme_sources s ON s.id = c.source_id "
            "WHERE " + " AND ".join(where) +
            " LIMIT 1"
        ),
        params,
    ).first()

    if indexed is not None:
        return True

    # A source document may exist even when ingestion rejected all its
    # contents, for example because the complete document contained
    # prompt-injection instructions.
    source_where = []
    source_params = {}

    if scheme_code:
        source_where.append("sc.scheme_code = :code")
        source_params["code"] = scheme_code

    if verified_only:
        source_where.append(
            "s.verification_status IN ('verified', 'approved')"
        )

    source_sql = (
        "SELECT 1 "
        "FROM source_documents d "
        "JOIN scheme_sources s ON s.id = d.source_id "
        "JOIN schemes sc ON sc.id = s.scheme_id "
    )

    if source_where:
        source_sql += "WHERE " + " AND ".join(source_where) + " "

    source_sql += "LIMIT 1"

    return db.execute(text(source_sql), source_params).first() is not None



@dataclass
class Passage:
    chunk_id: str
    score: float
    content: str
    scheme_code: str
    scheme_name: str
    source_id: str | None
    source_url: str | None
    source_type: str | None
    verification_status: str | None
    collected_at: str | None
    document_title: str
    field: str
    page_start: int | None
    page_end: int | None
    char_start: int
    char_end: int

    @property
    def verified(self) -> bool:
        return self.verification_status in VERIFIED

    def to_citation(self, n: int, snippet_chars: int = 300, query: str | None = None) -> dict:
        """Return provenance plus a query-focused evidence excerpt (not an arbitrary chunk prefix)."""
        snippet = _focused_citation_snippet(self.content, query, snippet_chars) if query else (
            self.content[:snippet_chars] + ("…" if len(self.content) > snippet_chars else "")
        )
        d = self.__dict__.copy()
        d.update({"n": n, "snippet": snippet})
        d.pop("content")
        d["score"] = round(self.score, 4)
        return d


def _focused_citation_snippet(content: str, query: str | None, limit: int) -> str:
    """Select the sentence with the strongest lexical match to the question for visible citations."""
    if not content:
        return ""
    from app.retrieval.embeddings import tokenize

    q_terms = set(tokenize(query or ""))
    aliases = {
        "compulsory": {"mandatory", "required"}, "mandatory": {"compulsory", "required"},
        "required": {"mandatory", "compulsory"}, "joining": {"enrolment", "enrollment", "join"},
        "enrolment": {"joining", "enrollment", "join"}, "enrollment": {"joining", "enrolment", "join"},
        "later": {"due", "course", "subsequently"}, "submitted": {"submit", "furnished", "provided"},
        "documents": {"document", "proof", "papers"}, "procedure": {"process", "approach", "apply"},
    }
    for term in tuple(q_terms):
        q_terms.update(aliases.get(term, set()))
    q_terms -= {"according", "faq", "pfrda", "apy", "explain", "whether", "please", "tell", "show"}
    sentences = [part.strip() for part in re.split(r"(?<![Rr][Ss]\.)(?<=[.!?])\s+|\n+", content) if part.strip()]
    if not sentences:
        sentences = [content.strip()]
    ranked = []
    for i, sentence in enumerate(sentences):
        terms = set(tokenize(sentence))
        score = len(q_terms & terms)
        if re.search(r"\b(?:mandatory|compulsory|required|not mandatory|not compulsory)\b", sentence, re.IGNORECASE) and q_terms & {"mandatory", "compulsory", "required"}:
            score += 2
        ranked.append((score, i, sentence))
    best_score, best_index, best = max(ranked, default=(0, 0, content), key=lambda item: (item[0], -item[1]))
    # Include an adjacent relevant sentence when it adds context (e.g. the FAQ's separate
    # later-submission sentence) and fits in the visible excerpt.
    selected = [(best_index, best)]
    used_chars = len(best)
    for neighbour_index in (best_index + 1, best_index - 1):
        if 0 <= neighbour_index < len(ranked):
            neighbour_score, _, neighbour = ranked[neighbour_index]
            if neighbour_score > 0 and used_chars + len(neighbour) + 1 <= limit:
                selected.append((neighbour_index, neighbour))
                used_chars += len(neighbour) + 1
    selected.sort(key=lambda item: item[0])
    best = " ".join(sentence for _, sentence in selected)
    first_index, last_index = selected[0][0], selected[-1][0]
    if len(best) <= limit:
        prefix = "…" if first_index > 0 else ""
        suffix = "…" if last_index < len(sentences) - 1 else ""
        return f"{prefix}{best}{suffix}"
    # Long sentence: centre the excerpt around its first matching token.
    tokens = list(tokenize(query or ""))
    pos = -1
    low = best.casefold()
    for term in tokens:
        pos = low.find(term.casefold())
        if pos >= 0:
            break
    start = max(0, pos - max(30, limit // 3)) if pos >= 0 else 0
    start = min(start, max(0, len(best) - limit))
    excerpt = best[start:start + limit]
    return ("…" if start else "") + excerpt + ("…" if start + limit < len(best) else "")


def retrieve(
    db: Session,
    query: str,
    embedder: Embedder,
    *,
    k: int = 5,
    scheme_code: str | None = None,
    verified_only: bool = False,
    min_score: float = 0.0,
    min_overlap: float = 0.5,
    allow_unmatched_lexical: bool = False,
) -> list[Passage]:
    """Return the most relevant passages with provenance.

    Lexical embeddings are only a candidate-ranking aid. For them, the final relevance gate
    compares query terms against *chunk content only* (never the scheme name): including the
    scheme name here allowed every chunk belonging to a named scheme to look relevant even when
    its paragraph did not answer the citizen's question. Scheme-name terms are removed from the
    content query before applying the overlap threshold. Neural embedders use the configured
    cosine threshold instead.
    """
    if not query.strip():
        return []
    qv = embedder.embed([query])[0]
    lexical = bool(getattr(embedder, "lexical", False))
    if lexical and not allow_unmatched_lexical and not _retrieval_concepts(query):
        return []
    # Search a wider candidate set before applying the stricter content-only gate.
    fetch = max(k * 20, 100) if lexical else k

    params: dict = {"m": embedder.name, "k": fetch}

    where = [
        "c.embedding_model = :m",
        """
        NOT EXISTS (
            SELECT 1
            FROM source_documents newer_sd
            JOIN document_chunks newer_c
                ON newer_c.document_id = newer_sd.id
            WHERE newer_sd.source_id = sd.source_id
              AND newer_c.field = c.field
              AND newer_c.embedding_model = c.embedding_model
              AND (
                  newer_sd.created_at > sd.created_at
                  OR (
                      newer_sd.created_at = sd.created_at
                      AND newer_sd.id > sd.id
                  )
              )
        )
        """
    ]

    if scheme_code:
        where.append("sc.scheme_code = :code")
        params["code"] = scheme_code

    if verified_only:
        where.append("s.verification_status IN ('verified','approved')")

    base = (
        "FROM document_chunks c "
        "JOIN schemes sc ON sc.id = c.scheme_id "
        "LEFT JOIN scheme_sources s ON s.id = c.source_id "
        "JOIN source_documents sd ON sd.id = c.document_id "
        "WHERE " + " AND ".join(where)
    )

    scored: list[tuple[uuid.UUID, float]]
    if pgvector_available(db):
        params["q"] = _vec_literal(qv)
        rows = db.execute(text(f"SELECT c.id, 1 - (c.embedding_vec <=> CAST(:q AS vector)) AS score {base} "
                               "AND c.embedding_vec IS NOT NULL ORDER BY c.embedding_vec <=> CAST(:q AS vector) LIMIT :k"), params)
        scored = [(r.id, float(r.score)) for r in rows]
    else:
        rows = db.execute(text(f"SELECT c.id, c.embedding {base} AND c.embedding IS NOT NULL"), params)
        scored = sorted(((r.id, cosine(qv, r.embedding)) for r in rows), key=lambda t: -t[1])[:fetch]
    if not lexical:  # for lexical embedders the exact-term gate below is the relevance criterion (raw cosine is uncalibrated)
        scored = [(i, s) for i, s in scored if s >= min_score]
    if not scored:
        return []
    ids = [i for i, _ in scored]
    chunks = {c.id: c for c in db.scalars(select(DocumentChunk).where(DocumentChunk.id.in_(ids)))}
    candidate_document_ids = {c.document_id for c in chunks.values()}
    docs = {d.id: d for d in db.scalars(select(SourceDocument).where(SourceDocument.id.in_(candidate_document_ids)))}

    # Safety is a property of the complete source document, not of an individual
    # retrieval chunk. A malicious instruction may be placed in a later chunk while
    # an earlier, harmless-looking chunk from the same document is selected.
    # Reassemble every candidate document from its persisted chunks before allowing
    # any of its chunks into the evidence set. Separate SourceDocument records remain
    # independent, so a clean benefits document is not discarded with a tainted
    # documents_text record from the same scheme/source.
    from app.chat.guards import looks_like_injection

    sibling_chunks = list(db.scalars(
        select(DocumentChunk)
        .where(DocumentChunk.document_id.in_(candidate_document_ids))
        .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
    )) if candidate_document_ids else []
    chunks_by_document: dict[uuid.UUID, list[DocumentChunk]] = {}
    for sibling in sibling_chunks:
        chunks_by_document.setdefault(sibling.document_id, []).append(sibling)
    unsafe_document_ids: set[uuid.UUID] = set()
    for document_id, rows_for_document in chunks_by_document.items():
        complete_text = " ".join((row.content or "") for row in rows_for_document)
        if not complete_text.strip() or looks_like_injection(complete_text):
            unsafe_document_ids.add(document_id)

    schemes = {s.id: s for s in db.scalars(select(Scheme).where(Scheme.id.in_({c.scheme_id for c in chunks.values()})))}
    sources = {s.id: s for s in db.scalars(select(SchemeSource).where(SchemeSource.id.in_({c.source_id for c in chunks.values() if c.source_id})))}
    ranked: list[tuple[int, float, Passage]] = []
    for cid, score in scored:
        c = chunks[cid]
        if c.document_id in unsafe_document_ids:
            continue
        sch, src, doc = schemes[c.scheme_id], sources.get(c.source_id), docs[c.document_id]
        if lexical and not allow_unmatched_lexical:
            # Ordinary retrieval must still demonstrate content-level relevance.
            matched, need = _lexical_overlap(
                query,
                c.content,
                scheme_name=sch.name,
                min_overlap=min_overlap,
            )
            if matched < need:
                continue
            relevance = matched
        else:
            relevance = 0
        passage = Passage(
            chunk_id=str(c.id), score=score, content=c.content, scheme_code=sch.scheme_code, scheme_name=sch.name,
            source_id=str(src.id) if src else None, source_url=src.url if src else None,
            source_type=src.source_type.value if src else None,
            verification_status=src.verification_status.value if src else None,   # LIVE status, not a snapshot
            collected_at=doc.collected_at.astimezone(timezone.utc).isoformat() if doc.collected_at else None, document_title=doc.title,
            field=c.field, page_start=c.page_start, page_end=c.page_end, char_start=c.char_start, char_end=c.char_end)
        ranked.append((relevance, score, passage))

    if lexical:
        # Exact content-term coverage is primary; hashing cosine only breaks ties.
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    else:
        ranked.sort(key=lambda item: item[1], reverse=True)
    return [item[2] for item in ranked[:k]]
