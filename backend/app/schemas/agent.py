import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator


class StructuredEventIn(BaseModel):
    event_type: str | None = Field(default=None, max_length=100)
    changes: dict[str, dict[str, Any]] = Field(min_length=1, max_length=20)
    note: str | None = Field(default=None, max_length=1000)


class AgentEventPayload(BaseModel):
    """Exactly one of `text` (needs a local model) or `structured` (works without any model)."""
    text: str | None = Field(default=None, max_length=2000)
    structured: StructuredEventIn | None = None
    effective_at: datetime | None = None
    confirm: bool = False          # structured requests only; natural-language proposals always need a separate confirmation
    ignore_unsupported: bool = False

    @model_validator(mode="after")
    def _one_input(self):
        has_text = bool(self.text and self.text.strip())
        if has_text == (self.structured is not None):
            raise ValueError("provide exactly one of 'text' or 'structured'")
        if self.confirm and has_text:
            raise ValueError("'confirm' is only allowed for structured events; confirm natural-language proposals in a separate step")
        return self


class AgentEventIn(AgentEventPayload):
    citizen_id: uuid.UUID


class AgentMeEventIn(AgentEventPayload):
    """The server resolves the signed-in citizen; callers cannot select a profile."""


class ClarifyIn(BaseModel):
    text: str | None = Field(default=None, max_length=2000)
    effective_at: datetime | None = None
    ignore_unsupported: bool = False
    structured: StructuredEventIn | None = None

    @model_validator(mode="after")
    def _something(self):
        if not ((self.text and self.text.strip()) or self.effective_at or self.ignore_unsupported or self.structured):
            raise ValueError("provide at least one of text, effective_at, ignore_unsupported, structured")
        return self


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    scheme_code: str | None = Field(default=None, max_length=160)
    verified_only: bool = False


class IndexIn(BaseModel):
    scheme_codes: list[str] | None = Field(default=None, max_length=500)
    limit: int | None = Field(default=None, ge=1, le=500)


class DocumentIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    media_type: str | None = Field(default=None, max_length=100)
    text: str | None = Field(default=None, max_length=2_000_000)
    content_base64: str | None = Field(default=None, max_length=8_000_000)
    collected_at: datetime | None = None

    @model_validator(mode="after")
    def _one_body(self):
        if (self.text is None) == (self.content_base64 is None):
            raise ValueError("provide exactly one of 'text' or 'content_base64'")
        return self
