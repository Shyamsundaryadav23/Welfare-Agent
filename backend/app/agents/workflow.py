"""LangGraph orchestration of the event workflow.

START -> receive_event -> interpret_event -> validate_proposal -> (clarification | invalid | request_confirmation)
      -> [confirmation] -> load_t1 -> commit_event -> identify_changes -> retrieve_dependencies -> select_schemes
      -> evaluate_states -> detect_transitions -> generate_explanations -> persist_trace -> END

Design rules
* Only `interpret_event` may call the LLM (natural-language mode). Everything else is ordinary deterministic Python.
* T2 (the new immutable state) can only be created by `commit_event`, which requires an explicit confirmation AND a still-valid
  proposal; two phases (intake / execute) are separated by a human confirmation step.
* Each node records an auditable step; failures take explicit branches and are persisted in the run's trace.
* No model reasoning or raw model output is stored - only validated structured inputs/outputs and deterministic decisions.
"""
from __future__ import annotations

import copy
import functools
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agents.interpretation import InterpretationFailed, interpret_text
from app.agents.llm import LLMClient, LLMUnavailable
from app.agents.nlp_utils import date_to_datetime, extract_explicit_dates
from app.agents.proposal import Clarification, ProposalBuild, build_proposal
from app.core.attributes import ATTRIBUTES
from app.core.enums import AgentRunStatus as RS
from app.core.enums import ProposalStatus
from app.engine.state_schema import EventData, Issue, compare_states, validate_value
from app.models import AgentRun, Citizen, CitizenEvent, CitizenState, EventProposal
from app.retrieval.embeddings import Embedder
from app.retrieval.store import retrieve
from app.services import state_service as states
from app.services.dependency_service import SchemeScope, get_dependencies
from app.services.temporal_pipeline import (
    evaluate_for_state, generate_explanations, persist_evaluations_and_transitions, select_schemes,
)

log = logging.getLogger("welfare.agent")

NODES = ["receive_event", "interpret_event", "validate_proposal", "request_clarification", "invalid_event", "model_unavailable",
         "request_confirmation", "load_t1", "commit_event", "identify_changes", "retrieve_dependencies", "select_schemes",
         "evaluate_states", "detect_transitions", "generate_explanations", "persist_trace", "fail"]


class WFState(TypedDict, total=False):
    phase: str            # intake | execute
    confirmed: bool
    outcome: str
    error: dict | None


class ConfirmationRequired(Exception):
    pass


@dataclass
class Deps:
    db: Session
    user_id: uuid.UUID
    llm: LLMClient | None = None
    embedder: Embedder | None = None
    scope: SchemeScope | None = None
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)  # noqa: E731


def _json(obj: Any) -> Any:
    return json.loads(json.dumps(obj, default=str))


class Trace:
    """Concise audit trail persisted on the AgentRun. Holds validated inputs/outputs and decisions only."""

    def __init__(self, data: dict | None = None, steps: list | None = None):
        self.data: dict = data or {
            "mode": None, "input": {"addenda": []}, "llm": {"used": False, "model": None, "attempts": 0, "status": "not_used"},
            "interpretation": None, "proposal": None, "clarifications": [], "validation": {"status": "pending", "issues": []},
            "confirmation": {"required": True, "status": "pending"}, "states": {"previous_version": None, "current_version": None},
            "event_id": None, "state_committed": False, "changed_attributes": [], "dependencies_found": {},
            "affected_schemes": [], "counts": {}, "coverage": None, "evaluations": [], "transitions": [], "evidence_refs": [],
            "warnings": [], "errors": [], "duration_ms": 0, "completion_status": "running"}
        self.steps: list[dict] = steps or []

    def warn(self, code: str, message: str, **extra) -> None:
        self.data["warnings"].append({"code": code, "message": message, **extra})


