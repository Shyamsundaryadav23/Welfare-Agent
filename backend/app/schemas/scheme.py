import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import (
    DataOrigin, GovernmentLevel, ReviewStatus, SourceType,
)


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    url: str
    source_type: SourceType
    verification_status: ReviewStatus
    supporting_passage: str | None
    retrieved_at: datetime | None


class SchemeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    scheme_code: str
    name: str
    government_level: GovernmentLevel
    state: str | None
    category: str
    categories: list[str]
    applicability: str
    tags: list[str]
    data_origin: DataOrigin
    review_status: ReviewStatus


class RuleOut(BaseModel):
    rule_id: str
    version: int
    status: ReviewStatus
    effective_from: datetime | None
    effective_to: datetime | None
    root: dict  # nested group/condition tree; operators are stored values, never assumed


class SchemeDetail(SchemeSummary):
    details: str | None
    benefits: str | None
    eligibility_text: str | None
    application_process: str | None
    documents_text: str | None
    review_note: str | None
    reviewed_at: datetime | None
    sources: list[SourceOut]
    rules: list[RuleOut]


class SchemeStats(BaseModel):
    total: int
    by_review_status: dict[str, int]
    by_level: dict[str, int]
    by_data_origin: dict[str, int]
    by_category: dict[str, int]
    structured_rule_count: int


class ReviewStatusUpdate(BaseModel):
    status: ReviewStatus
    note: str | None = Field(default=None, max_length=2000)


class SourceVerificationUpdate(BaseModel):
    verification_status: ReviewStatus
    supporting_passage: str | None = Field(default=None, max_length=20000)
