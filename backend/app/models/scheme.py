import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import DataOrigin, GovernmentLevel, ReviewStatus, SourceType
from app.database.base import Base, created_at_col, enum_col, uuid_pk


class Scheme(Base):
    __tablename__ = "schemes"
    __table_args__ = (
        Index("ix_schemes_level_status", "government_level", "review_status"),
        Index("ix_schemes_categories_gin", "categories", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    scheme_code: Mapped[str] = mapped_column(String(160), unique=True, index=True)  # stable ID
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    name: Mapped[str] = mapped_column(Text)
    government_level: Mapped[GovernmentLevel] = mapped_column(enum_col(GovernmentLevel))
    state: Mapped[str | None] = mapped_column(String(100))  # NULL when not (yet) identified
    category: Mapped[str] = mapped_column(String(120), index=True)  # primary category
    categories: Mapped[list] = mapped_column(JSONB, default=list)
    applicability: Mapped[str] = mapped_column(Text)
    details: Mapped[str | None] = mapped_column(Text)
    benefits: Mapped[str | None] = mapped_column(Text)
    eligibility_text: Mapped[str | None] = mapped_column(Text)  # unstructured; NOT a rule
    application_process: Mapped[str | None] = mapped_column(Text)
    documents_text: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    data_origin: Mapped[DataOrigin] = mapped_column(enum_col(DataOrigin), index=True)
    review_status: Mapped[ReviewStatus] = mapped_column(enum_col(ReviewStatus), index=True,
                                                        default=ReviewStatus.CANDIDATE)
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())

    sources: Mapped[list["SchemeSource"]] = relationship(back_populates="scheme", cascade="all, delete-orphan",
                                                         passive_deletes=True)
    rules: Mapped[list["EligibilityRule"]] = relationship(  # noqa: F821
        back_populates="scheme", order_by="EligibilityRule.version", passive_deletes=True)  # DB ON DELETE CASCADE


class SchemeSource(Base):
    __tablename__ = "scheme_sources"
    __table_args__ = (Index("ix_scheme_sources_scheme_url", "scheme_id", "url", unique=True),)

    id: Mapped[uuid.UUID] = uuid_pk()
    scheme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schemes.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(Text)
    source_type: Mapped[SourceType] = mapped_column(enum_col(SourceType))
    verification_status: Mapped[ReviewStatus] = mapped_column(enum_col(ReviewStatus),
                                                              default=ReviewStatus.CANDIDATE)
    supporting_passage: Mapped[str | None] = mapped_column(Text)
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_col()

    scheme: Mapped[Scheme] = relationship(back_populates="sources")


class SourceDocument(Base):
    """A document (or catalogue text) belonging to one source. Chunks inherit its provenance.

    ``collected_at`` is the date the document was collected from the source; NULL means *unknown* (never guessed).
    Indexing a document never changes any verification status or rule.
    """

    __tablename__ = "source_documents"
    __table_args__ = (UniqueConstraint("source_id", "sha256"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scheme_sources.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(String(100))
    sha256: Mapped[str] = mapped_column(String(64))
    page_count: Mapped[int | None] = mapped_column(Integer)
    char_count: Mapped[int] = mapped_column(Integer)
    extraction_method: Mapped[str] = mapped_column(String(50))
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at_col()


class DocumentChunk(Base):
    """Indexed passage with full provenance. ``embedding`` (JSONB) is always stored; when the pgvector extension is
    installed the migration also adds ``embedding_vec vector(384)`` (managed with raw SQL, not mapped here)."""

    __tablename__ = "document_chunks"
    __table_args__ = (Index("uq_document_chunks_document_chunk", "document_id", "chunk_index", unique=True),)

    id: Mapped[uuid.UUID] = uuid_pk()
    scheme_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schemes.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scheme_sources.id", ondelete="SET NULL"))
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_documents.id", ondelete="CASCADE"), index=True)
    chunk_index: Mapped[int]
    field: Mapped[str] = mapped_column(String(40), default="document")   # e.g. eligibility_text, benefits, document
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    page_start: Mapped[int | None] = mapped_column(Integer)
    page_end: Mapped[int | None] = mapped_column(Integer)
    char_start: Mapped[int] = mapped_column(Integer, default=0)
    char_end: Mapped[int] = mapped_column(Integer, default=0)
    embedding: Mapped[list[float] | None] = mapped_column(JSONB)
    embedding_model: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = created_at_col()