def _traced(name: str, persist: bool = False):
    """Record an auditable step. `persist=True` commits the run AFTER the step is recorded (used for nodes that end a phase)."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(self: "Workflow", state: WFState) -> dict:
            t0, started = time.perf_counter(), datetime.now(timezone.utc).isoformat()
            try:
                update = fn(self, state) or {}
                status = "ok"
            except Exception as exc:  # noqa: BLE001 - every failure takes an explicit branch
                update, status = {"error": self._classify(exc)}, "error"
            summary = update.pop("_summary", None)
            if update.get("error") and status == "ok":
                status = "error"
            self.trace.steps.append({"step": name, "at": started, "duration_ms": int((time.perf_counter() - t0) * 1000),
                                     "status": status, **({"summary": _json(summary)} if summary else {}),
                                     **({"error_code": update["error"]["code"]} if update.get("error") else {})})
            if persist and not update.get("error"):
                try:
                    self._save()
                except Exception as exc:  # noqa: BLE001 - e.g. database unavailable: take the failure branch
                    update = {"error": self._classify(exc)}
            return update
        return wrapper
    return deco


def _after(next_node: str):
    return lambda state: "fail" if state.get("error") else next_node


class Workflow:
    def __init__(self, deps: Deps, run: AgentRun, trace: Trace):
        self.deps, self.run, self.trace = deps, run, trace
        self.db = deps.db
        self.ctx: dict[str, Any] = {}
        self._t0 = time.perf_counter()
        self._timed = False

    # ------------------------------------------------------------------ persistence helpers
    def _save(self, commit: bool = True) -> None:
        self.run.steps = _json(self.trace.steps)
        self.run.result = _json(self.trace.data)
        if commit:
            self.db.commit()

    def _stop_timer(self) -> None:
        if not self._timed:
            self._timed = True
            ms = int((time.perf_counter() - self._t0) * 1000)
            self.trace.data["duration_ms"] += ms
            self.run.duration_ms = self.trace.data["duration_ms"]

    def _finish(self, status: RS, completion: str) -> None:
        self._stop_timer()
        self.run.status = status
        self.trace.data["completion_status"] = completion
        if status in (RS.SUCCEEDED, RS.FAILED, RS.INVALID, RS.REJECTED, RS.INTERPRETATION_UNAVAILABLE):
            self.run.finished_at = datetime.now(timezone.utc)
        self._save()

    def _classify(self, exc: Exception) -> dict:
        try:
            self.db.rollback()
        except Exception:  # noqa: BLE001
            log.exception("rollback failed")
        if isinstance(exc, LLMUnavailable):
            return {"code": "MODEL_UNAVAILABLE", "message": exc.message, "reason": exc.code}
        if isinstance(exc, ConfirmationRequired):
            return {"code": "CONFIRMATION_REQUIRED", "message": "The event has not been confirmed; no state was created."}
        if isinstance(exc, states.EventValidationError):
            return {"code": "INVALID_EVENT", "message": "Event validation failed", "issues": [i.to_dict() for i in exc.issues]}
        if isinstance(exc, states.StateConflictError):
            return {"code": exc.code, "message": exc.message}
        if isinstance(exc, SQLAlchemyError):
            log.exception("database failure in workflow")
            return {"code": "DATABASE_ERROR", "message": "A database error occurred; no partial result was committed for this step."}
        log.exception("unexpected workflow error")
        return {"code": "INTERNAL_ERROR", "message": "An unexpected error occurred."}

    # ------------------------------------------------------------------ intake phase
    @_traced("receive_event")
    def receive_event(self, state: WFState) -> dict:
        inp = self.trace.data["input"]
        if self.run.mode == "natural_language" and not (inp.get("text") or "").strip():
            raise states.StateConflictError("EMPTY_INPUT", "no text was provided")
        if self.run.mode == "structured" and not inp.get("structured"):
            raise states.StateConflictError("EMPTY_INPUT", "no structured event was provided")
        self.trace.data["mode"] = self.run.mode
        return {"_summary": {"mode": self.run.mode, "clarification_round": len(inp.get("addenda", []))}}

    @_traced("interpret_event")
    def interpret_event(self, state: WFState) -> dict:
        inp = self.trace.data["input"]
        eff = date_to_datetime_or_dt(inp.get("effective_at"))
        draft: dict[str, Any] = {"changes": [], "unsupported": [], "rejected": [], "ambiguities": [], "date_problem": None,
                                 "event_type_hint": None, "note": None, "structured_issues": [], "forced": None}
        if self.run.mode == "structured":
            payload = inp["structured"]
            draft["event_type_hint"], draft["note"] = payload.get("event_type"), payload.get("note")
            eff = eff or date_to_datetime_or_dt(payload.get("effective_at"))
            from app.agents.interpretation import DraftChange
            for attr, ch in (payload.get("changes") or {}).items():
                if attr not in ATTRIBUTES:
                    draft["structured_issues"].append(Issue("UNSUPPORTED_ATTRIBUTE", f"'{attr}' is not a supported attribute", attr))
                    continue
                if not isinstance(ch, dict) or "new" not in ch or set(ch) - {"new", "old"}:
                    draft["structured_issues"].append(Issue("INVALID_CHANGE", f"{attr}: change must be {{'new': value, 'old': value?}}", attr))
                    continue
                if ch["new"] is not None:
                    draft["structured_issues"] += validate_value(attr, ch["new"])
                draft["changes"].append(DraftChange(attr, ch["new"], ch.get("old"), ""))
            self.trace.data["llm"] = {"used": False, "model": None, "attempts": 0, "status": "not_used"}
            summary = {"path": "structured (no language model)", "changes": len(draft["changes"])}
        else:
            text = "\n".join([inp["text"], *inp.get("addenda", [])])
            if self.deps.llm is None:
                raise LLMUnavailable("DISABLED", "Natural-language interpretation is disabled on this server. Submit a structured event instead.")
            self.run.llm_used = True
            self.run.model_name = getattr(self.deps.llm, "model", None)
            try:
                interp = interpret_text(self.deps.llm, text)
            except InterpretationFailed as e:
                self.trace.data["llm"] = {"used": True, "model": self.run.model_name, "attempts": 2, "status": "invalid_output"}
                draft["forced"] = Clarification("INTERPRETATION_FAILED", "I could not reliably understand that message. Please rephrase it, "
                                                "or use the structured form to enter the change directly.").to_dict()
                self.trace.warn("INTERPRETATION_FAILED", str(e)[:200])
                summary = {"path": "natural_language", "interpretation": "failed"}
            else:
                self.trace.data["llm"] = {"used": True, "model": interp.model, "attempts": interp.attempts, "status": "ok",
                                          "prompt_version": interp.prompt_version}
                self.trace.data["interpretation"] = interp.to_dict()
                draft.update(changes=interp.changes, unsupported=interp.unsupported, rejected=interp.rejected, ambiguities=interp.ambiguities)
                dates = extract_explicit_dates(text)
                if eff is None and len(dates) == 1:
                    eff = date_to_datetime(dates[0].value, now=self.deps.now())
                elif eff is None and len(dates) > 1:
                    listed = ", ".join(d.value.isoformat() for d in dates)
                    draft["date_problem"] = Clarification("AMBIGUOUS_EFFECTIVE_DATE", f"Your message contains several dates ({listed}). Which one is the effective date of this change?").to_dict()
                summary = {"path": "natural_language", "changes": len(interp.changes), "attempts": interp.attempts}
        self.ctx["draft"], self.ctx["effective_at"] = draft, eff
        return {"_summary": summary}

    @_traced("validate_proposal")
    def validate_proposal(self, state: WFState) -> dict:
        d, now = self.ctx["draft"], self.deps.now()
        current = states.get_current_state(self.db, self.run.citizen_id)
        build: ProposalBuild
        if d["structured_issues"]:
            build = ProposalBuild("invalid", issues=d["structured_issues"])
        else:
            dp = Clarification(**d["date_problem"]) if d["date_problem"] else None
            build = build_proposal(d["changes"], self.ctx["effective_at"], current, now=now, unsupported=d["unsupported"],
                                   ignore_unsupported=bool(self.trace.data["input"].get("ignore_unsupported")), rejected=d["rejected"],
                                   ambiguities=d["ambiguities"], date_problem=dp, event_type_hint=d["event_type_hint"], note=d["note"],
                                   structured=self.run.mode == "structured")
            if d["forced"] and build.status != "invalid":
                build.status = "needs_clarification"
                build.clarifications.insert(0, Clarification(**d["forced"]))
        self.ctx["build"] = build
        t = self.trace.data
        t["validation"] = {"status": build.status, "issues": [i.to_dict() for i in build.issues]}
        t["clarifications"] = [c.to_dict() for c in build.clarifications]
        t["states"]["previous_version"] = current.version if current else None
        t["proposal"] = {"summary": build.summary, "warnings": build.warnings, "confirmation_required": True,
                         **({"event_type": build.event.event_type, "effective_at": build.event.effective_at.isoformat(),
                             "changes": dict(build.event.changes)} if build.event else {})}
        for w in build.warnings:
            self.trace.warn("PROPOSAL_NOTE", w)
        return {"outcome": build.status, "_summary": {"status": build.status, "clarifications": len(build.clarifications), "issues": len(build.issues)}}

    @_traced("request_clarification", persist=True)
    def request_clarification(self, state: WFState) -> dict:
        self.trace.data["confirmation"] = {"required": True, "status": "not_requested"}
        self._stop_timer()
        self.run.status = RS.AWAITING_CLARIFICATION
        self._save()
        return {"outcome": "needs_clarification", "_summary": {"questions": len(self.trace.data["clarifications"])}}

    @_traced("invalid_event", persist=True)
    def invalid_event(self, state: WFState) -> dict:
        self._finish(RS.INVALID, "invalid_event")
        return {"outcome": "invalid", "_summary": {"issues": len(self.trace.data["validation"]["issues"])}}

    @_traced("model_unavailable", persist=True)
    def model_unavailable(self, state: WFState) -> dict:
        err = state["error"]
        self.trace.data["llm"] = {"used": False, "model": getattr(self.deps.llm, "model", None), "attempts": 0,
                                  "status": "unavailable", "reason": err.get("reason")}
        self.trace.data["errors"].append(err)
        self.trace.data["fallback"] = "submit the change as a structured event (no language model needed)"
        self._finish(RS.INTERPRETATION_UNAVAILABLE, "interpretation_unavailable")
        return {"error": None, "outcome": "interpretation_unavailable", "_summary": {"reason": err.get("reason")}}

    @_traced("request_confirmation", persist=True)
    def request_confirmation(self, state: WFState) -> dict:
        build: ProposalBuild = self.ctx["build"]
        proposal = states.propose_event(self.db, self.run.citizen_id, build.event, proposed_by=self.deps.user_id, now=self.deps.now())
        self.run.proposal_id = proposal.id
        self.trace.data["proposal"]["proposal_id"] = str(proposal.id)
        self._stop_timer()
        self.run.status = RS.AWAITING_CONFIRMATION
        if state.get("confirmed"):
            self.trace.data["confirmation"] = {"required": True, "status": "confirmed", "by": str(self.deps.user_id),
                                               "at": self.deps.now().isoformat(), "via": "structured request flag"}
        else:
            self.trace.data["confirmation"] = {"required": True, "status": "pending"}
        self._save()
        return {"outcome": "awaiting_confirmation", "_summary": {"proposal_id": str(proposal.id), "auto_confirmed": bool(state.get("confirmed"))}}

    # ------------------------------------------------------------------ execute phase (only after confirmation)
    @_traced("load_t1")
    def load_t1(self, state: WFState) -> dict:
        if not state.get("confirmed"):
            raise ConfirmationRequired()
        if self.run.proposal_id is None:
            raise states.StateConflictError("NO_PROPOSAL", "this run has no proposal to execute")
        self._t0, self._timed = time.perf_counter(), False
        self.run.status = RS.RUNNING
        proposal = self.db.get(EventProposal, self.run.proposal_id)
        t = self.trace.data
        if t.get("event_id"):                      # resume after a failure that happened AFTER the state was committed
            event = self.db.get(CitizenEvent, uuid.UUID(t["event_id"]))
            new = self.db.scalar(select(CitizenState).where(CitizenState.source_event_id == event.id))
            prev = self.db.scalar(select(CitizenState).where(CitizenState.citizen_id == new.citizen_id, CitizenState.version == new.version - 1))
            self.ctx.update(event=event, prev=prev, new=new, resumed=True, proposal=proposal)
            t["warnings"].append({"code": "RESUMED", "message": "Resumed after an earlier failure; the committed state was reused, not re-created."})
        else:
            prev = states.get_current_state(self.db, self.run.citizen_id)
            if proposal.status is not ProposalStatus.PROPOSED:
                raise states.StateConflictError("PROPOSAL_NOT_PENDING", f"proposal is already {proposal.status.value}")
            if prev is None or prev.version != proposal.base_state_version:
                raise states.StateConflictError("STALE_PROPOSAL", "the citizen's state changed after this proposal was made; propose the event again")
            self.ctx.update(prev=prev, proposal=proposal, resumed=False)
        t["states"]["previous_version"] = self.ctx["prev"].version
        return {"_summary": {"t1_version": self.ctx["prev"].version, "resumed": self.ctx["resumed"]}}

    @_traced("commit_event", persist=True)
    def commit_event(self, state: WFState) -> dict:
        if not state.get("confirmed"):                      # defence in depth: the guard does not rely on routing alone
            raise ConfirmationRequired()
        t = self.trace.data
        if not self.ctx["resumed"]:
            event, prev, new = states.create_new_state(self.db, self.ctx["proposal"], confirmed_by=self.deps.user_id, now=self.deps.now())
            self.ctx.update(event=event, prev=prev, new=new)
            t["event_id"], t["state_committed"] = str(event.id), True
            t["confirmation"] = {**t["confirmation"], "status": "confirmed", "by": t["confirmation"].get("by") or str(self.deps.user_id),
                                 "at": t["confirmation"].get("at") or self.deps.now().isoformat()}
        t["states"]["current_version"] = self.ctx["new"].version
        self._save()                                         # event + T2 are durable from here on
        return {"_summary": {"t2_version": self.ctx["new"].version, "event_id": t["event_id"]}}

    @_traced("identify_changes")
    def identify_changes(self, state: WFState) -> dict:
        diff = compare_states(self.ctx["prev"], self.ctx["new"])
        self.ctx["diff"] = diff
        self.trace.data["changed_attributes"] = diff.changed_attributes
        return {"_summary": {"changed": diff.changed_attributes}}

    @_traced("retrieve_dependencies")
    def retrieve_dependencies(self, state: WFState) -> dict:
        found: dict[str, list] = {}
        for a in self.ctx["diff"].changed_attributes:
            found[a] = [{"scheme_code": d.scheme_code, "type": d.dependency_type, "dependency_id": d.dependency_id}
                        for d in get_dependencies(self.db, a, scope=self.deps.scope)]
        self.trace.data["dependencies_found"] = found
        total = sum(len(v) for v in found.values())
        if total == 0:
            self.trace.warn("NO_DEPENDENCIES", "No approved dependency records link the changed attributes to any scheme; "
                            "no scheme was evaluated. This does not prove that no scheme is affected.")
        return {"outcome": "dependencies_found" if total else "no_dependencies", "_summary": {"records": total}}

    @_traced("select_schemes")
    def select_schemes(self, state: WFState) -> dict:
        affected, schemes = select_schemes(self.db, self.ctx["diff"].changed_attributes, self.deps.scope)
        self.ctx.update(affected=affected, schemes=schemes)
        t = self.trace.data
        t["affected_schemes"] = [{"scheme_code": s.scheme_code, "reasons": s.triggers} for s in affected.schemes]
        cov = affected.coverage.summary()
        t["coverage"] = cov
        t["counts"] = {"schemes_in_scope": cov["total_schemes"], "schemes_selected": len(affected.schemes)}
        if not affected.exhaustive:
            self.trace.warn("INCOMPLETE_DEPENDENCY_METADATA", "; ".join(cov["disclosures"]) or "dependency metadata is incomplete",
                            no_approved_rule=cov["no_approved_rule_count"], incomplete=cov["incomplete_count"])
        return {"outcome": "selected" if schemes else "none_selected", "_summary": {"selected": len(schemes), "exhaustive": affected.exhaustive}}

    @_traced("evaluate_states")
    def evaluate_states(self, state: WFState) -> dict:
        schemes, prev, new = self.ctx["schemes"], self.ctx["prev"], self.ctx["new"]
        now = self.deps.now()
        t1, t2 = evaluate_for_state(self.db, schemes, prev, now=now), evaluate_for_state(self.db, schemes, new, now=now)
        self.ctx.update(t1=t1, t2=t2)
        evs, unverified = [], []
        for s in schemes:
            a, b = t1[s.id], t2[s.id]
            evs.append({"scheme_code": s.scheme_code, "t1_status": a.status.value, "t2_status": b.status.value,
                        "t1_rule_version": a.rule_version, "t2_rule_version": b.rule_version, "rule_status": b.rule_status,
                        "authoritative": b.authoritative, "input_hash": b.input_hash,
                        "reason_codes": sorted({c["code"] for c in b.reason_codes})})
            if not b.authoritative:
                unverified.append(s.scheme_code)
        t = self.trace.data
        t["evaluations"] = evs
        t["counts"]["schemes_evaluated"] = len(schemes)
        if unverified:
            self.trace.warn("UNVERIFIED_OR_MISSING_RULES", "These schemes have no approved rule (or none at all), so their result is UNKNOWN "
                            "regardless of the underlying logic.", schemes=unverified)
        return {"_summary": {"evaluated": len(schemes), "non_authoritative": len(unverified)}}

    @_traced("detect_transitions")
    def detect_transitions(self, state: WFState) -> dict:
        trs = persist_evaluations_and_transitions(self.db, self._citizen(), self.ctx["event"], self.ctx["prev"], self.ctx["new"],
                                                  self.ctx["diff"], self.ctx["schemes"], self.ctx["t1"], self.ctx["t2"], self.run.id)
        self.ctx["transitions"] = trs
        by = {s.id: s.scheme_code for s in self.ctx["schemes"]}
        t = self.trace.data
        t["transitions"] = [{"scheme_code": by[x.scheme_id], "transition_type": x.transition_type.value,
                             "from": x.from_result.value if x.from_result else None, "to": x.to_result.value, "transition_id": str(x.id)} for x in trs]
        t["counts"]["status_changes"] = sum(1 for x in trs if x.from_result != x.to_result)
        return {"_summary": {"transitions": len(trs)}}

    @_traced("generate_explanations")
    def generate_explanations(self, state: WFState) -> dict:
        exps = generate_explanations(self.db, self.ctx["transitions"], self.ctx["schemes"], self.ctx["prev"], self.ctx["new"],
                                     self.ctx["diff"], self.ctx["t1"], self.ctx["t2"], extra_evidence=self._rag_evidence)
        self.ctx["explanations"] = exps
        by = {s.id: s.scheme_code for s in self.ctx["schemes"]}
        refs, tr_by_id = [], {x.id: x for x in self.ctx["transitions"]}
        for e in exps:
            code = by[tr_by_id[e.transition_id].scheme_id]
            for ev in e.evidence:
                refs.append({"scheme_code": code, "kind": ev.get("role", "supports_rule_condition"), "source_id": ev.get("source_id"),
                             "url": ev.get("url") or ev.get("source_url"), "verification_status": ev.get("verification_status"),
                             **({"chunk_id": ev["chunk_id"]} if ev.get("chunk_id") else {})})
        self.trace.data["evidence_refs"] = refs
        return {"_summary": {"explanations": len(exps), "evidence_refs": len(refs)}}

    def _rag_evidence(self, scheme, diff) -> list[dict]:
        """Retrieved context is attached as EVIDENCE only; it cannot change a status. Failures never break the workflow."""
        if self.deps.embedder is None:
            return []
        labels = " ".join(ATTRIBUTES[a]["label"] for a in diff.changed_attributes if a in ATTRIBUTES)
        try:
            with self.db.begin_nested():               # a failing query must not poison the surrounding transaction
                passages = retrieve(self.db, f"{scheme.name} {labels}", self.deps.embedder, k=2, scheme_code=scheme.scheme_code)
        except Exception as exc:  # noqa: BLE001
            self.trace.warn("RAG_EVIDENCE_UNAVAILABLE", f"evidence retrieval failed ({type(exc).__name__}); explanation unaffected")
            return []
        return [{"role": "retrieved_context", "chunk_id": p.chunk_id, "source_id": p.source_id, "url": p.source_url,
                 "verification_status": p.verification_status, "verified": p.verified, "scheme_code": p.scheme_code,
                 "snippet": p.content[:300], "note": "Retrieved text for context; it does not affect the eligibility result."} for p in passages]

    @_traced("persist_trace", persist=True)
    def persist_trace(self, state: WFState) -> dict:
        t = self.trace.data
        self.run.schemes_evaluated = t.get("counts", {}).get("schemes_evaluated", 0)
        self.run.transitions_detected = t.get("counts", {}).get("status_changes", 0)
        if not t["counts"]:
            t["counts"] = {"schemes_in_scope": None, "schemes_selected": 0, "schemes_evaluated": 0}
        self._finish(RS.SUCCEEDED, "completed_with_warnings" if t["warnings"] else "completed")
        return {"outcome": "succeeded", "_summary": {"warnings": len(t["warnings"]), "duration_ms": t["duration_ms"]}}

    @_traced("fail", persist=True)
    def fail(self, state: WFState) -> dict:
        err = state["error"]
        t = self.trace.data
        t["errors"].append(err)
        if err["code"] == "INVALID_EVENT":
            t["validation"] = {"status": "invalid", "issues": err.get("issues", [])}
        status = RS.INVALID if err["code"] == "INVALID_EVENT" and not t["state_committed"] else RS.FAILED
        self.run.error = f"{err['code']}: {err['message']}"[:2000]
        try:
            self._finish(status, "failed_after_commit" if t["state_committed"] else "failed")
        except Exception:  # noqa: BLE001 - e.g. the database is down: report without persisting
            self.db.rollback()
            log.exception("could not persist failed run")
            t["trace_persisted"] = False
        return {"outcome": "failed"}

    def _citizen(self) -> Citizen:
        return self.db.get(Citizen, self.run.citizen_id)

    # ------------------------------------------------------------------ graph
    def build(self):
        g = StateGraph(WFState)
        for name in NODES:
            g.add_node(name, getattr(self, name))
        g.add_conditional_edges(START, lambda s: s.get("phase", "intake"), {"intake": "receive_event", "execute": "load_t1"})
        g.add_conditional_edges("receive_event", _after("interpret_event"), {"fail": "fail", "interpret_event": "interpret_event"})
        g.add_conditional_edges("interpret_event", self._after_interpret,
                                {"fail": "fail", "model_unavailable": "model_unavailable", "validate_proposal": "validate_proposal"})
        g.add_conditional_edges("validate_proposal", self._after_validate, {
            "fail": "fail", "request_confirmation": "request_confirmation", "request_clarification": "request_clarification",
            "invalid_event": "invalid_event"})
        for terminal in ("request_clarification", "invalid_event", "model_unavailable"):
            g.add_conditional_edges(terminal, _after(END), {"fail": "fail", END: END})
        g.add_conditional_edges("request_confirmation", lambda s: "fail" if s.get("error") else ("load_t1" if s.get("confirmed") else END),
                                {"fail": "fail", "load_t1": "load_t1", END: END})
        g.add_conditional_edges("load_t1", _after("commit_event"), {"fail": "fail", "commit_event": "commit_event"})
        g.add_conditional_edges("commit_event", _after("identify_changes"), {"fail": "fail", "identify_changes": "identify_changes"})
        g.add_conditional_edges("identify_changes", _after("retrieve_dependencies"), {"fail": "fail", "retrieve_dependencies": "retrieve_dependencies"})
        g.add_conditional_edges("retrieve_dependencies", lambda s: "fail" if s.get("error") else ("persist_trace" if s.get("outcome") == "no_dependencies" else "select_schemes"),
                                {"fail": "fail", "persist_trace": "persist_trace", "select_schemes": "select_schemes"})
        g.add_conditional_edges("select_schemes", lambda s: "fail" if s.get("error") else ("persist_trace" if s.get("outcome") == "none_selected" else "evaluate_states"),
                                {"fail": "fail", "persist_trace": "persist_trace", "evaluate_states": "evaluate_states"})
        g.add_conditional_edges("evaluate_states", _after("detect_transitions"), {"fail": "fail", "detect_transitions": "detect_transitions"})
        g.add_conditional_edges("detect_transitions", _after("generate_explanations"), {"fail": "fail", "generate_explanations": "generate_explanations"})
        g.add_conditional_edges("generate_explanations", _after("persist_trace"), {"fail": "fail", "persist_trace": "persist_trace"})
        g.add_conditional_edges("persist_trace", _after(END), {"fail": "fail", END: END})
        g.add_edge("fail", END)
        return g.compile()

    @staticmethod
    def _after_interpret(state: WFState) -> str:
        err = state.get("error")
        if err:
            return "model_unavailable" if err["code"] == "MODEL_UNAVAILABLE" else "fail"
        return "validate_proposal"

    @staticmethod
    def _after_validate(state: WFState) -> str:
        if state.get("error"):
            return "fail"
        return {"ok": "request_confirmation", "needs_clarification": "request_clarification"}.get(state.get("outcome"), "invalid_event")

    def invoke(self, initial: WFState) -> WFState:
        return self.build().invoke(initial)


def date_to_datetime_or_dt(v: Any) -> datetime | None:
    if v is None or isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v))


def workflow_mermaid() -> str:
    """Mermaid diagram of the compiled graph (used in the documentation)."""
    dummy = Workflow(Deps(db=None, user_id=uuid.uuid4()), AgentRun(), Trace())  # type: ignore[arg-type]
    return dummy.build().get_graph().draw_mermaid()


# ====================================================================== orchestrator API
def _view(run: AgentRun, final_state: WFState | None = None) -> dict:
    t = run.result or {}
    status = run.status.value
    out = {"run_id": str(run.id), "citizen_id": str(run.citizen_id), "status": status, "mode": run.mode,
           "proposal": t.get("proposal"), "clarifications": t.get("clarifications", []),
           "confirmation_required": status in ("awaiting_confirmation",), "confirmation": t.get("confirmation"),
           "llm": t.get("llm"),
           # Keep structured audit warnings, and also expose proposal warning text for
           # simple clients that render/inspect human-readable warnings.
           "warnings": [*(t.get("warnings", []) or []), *((t.get("proposal") or {}).get("warnings", []) or [])],
           "errors": t.get("errors", []),
           "validation": t.get("validation"), "started_at": run.started_at.isoformat() if run.started_at else None,
           "finished_at": run.finished_at.isoformat() if run.finished_at else None, "duration_ms": run.duration_ms,
           "fallback": t.get("fallback")}
    if status == "succeeded" or t.get("state_committed"):
        out["result"] = {"state_committed": t.get("state_committed"), "states": t.get("states"), "changed_attributes": t.get("changed_attributes"),
                         "counts": t.get("counts"), "coverage": t.get("coverage"), "transitions": t.get("transitions", []),
                         "evaluations": t.get("evaluations", [])}
    if final_state and final_state.get("error"):
        out["error"] = final_state["error"]
    return out


def _load_run(db: Session, run_id: uuid.UUID, citizen_id: uuid.UUID | None = None, lock: bool = False) -> AgentRun:
    q = select(AgentRun).where(AgentRun.id == run_id)
    run = db.scalar(q.with_for_update() if lock else q)
    if run is None or (citizen_id is not None and run.citizen_id != citizen_id):
        raise states.StateConflictError("RUN_NOT_FOUND", "run not found")
    return run


def start_intake(deps: Deps, citizen_id: uuid.UUID, *, mode: str, text: str | None = None, structured: dict | None = None,
                 effective_at: datetime | None = None, ignore_unsupported: bool = False, confirm: bool = False,
                 run_id: uuid.UUID | None = None, addendum: str | None = None) -> dict:
    """Start (or continue after clarification) an intake run. Never creates T2 unless `confirm` is set on a STRUCTURED request."""
    if confirm and mode != "structured":
        raise states.StateConflictError("CONFIRM_NOT_ALLOWED", "natural-language proposals must be confirmed in a separate step")
    if run_id is None:
        run = AgentRun(citizen_id=citizen_id, status=RS.RUNNING, steps=[], mode=mode, initiated_by_user_id=deps.user_id, llm_used=False)
        deps.db.add(run)
        trace = Trace()
        trace.data["input"] = {"text": text, "structured": _json(structured) if structured else None,
                               "effective_at": effective_at.isoformat() if effective_at else None,
                               "ignore_unsupported": ignore_unsupported, "addenda": []}
        run.result = _json(trace.data)
        deps.db.commit()                                   # the run (and its id) exists even if everything after it fails
    else:
        run = _load_run(deps.db, run_id, citizen_id, lock=True)
        if run.status is not RS.AWAITING_CLARIFICATION:
            raise states.StateConflictError("RUN_NOT_AWAITING_CLARIFICATION", f"run is {run.status.value}")
        trace = Trace(copy.deepcopy(run.result), list(run.steps or []))
        inp = trace.data["input"]
        if addendum:
            inp.setdefault("addenda", []).append(addendum)
        if structured is not None:
            inp["structured"] = _json(structured)
        if effective_at is not None:
            inp["effective_at"] = effective_at.isoformat()
        inp["ignore_unsupported"] = bool(ignore_unsupported or inp.get("ignore_unsupported"))
        run.status = RS.RUNNING
    wf = Workflow(deps, run, trace)
    final = wf.invoke({"phase": "intake", "confirmed": bool(confirm)})
    deps.db.refresh(run)
    return _view(run, final)


def confirm_run(deps: Deps, run_id: uuid.UUID, citizen_id: uuid.UUID) -> dict:
    """The explicit human confirmation. Only this (or the structured `confirm` flag) can lead to T2."""
    run = _load_run(deps.db, run_id, citizen_id, lock=True)
    resumable = run.status is RS.FAILED and (run.result or {}).get("state_committed")
    if run.status is not RS.AWAITING_CONFIRMATION and not resumable:
        raise states.StateConflictError("RUN_NOT_AWAITING_CONFIRMATION", f"run is {run.status.value}")
    trace = Trace(copy.deepcopy(run.result), list(run.steps or []))
    trace.data["confirmation"] = {**trace.data.get("confirmation", {}), "required": True, "status": "confirmed",
                                  "by": str(deps.user_id), "at": deps.now().isoformat(), "via": "explicit confirmation"}
    run.error = None
    wf = Workflow(deps, run, trace)
    final = wf.invoke({"phase": "execute", "confirmed": True})
    deps.db.refresh(run)
    return _view(run, final)


def reject_run(deps: Deps, run_id: uuid.UUID, citizen_id: uuid.UUID) -> dict:
    run = _load_run(deps.db, run_id, citizen_id, lock=True)
    if run.status not in (RS.AWAITING_CONFIRMATION, RS.AWAITING_CLARIFICATION):
        raise states.StateConflictError("RUN_NOT_PENDING", f"run is {run.status.value}")
    trace = Trace(copy.deepcopy(run.result), list(run.steps or []))
    if run.proposal_id:
        p = deps.db.get(EventProposal, run.proposal_id)
        if p is not None and p.status is ProposalStatus.PROPOSED:
            states.reject_proposal(deps.db, p, deps.user_id)
    trace.data["confirmation"] = {**trace.data.get("confirmation", {}), "status": "rejected", "by": str(deps.user_id), "at": deps.now().isoformat()}
    trace.steps.append({"step": "reject", "at": deps.now().isoformat(), "duration_ms": 0, "status": "ok"})
    run.status, run.finished_at = RS.REJECTED, datetime.now(timezone.utc)
    trace.data["completion_status"] = "rejected_by_user"
    run.steps, run.result = _json(trace.steps), _json(trace.data)
    deps.db.commit()
    return _view(run)


def run_view(run: AgentRun, *, include_trace: bool = False) -> dict:
    out = _view(run)
    if include_trace:
        out["trace"] = {"steps": run.steps, **(run.result or {})}
        out["trace"]["execution_id"] = str(run.id)
    return out
