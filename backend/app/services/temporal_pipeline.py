"""Proposed method (deterministic): T1 -> confirmed event -> T2 -> changed attributes -> approved dependencies
-> affected schemes -> evaluate T1 and T2 with the applicable rule versions -> classify -> persist transitions + explanations.

Every run is recorded in `agent_runs` with timestamped steps (the table is shared with the later agent stage; here the
"agent" is this deterministic pipeline - no LLM is involved).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.core.enums import AgentRunStatus, EligibilityResult, ExplanationGenerator, TransitionType
from app.core.config import get_settings
from app.engine.evaluator import EvaluationResult, evaluate_scheme
from app.engine.explanation import explain_transition
from app.engine.state_schema import compare_states
from app.engine.transitions import classify_transition
from app.models import (
    AgentRun, Citizen, CitizenEvent, CitizenState, EligibilityEvaluation, EligibilityRule, EligibilityTransition,
    Explanation, Scheme, SchemeSource,
)
from app.services.dependency_service import SchemeScope, get_affected_schemes
from app.services.rule_loader import load_rules


@dataclass
class PipelineResult:
    run_id: uuid.UUID | None
    status: str
    transitions: list[EligibilityTransition] = field(default_factory=list)
    explanations: list[Explanation] = field(default_factory=list)
    coverage: dict = field(default_factory=dict)
    exhaustive: bool = False
    error: str | None = None


def resolve_transition_scope(scope: SchemeScope | None, *, demo_mode: bool) -> SchemeScope | None:
    """Default research runs to the selected 50; synthetic demo runs retain demo fixtures."""
    if scope is not None:
        return scope
    return None if demo_mode else SchemeScope(selected_cohort_only=True)


def _step(run: AgentRun, name: str, **detail) -> None:
    run.steps = [*run.steps, {"step": name, "at": datetime.now(timezone.utc).isoformat(), **detail}]


def persist_evaluation(db: Session, citizen_id: uuid.UUID, scheme: Scheme, state: CitizenState,
                       result: EvaluationResult, run_id: uuid.UUID | None) -> EligibilityEvaluation:
    """Store an evaluation. An identical evaluation (same state + same input hash) is reused, not duplicated."""
    existing = db.scalar(select(EligibilityEvaluation).where(
        EligibilityEvaluation.citizen_id == citizen_id, EligibilityEvaluation.scheme_id == scheme.id,
        EligibilityEvaluation.state_id == state.id, EligibilityEvaluation.input_hash == result.input_hash))
    if existing is not None:
        return existing
    d = result.to_dict()
    row = EligibilityEvaluation(
        citizen_id=citizen_id, scheme_id=scheme.id, state_id=state.id,
        rule_id=uuid.UUID(result.rule_id) if result.rule_id else None, rule_version=result.rule_version,
        result=result.status, provisional_result=result.provisional_status, as_of=result.as_of,
        input_hash=result.input_hash, reasons=d["conditions"], reason_codes=d["reason_codes"],
        detail={k: d[k] for k in ("groups", "passed_conditions", "failed_conditions", "unknown_conditions",
                                  "authoritative", "rule_status", "sources", "engine_version")},
        agent_run_id=run_id)
    db.add(row)
    db.flush()
    return row


def evaluate_and_persist_state(db: Session, citizen: Citizen, state: CitizenState, *, limit: int = 200
                               ) -> list[EligibilityEvaluation]:
    """Persist deterministic results for schemes with stored rules against one recorded state."""
    schemes = list(db.scalars(
        select(Scheme)
        .where(exists().where(EligibilityRule.scheme_id == Scheme.id))
        .order_by(Scheme.scheme_code)
        .limit(limit)
    ))
    results = evaluate_for_state(db, schemes, state)
    return [persist_evaluation(db, citizen.id, scheme, state, results[scheme.id], None) for scheme in schemes]


def evaluate_for_state(db: Session, scheme_rows: Sequence[Scheme], state: CitizenState, *,
                       now: datetime | None = None) -> dict[uuid.UUID, EvaluationResult]:
    """Pure-ish helper: evaluate schemes against one state (as_of = the state's effective date). Nothing is persisted."""
    codes = {s.id: s.scheme_code for s in scheme_rows}
    rules = load_rules(db, codes.keys(), codes)
    return {s.id: evaluate_scheme(s.scheme_code, rules[s.id], state.attributes, as_of=state.valid_from, now=now,
                                  state_version=state.version) for s in scheme_rows}


def select_schemes(db: Session, changed_attributes: Sequence[str], scope: SchemeScope | None = None):
    """Affected schemes via APPROVED dependency records only. Returns (AffectedSchemes, [Scheme rows])."""
    affected = get_affected_schemes(db, changed_attributes, scope)
    schemes = list(db.scalars(select(Scheme).where(Scheme.id.in_([s.scheme_id for s in affected.schemes]))
                              .order_by(Scheme.scheme_code))) if affected.schemes else []
    return affected, schemes


def persist_evaluations_and_transitions(db: Session, citizen: Citizen, event: CitizenEvent, prev_state: CitizenState,
                                        new_state: CitizenState, diff, schemes: Sequence[Scheme], t1: dict, t2: dict,
                                        run_id: uuid.UUID | None) -> list[EligibilityTransition]:
    """Classify each scheme's T1->T2 outcome (explicit mapping) and persist the evaluations and transitions."""
    out: list[EligibilityTransition] = []
    for s in schemes:
        r1, r2 = t1[s.id], t2[s.id]
        e1 = persist_evaluation(db, citizen.id, s, prev_state, r1, run_id)
        e2 = persist_evaluation(db, citizen.id, s, new_state, r2, run_id)
        tr = EligibilityTransition(
            citizen_id=citizen.id, scheme_id=s.id, from_evaluation_id=e1.id, to_evaluation_id=e2.id,
            from_result=r1.status, to_result=r2.status, transition_type=classify_transition(r1.status.value, r2.status.value),
            from_state_id=prev_state.id, to_state_id=new_state.id, from_rule_version=r1.rule_version,
            to_rule_version=r2.rule_version, changed_attributes=diff.changes, agent_run_id=run_id, trigger_event_id=event.id)
        db.add(tr)
        db.flush()
        out.append(tr)
    return out


def generate_explanations(db: Session, transitions: Sequence[EligibilityTransition], schemes: Sequence[Scheme],
                          prev_state: CitizenState, new_state: CitizenState, diff, t1: dict, t2: dict,
                          extra_evidence=None) -> list[Explanation]:
    """One template explanation per transition, built only from the structured evaluation records.
    `extra_evidence(scheme, diff) -> list[dict]` may attach retrieved passages; it can never alter a status."""
    by_id = {s.id: s for s in schemes}
    src_cache: dict[str, dict] = {}
    out: list[Explanation] = []
    for tr in transitions:
        s = by_id[tr.scheme_id]
        r1, r2 = t1[s.id], t2[s.id]
        for src in r2.to_dict()["sources"]:
            sid = src.get("source_id")
            if sid and sid not in src_cache:
                row = db.get(SchemeSource, uuid.UUID(sid))
                src_cache[sid] = {"supporting_passage": row.supporting_passage} if row else {}
        ex = explain_transition(
            scheme_name=s.name, scheme_code=s.scheme_code, transition_type=tr.transition_type.value, from_eval=r1.to_dict(),
            to_eval=r2.to_dict(), changes=diff.changes,
            from_state={"version": prev_state.version, "valid_from": prev_state.valid_from.isoformat()},
            to_state={"version": new_state.version, "valid_from": new_state.valid_from.isoformat()}, sources=src_cache)
        evidence = list(ex.evidence) + (extra_evidence(s, diff) if extra_evidence else [])
        exp = Explanation(transition_id=tr.id, evaluation_id=tr.to_evaluation_id, text=ex.text, evidence=evidence,
                          generated_by=ExplanationGenerator.TEMPLATE)
        db.add(exp)
        db.flush()
        out.append(exp)
    return out


def persist_transitions(db: Session, citizen: Citizen, event: CitizenEvent, prev_state: CitizenState, new_state: CitizenState,
                        diff, schemes: Sequence[Scheme], t1: dict, t2: dict, run_id: uuid.UUID | None,
                        extra_evidence=None) -> tuple[list[EligibilityTransition], list[Explanation]]:
    """Composition used by the Stage 2 endpoint: detect transitions, then explain them."""
    trs = persist_evaluations_and_transitions(db, citizen, event, prev_state, new_state, diff, schemes, t1, t2, run_id)
    return trs, generate_explanations(db, trs, schemes, prev_state, new_state, diff, t1, t2, extra_evidence)


def run_transition_pipeline(db: Session, citizen: Citizen, event: CitizenEvent, prev_state: CitizenState,
                            new_state: CitizenState, *, scope: SchemeScope | None = None,
                            now: datetime | None = None) -> PipelineResult:
    """Idempotent per trigger event. A failure is recorded on the run and does NOT undo the already-committed state."""
    already = list(db.scalars(select(EligibilityTransition).where(EligibilityTransition.trigger_event_id == event.id)))
    if already:
        return PipelineResult(None, "already_processed", already)
    now = now or datetime.now(timezone.utc)
    # Research mode evaluates only the documented 50-scheme cohort. Demo mode
    # continues to use the explicitly synthetic fixtures so the guided demo is
    # not broken. A caller can always supply an explicit scope.
    settings = get_settings()
    scope = resolve_transition_scope(
        scope, demo_mode=(settings.demo_mode or settings.environment.strip().lower() == "test")
    )
    run = AgentRun(citizen_id=citizen.id, trigger_event_id=event.id, status=AgentRunStatus.RUNNING, steps=[],
                   result={"method": "deterministic_temporal_pipeline", "llm_used": False})
    db.add(run)
    db.flush()
    try:
        with db.begin_nested():
            _step(run, "load_states", t1_version=prev_state.version, t2_version=new_state.version)
            diff = compare_states(prev_state, new_state)
            _step(run, "compare_states", changed_attributes=diff.changed_attributes)
            affected, schemes = select_schemes(db, diff.changed_attributes, scope)
            _step(run, "select_affected_schemes", schemes=[s.scheme_code for s in affected.schemes],
                  exhaustive=affected.exhaustive, selection_method="approved dependency records")
            t1 = evaluate_for_state(db, schemes, prev_state, now=now)
            t2 = evaluate_for_state(db, schemes, new_state, now=now)
            _step(run, "evaluate_states", evaluated=len(schemes) * 2)
            result = PipelineResult(run.id, "succeeded", coverage=affected.coverage.summary(),
                                    exhaustive=affected.exhaustive)
            src_cache: dict[str, dict] = {}
            for s in schemes:
                r1, r2 = t1[s.id], t2[s.id]
                e1 = persist_evaluation(db, citizen.id, s, prev_state, r1, run.id)
                e2 = persist_evaluation(db, citizen.id, s, new_state, r2, run.id)
                ttype = classify_transition(r1.status.value, r2.status.value)
                tr = EligibilityTransition(
                    citizen_id=citizen.id, scheme_id=s.id, from_evaluation_id=e1.id, to_evaluation_id=e2.id,
                    from_result=r1.status, to_result=r2.status, transition_type=ttype, from_state_id=prev_state.id,
                    to_state_id=new_state.id, from_rule_version=r1.rule_version, to_rule_version=r2.rule_version,
                    changed_attributes=diff.changes, agent_run_id=run.id, trigger_event_id=event.id)
                db.add(tr)
                db.flush()
                for src in r2.to_dict()["sources"]:
                    sid = src.get("source_id")
                    if sid and sid not in src_cache:
                        row = db.get(SchemeSource, uuid.UUID(sid))
                        src_cache[sid] = {"supporting_passage": row.supporting_passage} if row else {}
                ex = explain_transition(
                    scheme_name=s.name, scheme_code=s.scheme_code, transition_type=ttype.value, from_eval=r1.to_dict(),
                    to_eval=r2.to_dict(), changes=diff.changes,
                    from_state={"version": prev_state.version, "valid_from": prev_state.valid_from.isoformat()},
                    to_state={"version": new_state.version, "valid_from": new_state.valid_from.isoformat()},
                    sources=src_cache)
                exp = Explanation(transition_id=tr.id, evaluation_id=e2.id, text=ex.text, evidence=ex.evidence,
                                  generated_by=ExplanationGenerator.TEMPLATE)
                db.add(exp)
                db.flush()
                result.transitions.append(tr)
                result.explanations.append(exp)
            _step(run, "persist_transitions", transitions=len(result.transitions))
            run.schemes_evaluated = len(schemes)
            run.transitions_detected = sum(1 for t in result.transitions if t.from_result != t.to_result)
            run.status = AgentRunStatus.SUCCEEDED
            run.finished_at = datetime.now(timezone.utc)
            run.result = {**(run.result or {}), "coverage": affected.coverage.summary(), "exhaustive": affected.exhaustive}
        return result
    except Exception as exc:  # the savepoint already rolled back this run's evaluations/transitions
        run.status = AgentRunStatus.FAILED
        run.error = f"{type(exc).__name__}: {exc}"[:2000]
        run.finished_at = datetime.now(timezone.utc)
        run.steps = [*run.steps, {"step": "failed", "at": run.finished_at.isoformat(), "error": run.error}]
        db.flush()
        return PipelineResult(run.id, "failed", error=run.error)
