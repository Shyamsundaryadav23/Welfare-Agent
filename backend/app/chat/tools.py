"""Least-privilege backend tools for the chatbot. The LLM never runs SQL, code or arbitrary requests; it can only cause one of
these named, schema-validated operations. Identity ALWAYS comes from the authenticated session (ToolContext.user), never from
tool arguments (argument models forbid extra fields such as citizen_id / user_id). No tool creates or edits rules, changes
source verification, or writes a profile change: `prepare_change_proposal` only starts the existing temporal workflow, which
stops at a proposal that requires the citizen's explicit confirmation."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import workflow as wf
from app.core.attributes import ATTRIBUTES
from app.core.config import Settings
from app.core.enums import DataOrigin, Role
from app.models import Citizen, EligibilityTransition, Scheme, User
from app.schemas.engine import EligibilityChatIn
from app.services import dependency_service as deps_svc
from app.services import state_service as states


class ToolError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, detail: dict | None = None):
        super().__init__(message)
        self.code, self.message, self.status, self.detail = code, message, status, detail or {}


@dataclass
class ToolContext:
    db: Session
    user: User
    settings: Settings
    llm: Any = None
    embedder: Any = None
    _citizen: Citizen | None = field(default=None, repr=False)
    _citizen_loaded: bool = field(default=False, repr=False)

    @property
    def citizen(self) -> Citizen | None:
        if not self._citizen_loaded:
            self._citizen = (self.db.scalar(select(Citizen).where(Citizen.user_id == self.user.id))
                             if self.user.role is Role.CITIZEN else None)
            self._citizen_loaded = True
        return self._citizen

    def require_citizen(self) -> Citizen:
        if self.user.role is not Role.CITIZEN:
            raise ToolError("FORBIDDEN", "Only citizens can use personal tools", 403)
        if self.citizen is None:
            raise ToolError("NO_PROFILE", "No citizen profile is linked to this account", 404)
        return self.citizen


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NoArgs(_Args):
    pass


class SearchArgs(_Args):
    query: str = Field(min_length=2, max_length=100)
    limit: int = Field(default=5, ge=1, le=10)


class SchemeArgs(_Args):
    scheme_code: str = Field(min_length=1, max_length=160)


class AssessArgs(_Args):
    answers: dict[str, Any] = Field(default_factory=dict, max_length=20)


class CompareArgs(_Args):
    scheme_codes: list[str] = Field(min_length=2, max_length=3)


class AffectedArgs(_Args):
    attributes: list[str] = Field(min_length=1, max_length=10)


class ProposalArgs(_Args):
    text: str = Field(min_length=3, max_length=2000)
    effective_at: datetime | None = None


class HistoryArgs(_Args):
    scheme_code: str | None = Field(default=None, max_length=160)
    limit: int = Field(default=5, ge=1, le=20)


def visible_schemes(settings: Settings):
    """Synthetic fixtures are only visible in demo mode (mirrors /api/eligibility/me)."""
    return None if settings.demo_mode else Scheme.data_origin != DataOrigin.SYNTHETIC_FIXTURE


def _scheme(ctx: ToolContext, code: str) -> Scheme:
    q = select(Scheme).where(Scheme.scheme_code == code)
    flt = visible_schemes(ctx.settings)
    if flt is not None:
        q = q.where(flt)
    s = ctx.db.scalar(q)
    if s is None:
        raise ToolError("SCHEME_NOT_FOUND", "Scheme not found", 404)
    return s


# ---------------------------------------------------------------------------------------------- tools
def search_schemes(ctx: ToolContext, a: SearchArgs) -> dict:
    like = f"%{a.query.replace('%', '').replace('_', ' ')}%"
    q = select(Scheme).where(Scheme.name.ilike(like))
    flt = visible_schemes(ctx.settings)
    if flt is not None:
        q = q.where(flt)
    rows = ctx.db.scalars(q.order_by(Scheme.name).limit(a.limit))
    return {"schemes": [{"scheme_code": s.scheme_code, "name": s.name, "category": s.category, "review_status": s.review_status.value} for s in rows]}


def get_scheme_details(ctx: ToolContext, a: SchemeArgs) -> dict:
    s = _scheme(ctx, a.scheme_code)
    cut = lambda v: (v or "")[:600]  # noqa: E731
    return {"scheme_code": s.scheme_code, "name": s.name, "category": s.category, "review_status": s.review_status.value,
            "benefits": cut(s.benefits), "eligibility_text": cut(s.eligibility_text), "documents_text": cut(s.documents_text),
            "application_process": cut(s.application_process),
            "sources": [{"url": x.url, "verification_status": x.verification_status.value} for x in s.sources],
            "note": "Catalogue text is not a rule; eligibility is decided only by the rule engine."}


def get_citizen_profile(ctx: ToolContext, a: NoArgs) -> dict:
    """Permitted fields only: the current state attributes. No email, name, ids or credentials."""
    c = ctx.require_citizen()
    st = states.get_current_state(ctx.db, c.id)
    if st is None:
        raise ToolError("NO_STATE", "Profile has no recorded state", 409)
    return {"state_version": st.version, "attributes": dict(st.attributes)}


def request_eligibility_assessment(ctx: ToolContext, a: AssessArgs) -> dict:
    """Runs the EXISTING deterministic endpoint logic (same code path as POST /api/eligibility/me). Temporary answers are not saved."""
    ctx.require_citizen()
    from app.api.engine_routes import eligibility_chat
    try:
        return eligibility_chat(EligibilityChatIn(question="chat eligibility check", answers=a.answers), user=ctx.user, db=ctx.db)
    except HTTPException as e:
        d = e.detail if isinstance(e.detail, dict) else {"message": str(e.detail)}
        raise ToolError(d.get("code", "ASSESSMENT_FAILED"), d.get("message", "Assessment failed"), e.status_code, d) from e


def explain_assessment(ctx: ToolContext, a: SchemeArgs) -> dict:
    res = request_eligibility_assessment(ctx, AssessArgs())
    hit = next((r for r in res["results"] if r["scheme_code"] == a.scheme_code), None)
    if hit is None:
        raise ToolError("SCHEME_NOT_ASSESSED", "That scheme has no structured rule to evaluate", 404)
    return {"scheme": hit, "state_version": res["state_version"]}


def identify_missing_attributes(ctx: ToolContext, a: NoArgs) -> dict:
    res = request_eligibility_assessment(ctx, AssessArgs())
    return {"missing": res["questions"]}


def compare_schemes(ctx: ToolContext, a: CompareArgs) -> dict:
    return {"schemes": [get_scheme_details(ctx, SchemeArgs(scheme_code=c)) for c in dict.fromkeys(a.scheme_codes)]}


def identify_affected_schemes(ctx: ToolContext, a: AffectedArgs) -> dict:
    bad = [x for x in a.attributes if x not in ATTRIBUTES]
    if bad:
        raise ToolError("UNKNOWN_ATTRIBUTE", f"Unsupported attribute(s): {', '.join(bad)}", 422)
    out = {x: [{"scheme_code": d.scheme_code, "scheme_name": d.scheme_name} for d in deps_svc.get_dependencies(ctx.db, x)] for x in a.attributes}
    return {"affected": out, "note": "Based on approved dependency records only; absence does not prove a scheme is unaffected."}


def prepare_change_proposal(ctx: ToolContext, a: ProposalArgs) -> dict:
    """Starts the existing workflow in natural-language mode. It can only reach 'awaiting_confirmation' / clarification:
    a natural-language proposal can never be confirmed in the same call (the workflow itself enforces this)."""
    c = ctx.require_citizen()
    return wf.start_intake(wf.Deps(db=ctx.db, user_id=ctx.user.id, llm=ctx.llm, embedder=ctx.embedder), c.id, mode="natural_language",
                           text=a.text, effective_at=a.effective_at)


def get_assessment_history(ctx: ToolContext, a: HistoryArgs) -> dict:
    c = ctx.require_citizen()
    q = select(EligibilityTransition, Scheme).join(Scheme, Scheme.id == EligibilityTransition.scheme_id).where(EligibilityTransition.citizen_id == c.id)
    if a.scheme_code:
        q = q.where(Scheme.scheme_code == a.scheme_code)
    rows = ctx.db.execute(q.order_by(EligibilityTransition.detected_at.desc()).limit(a.limit)).all()
    return {"transitions": [{"scheme_code": s.scheme_code, "scheme_name": s.name, "from": t.from_result.value if t.from_result else None,
                             "to": t.to_result.value, "type": t.transition_type.value, "detected_at": t.detected_at.isoformat()} for t, s in rows]}


@dataclass(frozen=True)
class Tool:
    name: str
    args: type[_Args]
    fn: Callable[[ToolContext, Any], dict]
    personal: bool            # needs the authenticated citizen's profile


REGISTRY: dict[str, Tool] = {t.name: t for t in (
    Tool("search_schemes", SearchArgs, search_schemes, False),
    Tool("get_scheme_details", SchemeArgs, get_scheme_details, False),
    Tool("get_citizen_profile", NoArgs, get_citizen_profile, True),
    Tool("request_eligibility_assessment", AssessArgs, request_eligibility_assessment, True),
    Tool("explain_assessment", SchemeArgs, explain_assessment, True),
    Tool("identify_missing_attributes", NoArgs, identify_missing_attributes, True),
    Tool("compare_schemes", CompareArgs, compare_schemes, False),
    Tool("identify_affected_schemes", AffectedArgs, identify_affected_schemes, False),
    Tool("prepare_change_proposal", ProposalArgs, prepare_change_proposal, True),
    Tool("get_assessment_history", HistoryArgs, get_assessment_history, True),
)}


def dispatch(ctx: ToolContext, name: str, raw_args: dict | None = None) -> dict:
    """The only entry point. Unknown tool, invalid arguments or missing authorisation -> ToolError, never a silent default."""
    tool = REGISTRY.get(name)
    if tool is None:
        raise ToolError("UNKNOWN_TOOL", f"Unknown tool '{name}'", 404)
    try:
        args = tool.args.model_validate(raw_args or {})
    except ValidationError as e:
        raise ToolError("INVALID_ARGUMENTS", "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3]), 422) from e
    if tool.personal:
        ctx.require_citizen()
    return tool.fn(ctx, args)
